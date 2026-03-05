import concurrent
import concurrent.futures
import socket
import psutil
import time
import ollama

from my_log import log_print

client = ollama.Client(host='http://localhost:11434')
ollama_running = False


def translate(content, tr_model_name):
    response = client.chat(model=tr_model_name, stream=False,
                           messages=[{'role': 'user', 'content': content}], options={"thinking": False})
    result = response['message']['content']
    if "\n" in result:
        result = result[:result.find('\n')].strip()
    return result


# 超时处理函数，重新调用翻译函数
def handle_timeout_and_retry(text, executor, timeout_seconds, max_retries, tr_model_name):
    retries = 0
    while retries < max_retries:
        future = executor.submit(translate, text, tr_model_name)
        try:
            result = future.result(timeout=timeout_seconds)
            return result
        except concurrent.futures.TimeoutError:
            retries += 1
            log_print(f"翻译文本超时，重试 {retries}/{max_retries}...")
            stop_ollama()
            time.sleep(2)
            start_ollama()
            if retries >= max_retries:
                log_print(f"超过最大重试次数，放弃")
                return "失败"


# 使用ThreadPoolExecutor来管理线程池和超时检测
def translate_with_timeout(text, timeout_seconds, tr_model_name, max_retries=3):
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:  # 创建一个单线程的线程池
        return handle_timeout_and_retry(text, executor, timeout_seconds, max_retries, tr_model_name)


def is_port_in_use(port: int) -> bool:
    """检查指定端口是否被占用"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("localhost", port)) == 0


def start_ollama() -> bool:
    """启动 Ollama 进程"""
    # 检查是否已运行
    if is_port_in_use(11434):
        log_print("🟢 Ollama 已在运行")
        return True

    try:
        # 启动进程（后台运行）
        process = subprocess.Popen(
            ["ollama", "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True
        )

        # 等待最多 15 秒直到服务就绪
        log_print("🟡 正在启动 Ollama...")
        for _ in range(15):
            if is_port_in_use(11434):
                log_print("🟢 Ollama 启动成功")
                return True
            time.sleep(1)

        log_print("🔴 启动超时，请检查日志")
        return False

    except FileNotFoundError:
        log_print("🔴 未找到 ollama 可执行文件，请确保已安装并添加到 PATH")
        return False


def stop_ollama() -> bool:
    """关闭所有 Ollama 进程"""
    terminated = False

    for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            # 匹配进程特征
            if (
                    proc.info['name'] and
                    'ollama' in proc.info['name'].lower()
            ):
                proc.terminate()
                proc.wait(3)
                terminated = True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired):
            continue

    if terminated:
        log_print("🟢 已终止 Ollama 进程")
        return True

    log_print("🟡 未找到运行的 Ollama 进程")
    return False


import subprocess


def get_ollama_models_popen():
    try:
        # 启动命令行进程
        process = subprocess.Popen(
            ['ollama', 'list'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        # 等待命令执行并捕获输出
        stdout, stderr = process.communicate()

        if process.returncode != 0:
            print(f"命令执行失败，错误信息：{stderr.strip()}")
            return None

        # 解析输出（假设输出格式为表格，前两行为表头）
        lines = stdout.strip().split('\n')[1:]
        models = [line.split()[0] for line in lines if line.strip()]  # 提取模型名称
        return models

    except FileNotFoundError:
        print("错误：未找到ollama命令，请确认已正确安装")
        return None
    except Exception as e:
        print(f"执行异常：{str(e)}")
        return None

# start_ollama()
# # time.sleep(2)
# # start_ollama()
# stop_ollama()

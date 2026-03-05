import json
import os
import re
import subprocess
import time
import traceback
from collections import deque, Counter
from concurrent.futures.thread import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from PyQt6.QtCore import QObject, pyqtSignal, QThread, QMutex
from openai import OpenAI, APITimeoutError, APIConnectionError, AuthenticationError, APIError
from unrpa import UnRPA

import file_util
import llm_translation as llm_trans
import my_log
import rpa_util
import str_util
from my_log import log_print
from rpy_translation import RpyTranslationFile, TranslationBlock, TranslationItem


class UnpackThread(QThread):
    task_finished = pyqtSignal()

    def __init__(self, game_main_path, extract_all: bool):
        super().__init__()
        self.game_main_path = game_main_path
        self.game_game_path = os.path.join(game_main_path, "game")
        self.extract_all = extract_all

    def run(self) -> None:
        try:
            log_print('开始解包游戏...')
            self.unpack_game()
            log_print('解包游戏完成...')
            # noinspection PyUnresolvedReferences
            self.task_finished.emit()
        except Exception as e:
            log_print(f"解包时发生异常：{str(e)}")

    def unpack_game(self):
        rpa_list = file_util.get_file_list(self.game_game_path, True, suffix='.rpa')
        for rpa_path in rpa_list:
            log_print(f'解压rpa文件{rpa_path}')
            unrpa = UnRPA(rpa_path, path=self.game_game_path)
            # unrpa.extract_files()
            rpa_util.extract_rpa_file(unrpa, self.extract_all)
        cmd = f'python unrpyc-dev/unrpyc.py "{self.game_game_path}"'
        log_print(cmd)
        p = subprocess.Popen(cmd, shell=True, stdout=my_log.f, stderr=my_log.f, text=True, encoding='utf-8')
        p.wait()


class ExtractThread(QThread):
    task_finished = pyqtSignal()
    error_signal = pyqtSignal(str)

    def __init__(self, game_exe_path, tl_name):
        """
        :param game_exe_path: 游戏exe路径
        :param tl_name: 翻译目录名称
        """
        super().__init__()
        self.game_exe_path = game_exe_path
        self.tl_name = tl_name

    def run(self):
        try:
            log_print('开始官方提取...')
            self.exec_official_translate()
            log_print('官方提取完成！')
            # noinspection PyUnresolvedReferences
            self.task_finished.emit()
        except Exception as e:
            error_msg = f"官方提取时发生异常：{str(e)}"
            log_print(f"官方提取时发生异常：{str(e)}")
            self.error_signal.emit(error_msg)

    def exec_official_translate(self):
        game_path = str(Path(self.game_exe_path).parent)
        lib_path = str(Path(self.game_exe_path).parent / 'lib')
        py_path = str(Path(self.game_exe_path).with_suffix('.py'))
        python_path = file_util.get_file_list(lib_path, True, suffix='python.exe')[0]
        command = '"' + python_path + '"' + ' -O "' + py_path + '" "' + game_path + '" translate "' + self.tl_name + '"'
        log_print(command)
        try:
            # 使用subprocess.run替代Popen，更易捕获异常
            process = subprocess.run(
                command,
                shell=True,
                stdout=my_log.f,
                stderr=my_log.f,
                text=True,
                encoding='utf-8',
                check=True  # 添加check=True，使非零退出码抛出CalledProcessError
            )
        except subprocess.CalledProcessError as e:
            # 捕获子进程错误并重新抛出，由外层except处理
            raise Exception(f"子进程错误：退出码 {e.returncode}") from e
        except FileNotFoundError as e:
            raise Exception(f"文件未找到：{str(e)}") from e


class PackThread(QThread):
    task_finished = pyqtSignal()

    def __init__(self, pack_name: str, game_main_path: str, selected_items: list[str]):
        super().__init__()
        self.pack_name = pack_name
        self.game_main_path = game_main_path
        self.selected_items = selected_items

    def run(self):
        try:
            log_print('开始打包游戏文件 ...')
            self.pack_game_files()
            log_print('打包游戏文件完成！')
            # noinspection PyUnresolvedReferences
            self.task_finished.emit()
        except Exception as e:
            log_print(f"打包游戏时发生异常：{str(e)}")

    def pack_game_files(self):
        game_path = Path(self.game_main_path) / 'game'
        rpa_path = game_path / f'{self.pack_name}.rpa'
        py_path = file_util.get_file_list(str(Path(self.game_main_path) / 'lib'), True, suffix='python.exe')[0]
        rpa_tool_path = Path(__file__).parent / 'rpatool'
        for i, item in enumerate(self.selected_items):
            item_path = game_path / item
            operation = '-c' if i == 0 else '-a'
            cmd = f'"{py_path}" -O "{rpa_tool_path}" {operation} "{rpa_path}" "{item}"="{item_path}"'
            log_print(cmd)
            p = subprocess.Popen(cmd, shell=True, stdout=my_log.f, stderr=my_log.f,
                                 creationflags=0x08000000, text=True, encoding='utf-8')
            p.wait()


class TranslateWorker(QObject):
    """翻译工作线程类"""
    update_signal = pyqtSignal(str)
    finished = pyqtSignal()
    error_signal = pyqtSignal(Exception)

    # 常量定义
    MAX_RETRY_COUNT = 3
    BATCH_SAVE_THRESHOLD = 30
    PROMPT_BASE = (
        "Translate the following source text to simplified chinese, retain the Chinese text in the "
        "Source Text, Output translation directly without any additional text."
    )
    PROMPT_CONTEXT_PREFIX = "the context of the source text occurs after the following dialogue:"
    PROMPT_SOURCE_PREFIX = "\nSource Text:"

    def __init__(self, tl_path: str, rpy_list: list[str], enable_replace: bool, context_length: int,
                 prev_path: str, enable_mark: bool, tr_model_name: str):
        super().__init__()
        self._is_running = True
        self.tl_path = tl_path  # 翻译目录路径
        self.rpy_list = rpy_list  # 需要翻译的RPY文件名列表
        self.enable_replace = enable_replace  # 是否需要替换
        self.context_length = context_length  # 提示词中对话上下文长度
        self.prev_path = prev_path  # 旧版本翻译目录路径
        self.enable_mark = enable_mark  # 是否启用标记（在文本后添加<AI标记>）
        self.tr_model_name = tr_model_name  # 翻译使用模型名称
        self.term_repo_list = ['f772d38e86fb11ef96a9ef92c8199dee', 'c48a31c48ae611ef96a9ef92c8199dee']  # API术语库
        self.rpy_path_list = [Path(self.tl_path) / rpy for rpy in self.rpy_list]  # 需要翻译的RPY文件路径列表
        self.json_path_list = [rpy_path.with_suffix('.json') for rpy_path in self.rpy_path_list]  # 对应的JSON文件路径列表
        # 初始化翻译统计信息
        self.task_begin_time = 0  # 任务开始时间
        self.total_item_count = 0  # 任务总翻译项
        self.total_translated_count = 0  # 任务总已翻译项
        self.task_begin_count = 0  # 任务开始时已翻译项
        self.cur_translate_infile = 0  # 当前文件已翻译项
        self.task_file_count = len(self.json_path_list)  # 任务的总文件数
        # 初始化相关字典
        self.character_dict = {}
        self.translate_dict = {}
        self.identifier_dict = {}

    def translate_task(self):
        """翻译任务入口"""
        try:
            self._initialize_translation()
            self._process_all_files()
        except Exception as e:
            # noinspection PyUnresolvedReferences
            self.error_signal.emit(e)
        finally:
            llm_trans.stop_ollama()
            # noinspection PyUnresolvedReferences
            self.finished.emit()

    def _initialize_translation(self):
        """初始化翻译环境和资源"""
        llm_trans.start_ollama()
        if self.prev_path:
            file_util.generate_prev_translate_json(self.prev_path, self.tl_path)
        self.total_item_count = sum(file_util.get_json_stats(str(json_path))[0] for json_path in self.json_path_list)
        self.task_begin_time = time.time()

    def _process_all_files(self):
        """处理需要翻译的文件"""
        while self._is_running:
            # 替换角色字典，已翻译内容字典，标识符字典
            self.character_dict = file_util.read_character_name_rpy(self.tl_path)[0]
            log_print(f"启用替换翻译角色字典:{self.character_dict}")
            self.translate_dict, self.identifier_dict = file_util.read_translate_dict(self.tl_path)
            # 处理JSON文件
            for json_idx, json_path in enumerate(self.json_path_list):
                if self.should_stop():
                    break
                self._process_json_file(json_path, json_idx)
            self._is_running = False

    def _process_json_file(self, json_path: Path, json_idx: int):
        """处理单个JSON文件的翻译"""
        short_json_path = str(Path(*json_path.parts[json_path.parts.index('tl'):]))
        try:
            with json_path.open('r', encoding='utf-8') as f:
                rpy = RpyTranslationFile.from_json(f.read())
        except Exception as e:
            log_print(f"读取文件{short_json_path}失败：{str(e)}")
            # noinspection PyUnresolvedReferences
            self.error_signal.emit(e)
            return
        # 当前文件翻译统计
        cur_total, cur_unique, cur_translated, cur_err = rpy.get_translation_stats()
        self.cur_translate_infile = cur_translated + cur_err  # 已翻译数量包含错误翻译数量
        if self.cur_translate_infile != 0:
            self.total_translated_count += self.cur_translate_infile
            log_print(f"文件{short_json_path}已翻译{self.cur_translate_infile}项")

        context_deque = deque(maxlen=self.context_length)
        save_counter = 0
        for block in rpy.blocks:
            if self.should_stop():
                break
            self._process_block(block, rpy, json_path, short_json_path,
                                json_idx, cur_total, context_deque)
            save_counter += 1
            if save_counter >= self.BATCH_SAVE_THRESHOLD:
                self._save_translation_results(json_path, rpy)
                save_counter = 0

        # 保存文件修改
        self._save_translation_results(json_path, rpy)

    def _process_block(self, block: TranslationBlock, rpy: RpyTranslationFile,
                       json_path: Path, short_json_path: str, json_idx: int, cur_total: int,
                       context_deque: deque[str]):
        """处理翻译块中的翻译项"""
        # 计数器
        save_counter = 0
        activate_identifier = block.block_type != 'strings'
        for item in block.items:
            if self.should_stop():
                break
            if item.is_translated:
                continue
            self.cur_translate_infile += 1
            self.total_translated_count += 1
            if self.task_begin_count == 0:
                self.task_begin_count = self.total_translated_count
            self._log_translation_process(short_json_path, json_idx, cur_total)
            self._process_translation_item(item, block, context_deque, activate_identifier)

            save_counter += 1
            if save_counter >= self.BATCH_SAVE_THRESHOLD:
                self._save_translation_results(json_path, rpy)
                save_counter = 0

    def _log_translation_process(self, short_json_path: str, json_idx: int, cur_total: int):
        """日志 翻译进度"""
        time_spent = time.time() - self.task_begin_time
        progress_ratio = self.total_translated_count - self.task_begin_count
        if progress_ratio > 0:
            expect_time = (self.total_item_count - self.total_translated_count) * time_spent / progress_ratio
            expect_time_str = str_util.time_float_to_str(expect_time)
        else:
            expect_time_str = "计算中"
        log_print(
            f"翻译文件{short_json_path}，文件进度{json_idx + 1}/{self.task_file_count}，"
            f"当前文件进度{self.cur_translate_infile}/{cur_total}，"
            f"总行进度{self.total_translated_count}/{self.total_item_count}，"
            f"{100 * self.total_translated_count / self.total_item_count:.2f}%，"
            f"预计剩余时长：{expect_time_str}"
        )

    def _process_translation_item(self, item: TranslationItem, block: TranslationBlock,
                                  context_deque: deque[str], activate_identifier: bool):
        """处理单个翻译项"""
        raw_old_text = item.old_text
        log_print(f"原文：{raw_old_text}")
        if self._try_use_existing_translation(item, block, raw_old_text, activate_identifier):
            return
        if self._is_special_format_text(item, raw_old_text):
            return
        # 准备翻译文本和上下文
        clean_old_text, text_prefix, text_suffix, names = self._prepare_translation_text(raw_old_text)
        context_deque.append(clean_old_text)
        # 提示词
        prompt = self._build_translation_prompt(clean_old_text, context_deque)
        # 执行翻译
        self._perform_translation(block, item, clean_old_text, prompt, text_prefix, text_suffix, names,
                                  activate_identifier)

    def _try_use_existing_translation(self, item: TranslationItem, block: TranslationBlock,
                                      raw_old_text: str, activate_identifier: bool):
        """尝试从字典中读取已有翻译"""
        if activate_identifier and self.identifier_dict.get(block.block_type):
            item.new_text = self.identifier_dict[block.block_type]
            item.is_translated = True
            item.is_err_translated = False
            log_print(f"从标识符字典中读取译文：{item.new_text}")
            return True
        if self.translate_dict.get(raw_old_text):
            item.new_text = self.translate_dict[raw_old_text]
            item.is_translated = True
            item.is_err_translated = False
            log_print(f"从翻译字典中读取译文：{item.new_text}")
            return True
        return False

    @staticmethod
    def _is_special_format_text(item: TranslationItem, text: str):
        """判断是否为特殊格式字符"""
        if text.endswith('.ogg') or text.strip() == "":
            item.new_text = item.old_text
            item.is_translated = True
            item.is_err_translated = False
            log_print(f"译文：{item.old_text}")
            return True
        return False

    def _prepare_translation_text(self, text: str):
        """准备翻译文本，处理前缀，后缀，角色名替换"""
        clean_old_text, prefix, suffix = str_util.extract_front_end_term(text)
        name = set()
        if self.enable_replace:
            name, clean_old_text = str_util.replace_character_name(clean_old_text, self.character_dict)
            if name:
                log_print(f"替换后文本：{prefix + clean_old_text + suffix}")
        return clean_old_text, prefix, suffix, name

    def _build_translation_prompt(self, text: str, context_deque: deque[str]):
        """构建提示词"""
        if self.context_length == 0:
            return f"{self.PROMPT_BASE}{self.PROMPT_SOURCE_PREFIX}{text}"
        return (f"{self.PROMPT_BASE}{self.PROMPT_CONTEXT_PREFIX}{str(list(context_deque))}"
                f"{self.PROMPT_SOURCE_PREFIX}{text}")

    def _perform_translation(self, block: TranslationBlock, item: TranslationItem, clean_old_text: str, prompt: str,
                             text_prefix: str, text_suffix: str, names: set[str], activate_identifier: bool):
        """执行翻译"""
        result = ""
        translate_times = 0
        translate_result = ""

        while translate_times < self.MAX_RETRY_COUNT:
            translate_times += 1
            try:
                translate_result = llm_trans.translate_with_timeout(prompt, 30, self.tr_model_name)
                flag, message, translate_result = str_util.eval_str(clean_old_text, translate_result, names)
                if flag:
                    result = f"{text_prefix}{translate_result}{text_suffix}"
                    translate_times = -1
                    break
                log_print(f"译文：{text_prefix}{translate_result}{text_suffix}，{message}，重新翻译...")
            except Exception as e:
                log_print(f"LLM翻译出错：{str(e)}，重试...")

        if translate_times >= self.MAX_RETRY_COUNT:
            log_print(f"超过最大重试次数...")
            item.is_err_translated = True
            result = f"{text_prefix}{translate_result}{text_suffix}"
            log_print(f"译文：{result} ，标记为错误翻译'")

        # 处理最终结果
        if self.enable_mark:
            result += '<AI标记>'
        item.new_text = result
        item.is_translated = True
        if translate_times == -1:
            item.is_err_translated = False
            log_print(f"译文：{result}")
        # 更新字典
        if activate_identifier:
            self.identifier_dict[block.block_type] = result
        self.translate_dict[f"{text_prefix}{clean_old_text}{text_suffix}"] = result

    def _save_translation_results(self, json_path: Path, rpy: RpyTranslationFile):
        """保存文件"""
        try:
            with json_path.open('w', encoding='utf-8') as f:
                f.write(rpy.to_json())
        except Exception as e:
            log_print(f"保存文件{str(json_path)}失败：{str(e)}")
            # noinspection PyUnresolvedReferences
            self.error_signal.emit(e)

    def should_stop(self):
        return not self._is_running

    def stop(self):
        self._is_running = False

    def status(self):
        return self._is_running


class APITranslationThread(QThread):
    finished = pyqtSignal(dict)
    error_signal = pyqtSignal(Exception)
    # 添加确认信号
    confirmation_signal = pyqtSignal(int, float)  # token数量, 预估费用
    BRACES_PATTERN = re.compile(r"\{.*?}|\[.*?]")
    EMOJI_LIST = [
        "🌹", "🥀", "🌺", "🌻", "🌼", "🌷", "🌱", "🪴", "🌲", "🌳", "🌴", "🌵", "🌾", "🌿", "☘️", "🍀", "🍁",
        "🍂", "🍃", "🍇", "🍈", "🍉", "🍊", "🍋", "🍌", "🍍", "🥭", "🍎", "🍏", "🍐", "🍑", "🍒", "🍓", "🫐",
        "🥝", "🍅", "🫒", "🥥", "🥑", "🍆", "🥔", "🥕", "🌽", "🌶️", "🫑", "🥒", "🥬", "🥦", "🧄", "🧅", "🍄",
        "🥜", "🌰", "🍞", "🥐", "🥖", "🫓", "🥨", "🥯", "🥞", "🧇", "🧀", "🍖", "🍗", "🥩", "🥓", "🍔", "🍟",
        "🍕", "🌭", "🥪", "🌮", "🌯", "🫔", "🥙", "🧆", "🥚", "🍳", "🥘", "🍲", "🫕", "🥣", "🥗", "🍿", "🧈",
        "🧂", "🥫", "🍱", "🍘", "🍙", "🍚", "🍛", "🍜", "🍝", "🍠", "🍢", "🍣", "🍤", "🍥", "🥮", "🍡", "🥟",
        "🥠", "🥡", "🦀", "🦞", "🦐", "🦑", "🦪", "🍦", "🍧", "🍨", "🍩", "🍪", "🎂", "🍰", "🧁", "🥧", "🍫",
        "🍬", "🍭", "🍮", "🍯", "🍼", "🥛", "☕", "🫖", "🍵", "🍶", "🍾", "🍷", "🍸", "🍹", "🍺", "🍻", "🥂",
        "🥃", "🥤", "🧋", "🧃", "🧉", "🧊", "🚗", "🚕", "🚙", "🚌", "🚎", "🏎️", "🚓", "🚑", "🚒", "🚐", "🛻",
        "🚚", "🚛", "🚜", "🏍️", "🛵", "🚲", "🛴", "🛹", "🛼", "🚏", "🛣️", "🛤️", "⛽", "🚨", "🚥", "🚦", "🚧",
        "🛑", "⚓", "⛵", "🚤", "🛳️", "⛴️", "🛥️", "🚢", "✈️", "🛩️", "🛫", "🛬", "🪂", "💺", "🚁", "🚟", "🚠",
        "🚡", "🛰️", "🚀", "🛸", "🛎️", "🧳", "⌛", "⏳", "⌚", "⏰", "⏱️", "⏲️", "🕰️", "🌍", "🌎", "🌏", "🌐",
        "🗺️", "🗾", "🧭", "🏔️", "⛰️", "🌋", "🗻", "🏕️", "🏖️", "🏜️", "🏝️", "🏞️", "🏟️", "🏛️", "🏗️", "🧱", "🪨",
        "🪵", "🛖", "🏘️", "🏠", "🏡", "🏢", "🏣", "🏤", "🏥", "🏦", "🏨", "🏩", "🏪", "🏫", "🏬", "🏭", "🏯",
        "🏰", "💒", "🗼", "🗽", "⛪", "🕌", "🛕", "🕍", "⛩️", "🕋", "⛲", "⛺", "🌁", "🌃", "🏙️", "🌄", "🌅",
        "🌆", "🌇", "🌉", "♨️", "🎠", "🎡", "🎢", "💈", "🎪", "🚂", "🚃", "🚄", "🚅", "🚆", "🚇", "🚈", "🚉",
        "🚊", "🚝", "🚞", "🚋", "🚌", "🚍", "🚎", "🚐", "🚑", "🚒", "🚓", "🚔", "🚕", "🚖", "🚗", "🚘", "🚙",
        "🚚", "🚛", "🚜", "🚢", "🚣", "🚤", "🚥", "🚦", "🚧", "🚨", "🚩", "🚪", "🚫", "🚬", "🚭", "🚳", "🚷",
        "🚸", "🚹", "🚺", "🚻", "🚼", "🚽", "🚾", "🚿", "🛁", "🛂", "🛃", "🛄", "🛅", "🎃", "🎄", "🎆", "🎇",
        "🧨", "✨", "🎈", "🎉", "🎊", "🎋", "🎍", "🎎", "🎏", "🎐", "🎑", "🧧", "🎀", "🎁", "🎗️", "🎟️", "🎫",
        "🎖️", "🏆", "🏅", "🥇", "🥈", "🥉", "⚽", "⚾", "🥎", "🏀", "🏐", "🏈", "🏉", "🎾", "🥏", "🎳", "🏏",
        "🏑", "🏒", "🥍", "🏓", "🏸", "🥊", "🥋", "🥅", "🎯", "🪀", "🪁", "🔮", "🧩", "🪄", "🎮", "🕹️", "🎰",
        "🎲", "🧸", "🪅", "🪆", "🃏", "🎴", "🎭", "🖼️", "🎨", "🧵", "🪡", "🧶", "🪢", "👓", "🕶️", "🥽", "🥼",
        "🦺", "👔", "👕", "👖", "🧣", "🧤", "🧥", "🧦", "👗", "👘", "🥻", "🩱", "🩲", "🩳", "👙", "👚", "👛",
        "👜", "👝", "🎒", "👞", "👟", "🥾", "🥿", "👠", "👡", "🩰", "👢", "👑", "👒", "🎩", "🎓", "🧢", "⛑️",
        "📿", "💄", "💍", "💎", "📢", "📣", "📯", "🔔", "🔕", "🎼", "🎵", "🎶", "🎙️", "🎚️", "🎛️", "🎤", "🎧",
        "📻", "🎷", "🎸", "🎹", "🎺", "🎻", "🪕", "🥁", "🪘", "📱", "📲", "☎️", "📞", "📟", "📠", "🔋", "🔌",
        "💻", "🖥️", "🖨️", "⌨️", "🖱️", "🖲️", "💽", "💾", "💿", "📀", "🧮", "🎥", "🎞️", "📽️", "🎬", "📺", "📷",
        "📸", "📹", "📼", "🔍", "🔎", "🕯️", "💡", "🔦", "🏮", "🪔", "📔", "📕", "📖", "📗", "📘", "📙", "📚",
        "📓", "📒", "📃", "📜", "📄", "📰", "🗞️", "📑", "🔖", "🏷️", "💰", "🪙", "💴", "💵", "💶", "💷", "💸",
        "💳", "🧾", "✉️", "📧", "📨", "📩", "📤", "📥", "📦", "📫", "📪", "📬", "📭", "🗳️", "✏️", "✒️", "🖋️",
        "🖊️", "🖌️", "🖍️", "📝", "💼", "📁", "📂", "🗂️", "📅", "📆", "🗒️", "🗓️", "📇", "📈", "📉", "📊", "📋",
        "📌", "📍", "📎", "🖇️", "📏", "📐", "✂️", "🗃️", "🗄️", "🗑️", "🔒", "🔓", "🔏", "🔐", "🔑", "🗝️", "🔨",
        "🪓", "⛏️", "⚒️", "🛠️", "🗡️", "⚔️", "🔫", "🪃", "🏹", "🛡️", "🪚", "🔧", "🪛", "🔩", "⚙️", "🗜️", "⚖️",
        "🦯", "🔗", "⛓️", "🪝", "🧰", "🧲", "🪜", "⚗️", "🧪", "🧫", "🧬", "🔬", "🔭", "📡", "💉", "🩸", "💊",
        "🩹", "🩺", "🚪", "🛗", "🪞", "🪟", "🛏️", "🛋️", "🪑", "🚽", "🪠", "🚿", "🛁", "🪤", "🪒", "🧴", "🧷",
        "🧹", "🧺", "🧻", "🪣", "🧼", "🪥", "🧽", "👶", "🧒", "👦", "👧", "🧑", "👱", "👨", "🧔", "👩", "🧓",
        "👴", "👵", "🙍", "🙎", "🙅", "👋", "🤚", "🖐️", "✋", "🖖", "👌", "🤌", "🤏", "✌️", "🤞", "🤟", "🤘",
        "🤙", "👆", "🖕", "🧯", "🛒", "👇", "☝️", "👍", "👎", "✊", "👊", "🤛", "🤜", "👏", "🙌", "👐", "🤲",
        "🤝", "🙏", "✍️", "💅", "🤳", "💪", "🦾", "🦿", "🦵", "🦶", "👂", "🦻", "👃", "🧠", "🫀", "🫁", "🦷",
        "🦴", "👀", "👁️", "👅", "👄", "🪳", "🕷️", "🕸️", "🦂", "🦟", "🪰", "🪱", "🦠", "💐", "🌸", "💮", "🏵️",
        "🐵", "🐒", "🦍", "🦧", "🐶", "🐕", "🦮", "🐩", "🐺", "🦊", "🦝", "🐱", "🐈", "🐈‍⬛", "🦁", "🐯", "🙆",
        "🐅", "🐆", "🐴", "🐎", "🦄", "🦓", "🦌", "🐮", "🐂", "🐃", "🐄", "🐷", "🐖", "🐗", "🐽", "🐏", "🐑",
        "🐐", "🐪", "🐫", "🦙", "🦒", "🐘", "🦣", "🦏", "🦛", "🐭", "🐁", "🐀", "🐹", "🐰", "🐇", "🐿️", "🦫",
        "🦔", "🦇", "🐻", "🐻‍❄️", "🐨", "🐼", "🦥", "🦦", "🦨", "🦘", "🦡", "🐾", "🦃", "🐔", "🐓", "🐣", "🐤",
        "🐥", "🐦", "🐧", "🕊️", "🦅", "🦆", "🦢", "🦉", "🦤", "🪶", "🦩", "🦜", "🐸", "🐊", "🐢", "🦎", "🐍",
        "🐲", "🐉", "🦕", "🦖", "🐳", "🐋", "🐬", "🦭", "🐟", "🐠", "🐡", "🦈", "🐙", "🐚", "🐌", "🦋", "🐛",
        "🐜", "🐝", "🪲", "🐞", "🦗",
    ]

    def __init__(self, api_url: str, api_key: str, model_name: str, system_prompt: str, max_workers: int,
                 batch_size: int, rpy_list: list[str], tl_path: str, prev_path: str, enable_mark: bool):
        super().__init__()
        self._is_running = True
        self._mutex = QMutex()

        self.api_url = api_url  # API URL
        self.api_key = api_key  # API KEY
        self.model_name = model_name  # 调用的模型名
        self.system_prompt = system_prompt  # 系统提示词
        self.max_workers = max_workers  # 最大并发数
        self.batch_size = batch_size  # 调用API时分组的大小
        self.rpy_list = [Path(tl_path) / rpy for rpy in rpy_list]  # 需要处理的rpy文件路径列表
        self.tl_path = tl_path  # 当前翻译目录路径
        self.prev_path = prev_path  # 旧版本翻译目录路径
        self.enable_mark = enable_mark  # 是否最终的翻译结果末尾加上"<AI标记>"

        self.json_list: list[Path] = [rpy.with_suffix('.json') for rpy in self.rpy_list]  # rpy文件对应JSON文件
        self.client: Optional[OpenAI] = None
        self.term_dict: dict[str, str] = {}  # 术语字典
        self.TERM_PATTERN: Optional[re.Pattern] = None
        self.translate_dict: dict[str, str] = {}  # 已翻译字典
        self.identifier_dict: dict[str, str] = {}  # ，标识符字典
        self.braces_term_set: set[str] = set()  # 大括号术语集合
        self.braces_term_to_emoji: dict[str, str] = {}
        self.emoji_to_braces_term: dict[str, str] = {}
        self.api_json: Path = Path(self.tl_path) / 'API.json'

        self.task_begin_time = 0.0  # 任务开始的时间
        self.total_items = 0  # 任务的总翻译项数
        self.completed_items = 0  # 已完成翻译的项数
        self.processing_times: list[float] = []  # 用于存储每个批次的处理时间，计算移动平均
        self.avg_time_per_item = 0.0  # 每个项目的平均处理时间

        # Token计数相关
        self.estimated_total_tokens = 0
        # 实际消耗统计
        self.actual_total_tokens = 0
        self.actual_input_tokens = 0
        self.actual_output_tokens = 0
        self.successful_items = 0
        self.failed_items = 0
        # 简化的确认变量
        self._user_confirmed = False

    def wait_for_confirmation(self):
        """等待用户确认的简化版本"""
        self._user_confirmed = False

        # 发送确认信号，然后等待
        batches = self._prepare_batches()  # 准备批次但不执行翻译
        total_tokens, estimated_cost = self._estimate_for_batches(batches)
        # noinspection PyUnresolvedReferences
        self.confirmation_signal.emit(total_tokens, estimated_cost)

        # 简单等待，主窗口会设置 _user_confirmed
        while not self._user_confirmed and not self.should_stop():
            time.sleep(0.1)  # 短暂睡眠避免CPU占用过高

        return self._user_confirmed

    def user_confirm(self):
        """用户确认"""
        self._user_confirmed = True

    def user_cancel(self):
        """用户取消"""
        self._user_confirmed = False
        self.stop()

    def should_stop(self) -> bool:
        """返回线程是否需要停止"""
        self._mutex.lock()
        try:
            return not self._is_running
        finally:
            self._mutex.unlock()

    def stop(self):
        """停止线程"""
        self._mutex.lock()
        self._is_running = False
        self._mutex.unlock()
        if hasattr(self, 'client') and self.client:
            self.client = None
        log_print("已收到停止信号，正在终止API翻译线程...")

    def status(self):
        """返回线程状态"""
        return self._is_running

    # noinspection PyUnresolvedReferences
    def run(self) -> None:
        statistics = {}  # 用于存储统计信息
        try:
            log_print("开始初始化API翻译线程...")
            self._initialize_translation()
            log_print(f"初始化完成，总翻译项数: {self.total_items}")
            self.start_translation()
            # 收集统计信息
            # actual_cost = self.actual_total_tokens * 2.0 / 1_000_000
            actual_cost = (self.actual_input_tokens * 2.0 + self.actual_output_tokens * 3.0) / 1_000_000
            statistics = {
                'actual_tokens': self.actual_total_tokens,
                'actual_input_tokens': self.actual_input_tokens,
                'actual_output_tokens': self.actual_output_tokens,
                'actual_cost': actual_cost,
                'successful_items': self.successful_items,
                'failed_items': self.failed_items,
                'total_items': self.total_items
            }

            log_print(f"翻译统计: "
                      f"实际Token消耗: {self.actual_total_tokens}, "
                      f"实际输入Token消耗: {self.actual_input_tokens}, "
                      f"实际输出Token消耗: {self.actual_output_tokens}, "
                      f"实际费用: {actual_cost:.4f}元, "
                      f"成功项数: {self.successful_items}, "
                      f"失败项数: {self.failed_items}")
        except Exception as e:
            error_msg = f"API翻译线程发生致命错误: {str(e)}"
            log_print(error_msg)
            log_print(f"详细错误堆栈: {traceback.format_exc()}")
            self.error_signal.emit(e)
        finally:
            log_print("API翻译线程进入后处理阶段...")
            self._post_translation()
            log_print("API翻译线程已完全结束")
            self.finished.emit(statistics)

    def _initialize_translation(self) -> None:
        """初始化翻译准备"""
        try:
            log_print("读取术语字典...")
            term_results = file_util.read_character_name_rpy(self.tl_path)
            self.term_dict = term_results[0] if term_results else {}
            log_print(f"成功加载术语 {len(self.term_dict)} 条")

            if self.term_dict:
                sorted_terms = sorted(self.term_dict.keys(), key=lambda x: -len(x))
                self.TERM_PATTERN = re.compile(r'\b(' + '|'.join(map(re.escape, sorted_terms)) + r')\b')

            if self.prev_path:
                log_print(f"正在从旧翻译目录生成翻译JSON: {self.prev_path}")
                file_util.generate_prev_translate_json(self.prev_path, self.tl_path)
                log_print("旧翻译JSON生成完成")

            self.task_begin_time = time.time()
            log_print("读取现有翻译字典...")
            self.translate_dict, self.identifier_dict = file_util.read_translate_dict(self.tl_path)
            log_print(f"已加载现有翻译 {len(self.translate_dict)} 条")

            log_print("创建OpenAI客户端...")
            self.client = OpenAI(base_url=self.api_url, api_key=self.api_key, timeout=60)
            log_print("创建OpenAI客户端完成")

            log_print("创建API翻译任务文件...")
            self._create_api_json_file()
            log_print(f"API翻译任务文件创建完成，路径: {str(self.api_json)}")
        except Exception as e:
            error_msg = f"初始化翻译时发生错误: {str(e)}"
            log_print(error_msg)
            raise Exception(error_msg) from e

    def _create_api_json_file(self):
        """创建API.json文件"""
        translate_dict = {}
        count = 0
        added_set = set()

        for json_obj in self.json_list:
            if self.should_stop():
                log_print("检测到停止信号，终止API.json文件创建")
                return
            if not json_obj.exists():
                log_print(f"JSON文件不存在，已跳过读取: {str(json_obj)}")
                continue

            try:
                rpy = RpyTranslationFile.from_json(json_obj.read_text(encoding='utf-8'))
                for block in rpy.blocks:
                    for item in block.items:
                        if self.should_stop():
                            return
                        old_text = item.old_text
                        if old_text in self.translate_dict or old_text in added_set:
                            continue

                        added_set.add(old_text)
                        count += 1

                        clean_text, prefix, suffix = str_util.extract_front_end_term(old_text)
                        processed_text, emoji_counter = self._process_text_placeholders(clean_text)

                        term_dict = self._extract_terms(processed_text) if self.term_dict else {}

                        translate_dict[str(count)] = {
                            "raw_text": old_text,
                            "old_text": processed_text,
                            "prefix": prefix,
                            "suffix": suffix,
                            "emoji_counter": emoji_counter,
                            "term_dict": term_dict,
                            "trans_text": "",
                            "is_err_trans": False
                        }


            except Exception as e:
                log_print(f"处理文件 {str(json_obj)} 时出错: {str(e)}")
                log_print(f"错误详情: {traceback.format_exc()}")
                continue

        self.total_items = len(translate_dict)
        if translate_dict:
            self.api_json.write_text(json.dumps(translate_dict, ensure_ascii=False, indent=2), encoding='utf-8')
            log_print(f"成功写入API.json文件，包含 {self.total_items} 个翻译项")

    def _process_text_placeholders(self, text: str) -> tuple[str, dict[str, int]]:
        """处理文本中占位符，返回处理后的文本和表情符号计数器"""
        braces_terms = self.BRACES_PATTERN.findall(text)
        braces_terms_counter = Counter(braces_terms)
        processed_text = text
        emoji_counter = {}

        for braces_term in braces_terms_counter.keys():
            if braces_term not in self.braces_term_to_emoji:
                emoji_index = len(self.braces_term_to_emoji)
                if emoji_index >= len(self.EMOJI_LIST):
                    raise ValueError(
                        f"表情符号列表不足，需要 {emoji_index + 1} 个，但只有 {len(self.EMOJI_LIST)} 个。"
                    )
                self.braces_term_to_emoji[braces_term] = self.EMOJI_LIST[emoji_index]
                self.emoji_to_braces_term[self.EMOJI_LIST[emoji_index]] = braces_term

            placeholder = self.braces_term_to_emoji[braces_term]
            processed_text = processed_text.replace(braces_term, placeholder)
            emoji_counter[placeholder] = braces_terms_counter[braces_term]

        return processed_text, emoji_counter

    def _extract_terms(self, text: str) -> dict[str, str]:
        """提取术语字典"""
        if not self.TERM_PATTERN:
            return {}

        ori_term_list = self.TERM_PATTERN.findall(text)
        return {ori_term: self.term_dict[ori_term] for ori_term in ori_term_list}

    def start_translation(self):
        """开始翻译"""
        if not self.api_json.exists() or self.total_items == 0:
            log_print("没有要翻译的内容")
            return
        try:
            # 等待用户确认
            log_print("正在估算token消耗并等待用户确认...")
            if not self.wait_for_confirmation():
                log_print("用户取消了翻译任务")
                return

            if self.should_stop():
                log_print("检测到停止信号，终止翻译")
                return

            log_print("用户已确认，开始翻译...")

            translate_dict = json.loads(self.api_json.read_text(encoding='utf-8'))

            items = list(translate_dict.items())
            # [[(key, dict), ], [], []]
            batches = [items[i:i + self.batch_size] for i in range(0, len(items), self.batch_size)]
            total_batches = len(batches)
            log_print(f"翻译任务已分成 {total_batches} 个批次，每批次最多 {self.batch_size} 项")

            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                futures_to_batch = {}
                for i, batch in enumerate(batches):
                    if self.should_stop():
                        break
                    future = executor.submit(self._translate_batch, batch, i, total_batches)
                    futures_to_batch[future] = batch

                completed_batches = 0
                while futures_to_batch and not self.should_stop():
                    done_futures = []
                    for future in list(futures_to_batch.keys()):
                        if future.done():
                            done_futures.append(future)

                    for future in done_futures:
                        futures_to_batch.pop(future)
                        try:
                            batch_results = future.result()
                            if batch_results:
                                for key, value in batch_results.items():
                                    translate_dict[key] = value

                                batch_completed = len(batch_results)
                                self.completed_items += batch_completed
                                completed_batches += 1

                                # 计算平均处理时间（使用移动平均）
                                self._update_average_time(batch_completed)

                                # 计算预计剩余时间
                                remaining_items = self.total_items - self.completed_items
                                estimated_remaining = self._calculate_remaining_time(remaining_items)
                                log_print(f"进度: {self.completed_items}/{self.total_items} "
                                          f"({self.completed_items / self.total_items * 100:.1f}%) - "
                                          f"批次 {completed_batches}/{total_batches} "
                                          f"预计剩余时间: {self.format_time(estimated_remaining)}")
                                if (self.completed_items % (5 * self.batch_size) == 0 or
                                        self.completed_items == self.total_items):
                                    self._safe_write_json(translate_dict)
                                    log_print(f"已保存当前翻译进度: {self.completed_items} 项")
                        except Exception as e:
                            log_print(f"翻译批次处理出错: {str(e)}")
                            log_print(f"错误详情: {traceback.format_exc()}")

                    if not done_futures:
                        time.sleep(0.1)

                if self.should_stop():
                    log_print("检测到停止信号，正在关闭线程池...")
                    for future in futures_to_batch.keys():
                        future.cancel()
                    executor.shutdown(wait=False)
            if not self.should_stop():
                log_print("所有翻译批次已完成，写入最终结果...")
                self._safe_write_json(translate_dict)
                log_print("翻译过程已顺利完成")
            else:
                log_print("翻译过程已被用户终止")

        except Exception as e:
            error_msg = f"翻译过程发生错误: {str(e)}"
            log_print(error_msg)
            log_print(f"翻译错误详情: {traceback.format_exc()}")
            raise Exception(error_msg) from e

    def _update_average_time(self, batch_completed: int) -> None:
        """更新平均处理时间（使用移动平均）"""
        current_time = time.time()
        batch_processing_time = current_time - self.task_begin_time

        # 记录最近10个批次的处理时间，用于移动平均
        self.processing_times.append(batch_processing_time)
        if len(self.processing_times) > 10:
            self.processing_times.pop(0)

        # 计算移动平均
        if self.processing_times:
            avg_batch_time = sum(self.processing_times) / len(self.processing_times)
            self.avg_time_per_item = avg_batch_time / batch_completed

        # 更新任务开始时间为当前时间，用于下一次计算
        self.task_begin_time = current_time

    def _calculate_remaining_time(self, remaining_items: int) -> float:
        """计算预计剩余时间（秒）"""
        if remaining_items <= 0:
            return 0.0

        # 如果还没有足够的数据，不进行估计
        if self.completed_items < self.batch_size:
            return -1.0  # -1表示无法准确估计

        return remaining_items * self.avg_time_per_item

    @staticmethod
    def format_time(seconds: float) -> str:
        """将秒数格式化为易读的时间字符串"""
        if seconds < 0:
            return "无法估计"
        if seconds < 60:
            return f"{seconds:.1f}秒"
        elif seconds < 3600:
            minutes = int(seconds // 60)
            secs = seconds % 60
            return f"{minutes}分{secs:.1f}秒"
        else:
            hours = int(seconds // 3600)
            minutes = int((seconds % 3600) // 60)
            secs = seconds % 60
            return f"{hours}时{minutes}分{secs:.1f}秒"

    def _safe_write_json(self, data: dict[str, Any]) -> None:
        """安全写入JSON文件"""
        try:
            temp_path = self.api_json.with_suffix('.tmp')
            temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            # 确保数据已写入磁盘
            temp_path.chmod(0o644)
            temp_path.replace(self.api_json)
        except Exception as e:
            error_msg = f"写入API.json文件失败: {str(e)}"
            log_print(error_msg)
            raise Exception(error_msg) from e

    def _translate_batch(self, batch: list[tuple[str, dict[str, Any]]], batch_index: int,
                         total_batch_count: int) -> dict[str, Any]:
        """翻译一个批次"""
        if self.should_stop():
            log_print(f"批次 {batch_index + 1} 已终止，因为收到停止信号")
            return {}

        batch_start_time = time.time()
        results = {}
        batch_size = len(batch)
        log_print(f"开始处理 批次 {batch_index + 1} / {total_batch_count}，{batch_size}项")

        prompt = self._build_batch_prompt(batch)
        if not prompt:
            raise ValueError("构建的翻译提示为空")
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": prompt}
        ]
        # 重试配置
        max_retries = 3
        retry_delay = 2

        for attempt in range(max_retries + 1):
            if self.should_stop():
                log_print(f"批次 {batch_index + 1} 已终止，因为收到停止信号")
                return {}

            try:
                if attempt > 0:
                    log_print(f"批次 {batch_index + 1} 第 {attempt} 次重试，等待 {retry_delay * attempt} 秒")
                    time.sleep(retry_delay * attempt)

                log_print(f"向API发送请求 (批次 {batch_index + 1}, 尝试 {attempt + 1}/{max_retries + 1})")
                response = self.client.chat.completions.create(
                    model=self.model_name,
                    messages=messages,
                    temperature=1.3,
                    response_format={"type": "json_object"},
                    timeout=120  # 超时设置
                )

                # 统计实际消耗的token
                if response.usage:
                    prompt_tokens = response.usage.prompt_tokens
                    completion_tokens = response.usage.completion_tokens
                    total_tokens = response.usage.total_tokens

                    # 累加实际token消耗（需要线程安全）
                    self._mutex.lock()
                    try:
                        self.actual_total_tokens += total_tokens
                        self.actual_input_tokens += prompt_tokens
                        self.actual_output_tokens += completion_tokens
                    finally:
                        self._mutex.unlock()

                    log_print(f"批次 {batch_index + 1} Token使用: "
                              f"输入{prompt_tokens}, 输出{completion_tokens}, 总计{total_tokens}")

                # 检查响应是否包含内容
                if not response.choices or not response.choices[0].message:
                    raise ValueError(f"API返回不包含有效的翻译结果: {str(response)}")

                api_trans_content = response.choices[0].message.content.strip()
                api_trans_dict = json.loads(api_trans_content)

                log_print(f"响应结果:{str(api_trans_dict)}")

                # 处理每个翻译项
                missing_keys = []
                successful_in_batch = 0
                failed_in_batch = 0
                for key, item in batch:
                    if key in api_trans_dict:
                        trans_text = api_trans_dict[key]
                        item["trans_text"] = trans_text
                        is_error = self._check_translation_quality(item, trans_text, self.emoji_to_braces_term)
                        item["is_err_trans"] = is_error

                        if not is_error:
                            successful_in_batch += 1
                        else:
                            failed_in_batch += 1
                    else:
                        missing_keys.append(key)
                        item["trans_text"] = ""
                        item["is_err_trans"] = True
                        failed_in_batch += 1
                    results[key] = item

                # 更新成功和失败计数（需要线程安全）
                self._mutex.lock()
                try:
                    self.successful_items += successful_in_batch
                    self.failed_items += failed_in_batch
                finally:
                    self._mutex.unlock()

                # 处理缺失的翻译项
                if missing_keys:
                    log_print(f"警告：批次 {batch_index + 1} 的响应中缺少 {len(missing_keys)} 个键: "
                              f"{', '.join(missing_keys[:5])}{'...' if len(missing_keys) > 5 else ''}")

                # 计算剩余时间
                batch_process_time = time.time() - batch_start_time
                log_print(f"批次 {batch_index + 1} 处理完成，耗时 {batch_process_time:.2f}秒，"
                          f"平均每项 {batch_process_time / batch_size:.2f}秒")

                return results

            except json.JSONDecodeError as e:
                error_msg = f"批次 {batch_index + 1} API返回的翻译结果不是有效的JSON格式: {str(e)}"
                if attempt < max_retries:
                    log_print(f"{error_msg}，将进行重试")
                    continue
                else:
                    log_print(f"{error_msg}，重试次数已用尽")
                    break

            except (APITimeoutError, APIConnectionError) as e:
                error_type = "超时" if isinstance(e, APITimeoutError) else "连接"
                error_msg = f"批次 {batch_index + 1} API请求{error_type}错误: {str(e)}"
                if attempt < max_retries:
                    log_print(f"{error_msg}，将进行重试")
                    continue
                else:
                    log_print(f"{error_msg}，重试次数已用尽")
                    break

            except AuthenticationError as e:
                # 认证错误不需要重试
                error_msg = f"批次 {batch_index + 1} API认证失败: {str(e)}"
                log_print(error_msg)
                break

            except APIError as e:
                error_msg = f"批次 {batch_index + 1} API返回错误: {str(e)}"
                if attempt < max_retries and self._is_retryable_api_error(e):
                    log_print(f"{error_msg}，将进行重试")
                    continue
                else:
                    log_print(f"{error_msg}，{'重试次数已用尽' if attempt >= max_retries else '不可重试错误'}")
                    break

            except Exception as e:
                error_msg = f"翻译批次 {batch_index + 1} 时发生异常: {str(e)}"
                if attempt < max_retries and self._is_retryable_exception(e):
                    log_print(f"{error_msg}，将进行重试")
                    continue
                else:
                    log_print(f"{error_msg}，{'重试次数已用尽' if attempt >= max_retries else '不可重试错误'}")
                    break

        log_print(f"批次 {batch_index + 1} 所有重试均失败，标记整个批次为错误")
        for key, item in batch:
            item["trans_text"] = ""
            item["is_err_trans"] = True
            results[key] = item

        # 更新失败计数（需要线程安全）
        self._mutex.lock()
        try:
            self.failed_items += len(batch)
        finally:
            self._mutex.unlock()

        return results

    @staticmethod
    def _is_retryable_api_error(error: APIError) -> bool:
        """判断API错误是否可重试"""
        # 以下错误代码通常可以重试
        retryable_codes = [429, 500, 502, 503, 504]  # 限流、服务器错误等
        error_code = getattr(error, 'code', None) or getattr(error, 'status_code', None)
        return error_code in retryable_codes

    @staticmethod
    def _is_retryable_exception(error: Exception) -> bool:
        """判断异常是否可重试"""
        # 网络相关错误通常可以重试
        retryable_errors = [
            'Connection', 'Timeout', 'Network', 'Temporary', 'Busy'
        ]
        error_str = str(error).lower()
        return any(retry_error.lower() in error_str for retry_error in retryable_errors)

    @staticmethod
    def _build_batch_prompt(batch: list[tuple[str, dict[str, Any]]]) -> str:
        """构建prompt"""
        try:
            trans_dict, term_dict = {}, {}
            for key, item in batch:
                trans_dict[key] = item["old_text"]
                term_dict.update(item["term_dict"])
            result = json.dumps(trans_dict, ensure_ascii=False)
            return result if not term_dict else f"{result}\n术语字典：\n{json.dumps(term_dict, ensure_ascii=False)}"
        except Exception as e:
            log_print(f"构建批次prompt时出错: {str(e)}")
            return ""

    @staticmethod
    def _check_translation_quality(item: dict[str, Any], trans_text: str, emoji_to_braces_term: dict[str, str]) -> bool:
        """判断译文是否错误翻译"""
        try:
            # 检查表情符号（占位符）是否匹配
            emoji_counter = item["emoji_counter"]
            trans_emoji_counter = Counter({key: trans_text.count(key) for key in emoji_to_braces_term})
            trans_filter_counter = Counter({k: v for k, v in trans_emoji_counter.items() if v != 0})
            if emoji_counter != trans_filter_counter:
                log_print(f"原文: {item['old_text']}    译文: {trans_text}")
                log_print(f"翻译质量检查失败: 表情符号计数不匹配 - 预期: {emoji_counter}, 实际: {trans_filter_counter}")
                return True

            # 检查术语是否正确翻译
            term_dict = item["term_dict"]
            for ori_term, trans_term in term_dict.items():
                if trans_term not in trans_text:
                    log_print(f"原文: {item['old_text']}    译文: {trans_text}")
                    log_print(f"翻译质量检查失败: 术语 '{trans_term}' 未在译文中出现 (原文术语: '{ori_term}')")
                    return True

            return False
        except Exception as e:
            log_print(f"检查翻译质量时出错: {str(e)}")
            return True  # 出错时默认视为翻译错误

    def _post_translation(self):
        """将结果重新写入JSON文件"""
        if not self.api_json.exists() or self.total_items == 0:
            log_print(f"API.json文件不存在，跳过后期处理: {self.api_json}")
            return
        try:
            log_print("开始翻译后处理...")
            json_dict = json.loads(self.api_json.read_text(encoding='utf-8'))
            trans_dict = self._build_final_translation_dict(json_dict)
            log_print(f"已构建最终翻译字典，共 {len(trans_dict)} 项")

            total_updated = 0
            for json_obj in self.json_list:
                if not json_obj.exists():
                    log_print(f"SON文件不存在，已跳过: {str(json_obj)}")
                    continue

                updated_count = self._update_each_json_file(json_obj, trans_dict)
                total_updated += updated_count
                if updated_count > 0:
                    log_print(f"更新文件 {str(json_obj)}: {updated_count} 项")

            log_print(f"翻译后处理完成，共更新 {total_updated} 项")
        except Exception as e:
            error_msg = f"后处理阶段出错：{str(e)}"
            log_print(error_msg)
            log_print(f"后处理错误详情: {traceback.format_exc()}")

    def _build_final_translation_dict(self, json_dict: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """转换成最终的翻译字典"""
        trans_dict = {}
        for item in json_dict.values():
            trans_text = item["trans_text"]
            if not trans_text:
                continue

            for emoji in item["emoji_counter"].keys():
                if emoji in self.emoji_to_braces_term:
                    trans_text = trans_text.replace(emoji, self.emoji_to_braces_term[emoji])

            trans_text = self._clean_text(trans_text)

            prefix = item["prefix"]
            suffix = item["suffix"]
            mark = "<AI标记>" if self.enable_mark else ""
            final_trans_text = f"{prefix}{trans_text}{suffix}{mark}"

            trans_dict[item["raw_text"]] = {
                "new_text": final_trans_text,
                "is_err_trans": item["is_err_trans"]
            }

        return trans_dict

    def _clean_text(self, text: str) -> str:
        """清理字符串中可能的异常"""
        text = text.replace(r'\ n', r'\n').replace('\\"', '"').replace('%', '%%')
        text = text.replace('\n', '\\n')
        return self._convert_eng_double_question_mark(text)

    @staticmethod
    def _convert_eng_double_question_mark(text: str) -> str:
        """
        将英文引号替换为中文引号，并确保成对出现
        :param text: 原始字符串
        :return: 处理后的字符串
        """
        ch_quotes = (chr(8220), chr(8221))  # 中文左右引号
        result = []
        quote_open = False  # 标记引号是否打开
        for char in text:
            if char == '"':
                result.append(ch_quotes[0] if not quote_open else ch_quotes[1])
                quote_open = not quote_open
            else:
                result.append(char)

        # 处理不成对的引号
        if quote_open:
            # 移除最后一个未闭合的引号
            last_quote_idx = ''.join(result).rfind(ch_quotes[0])
            if last_quote_idx != -1:
                result = result[:last_quote_idx] + result[last_quote_idx + 1:]

        return ''.join(result)

    @staticmethod
    def _update_each_json_file(json_obj: Path, trans_dict: dict[str, dict[str, Any]]) -> int:
        """更新JSON文件"""
        try:
            rpy = RpyTranslationFile.from_json(json_obj.read_text(encoding='utf-8'))
            updated_count = 0

            for block in rpy.blocks:
                for item in block.items:
                    if item.old_text in trans_dict:
                        updated_count += 1
                        trans_data = trans_dict[item.old_text]
                        item.new_text = trans_data["new_text"]
                        item.is_translated = True
                        item.is_err_translated = trans_data["is_err_trans"]

            if updated_count > 0:
                json_obj.write_text(rpy.to_json(), encoding='utf-8')

            return updated_count
        except Exception as e:
            log_print(f"更新文件 {str(json_obj)} 失败：{str(e)}")
            log_print(f"更新文件错误详情: {traceback.format_exc()}")
            return 0

    def _prepare_batches(self):
        """准备批次但不执行翻译"""
        if not self.api_json.exists():
            return []

        translate_dict = json.loads(self.api_json.read_text(encoding='utf-8'))
        items = list(translate_dict.items())
        return [items[i:i + self.batch_size] for i in range(0, len(items), self.batch_size)]

    def _estimate_for_batches(self, batches):
        """为批次估算token和成本"""
        if not batches:
            return 0, 0.0

        total_tokens = 0
        estimated_cost = 0
        system_tokens = self._estimate_tokens(self.system_prompt)

        for batch in batches:
            if self.should_stop():
                break

            prompt = self._build_batch_prompt(batch)
            if not prompt:
                continue

            user_tokens = self._estimate_tokens(prompt)
            format_overhead = 10  # 简化开销
            input_tokens = system_tokens + user_tokens + format_overhead
            output_tokens = int(user_tokens * 0.8)
            total_tokens += input_tokens + output_tokens
            estimated_cost += (input_tokens * 2.0 + output_tokens * 3.0) / 1_000_000

        return total_tokens, estimated_cost

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """根据字符类型估算文本的token数量"""
        if not text:
            return 0

        try:
            # 统计中文字符和英文字符
            chinese_chars = sum(1 for char in text if '\u4e00' <= char <= '\u9fff')
            english_chars = len(text) - chinese_chars

            # 按照比例估算token
            # 1个中文字符 ≈ 0.6个token，1个英文字符 ≈ 0.3个token
            estimated_tokens = int(chinese_chars * 0.6 + english_chars * 0.3)

            # 确保至少返回1个token
            return max(1, estimated_tokens)

        except Exception as e:
            log_print(f"估算token数量失败: {str(e)}，使用回退估算")
            return len(text) // 3  # 回退方案

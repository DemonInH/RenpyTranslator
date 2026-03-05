import os

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QMainWindow, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget


class LogWindow(QWidget):
    MAX_LOG_LINES = 1000  # 最大显示日志条数
    CHECK_INTERVAL = 300  # 检查间隔（毫秒）

    def __init__(self):
        super().__init__()
        self.btn_clear = None
        self.text_edit = None
        self.file_path = 'log.txt'
        self.timer = None
        self.last_modified = None
        self.last_size = 0
        self.initUI()
        self.init_file_monitor()

    def initUI(self):
        self.setWindowTitle("日志查看器")
        self.setGeometry(200, 200, 1000, 600)

        # 创建文本显示区域
        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)

        # 创建控制按钮
        self.btn_clear = QPushButton("清空日志")
        # noinspection PyUnresolvedReferences
        self.btn_clear.clicked.connect(self.clear_log_file)

        # 布局设置
        layout = QVBoxLayout()
        layout.addWidget(self.text_edit)
        layout.addWidget(self.btn_clear)

        self.setLayout(layout)

        # 初始化日志内容
        self.load_initial_logs()

    def init_file_monitor(self):
        # 创建定时器监控文件变化
        self.timer = QTimer()
        # noinspection PyUnresolvedReferences
        self.timer.timeout.connect(self.check_file_changes)
        self.timer.start(self.CHECK_INTERVAL)

    def load_initial_logs(self):
        """加载初始日志内容"""
        if os.path.exists(self.file_path):
            with open(self.file_path, "r", encoding="utf-8") as f:
                content = f.read()
                self.process_new_content(content)
                self.last_size = os.path.getsize(self.file_path)
                self.last_modified = os.path.getmtime(self.file_path)

    def check_file_changes(self):
        """检查文件变化并更新内容"""
        try:
            current_modified = os.path.getmtime(self.file_path)
            current_size = os.path.getsize(self.file_path)

            if current_modified != self.last_modified:
                # 检测到文件变化
                if current_size < self.last_size:
                    # 文件被截断的情况（如清空操作）
                    self.text_edit.clear()
                self.last_modified = current_modified

                # 读取新增内容
                with open(self.file_path, "r", encoding="utf-8") as f:
                    f.seek(self.last_size)
                    new_content = f.read()
                    self.last_size = current_size
                    if new_content:
                        self.process_new_content(new_content)

        except FileNotFoundError:
            self.text_edit.setPlainText("日志文件不存在")
        except Exception as e:
            self.text_edit.appendPlainText(f"读取错误: {str(e)}")

    def process_new_content(self, content):
        """处理新内容并更新显示"""
        # 分割为行并过滤空行
        new_lines = [line.strip() for line in content.split('\n') if line.strip()]

        # 添加新内容
        for line in new_lines:
            self.text_edit.appendPlainText(line)

        # 限制最大显示行数
        line_count = self.text_edit.document().lineCount()
        if line_count > self.MAX_LOG_LINES:
            cursor = self.text_edit.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            cursor.select(cursor.SelectionType.BlockUnderCursor)
            for _ in range(line_count - self.MAX_LOG_LINES):
                cursor.deleteChar()

    def clear_log_file(self):
        """清空日志文件"""
        try:
            # 清空文件内容
            with open(self.file_path, "w", encoding="utf-8") as f:
                f.write("")
            # 重置监控状态
            self.last_size = 0
            self.last_modified = os.path.getmtime(self.file_path)
            self.text_edit.clear()
        except Exception as e:
            self.text_edit.appendPlainText(f"清空失败: {str(e)}")

    def closeEvent(self, event):
        """窗口关闭时停止定时器"""
        self.timer.stop()
        event.accept()

from PyQt6.QtCore import pyqtSignal, Qt
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout, QLabel, QListWidget, QLineEdit, QPushButton, QMessageBox


class ReplaceWindow(QDialog):
    submitted = pyqtSignal(dict)  # 定义提交信号

    def __init__(self, set1, set2, parent=None):
        super().__init__(parent)
        self.set1 = set1
        self.set2 = set2
        self.input_widgets = {}  # 存储输入框的字典
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("替换输入窗口")
        self.setMinimumSize(400, 300)

        main_layout = QHBoxLayout()

        # 左侧列表展示set1
        left_layout = QVBoxLayout()
        left_layout.addWidget(QLabel("原始术语"))
        self.list_widget = QListWidget()
        self.list_widget.addItems(sorted(self.set1))  # 排序后显示
        left_layout.addWidget(self.list_widget)

        # 右侧输入区域展示set2
        right_layout = QVBoxLayout()
        right_layout.addWidget(QLabel("替换输入"))

        # 动态生成输入框
        for item in sorted(self.set2):  # 排序后显示
            item_layout = QHBoxLayout()
            item_layout.addWidget(QLabel(str(item)))
            input_box = QLineEdit()
            self.input_widgets[item] = input_box
            item_layout.addWidget(input_box)
            right_layout.addLayout(item_layout)

        # 提交按钮
        btn_submit = QPushButton("提交数据")
        btn_submit.clicked.connect(self.on_submit)
        right_layout.addWidget(btn_submit, alignment=Qt.AlignmentFlag.AlignBottom)

        main_layout.addLayout(left_layout, 40)  # 左侧占40%宽度
        main_layout.addLayout(right_layout, 60)  # 右侧占60%宽度
        self.setLayout(main_layout)

    def on_submit(self):
        """收集所有输入数据并发射信号"""
        result = {}
        for key, widget in self.input_widgets.items():
            if widget.text().strip() == "":
                QMessageBox.warning(self, "提示", "请将替换输入完整！", QMessageBox.StandardButton.Close)
                return
            result[key] = widget.text().strip()
        self.submitted.emit(result)
        self.accept()

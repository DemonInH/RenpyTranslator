import re
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QLabel, QScrollArea, QHBoxLayout, QWidget, QLineEdit, QPushButton, \
    QMessageBox, QListWidget

from my_log import log_print


class FontReplaceDialog(QDialog):
    def __init__(self, parent, game_main_path: str, fonts_strings: set[str], tl_path: str):
        super().__init__(parent)
        self.game_main_path = game_main_path
        self.fonts_strings = fonts_strings
        self.replace_mapping: dict[str, str] = {}  # 原始字体到替换字体的映射
        self.tl_path = tl_path
        self.style_fonts: list[str] = []
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("字体替换")
        self.setMinimumSize(600, 400)

        # 读取并提取style.rpy中的字体
        self.extract_fonts_from_style()

        # 主布局
        main_layout = QVBoxLayout()

        # 添加说明标签
        info_label = QLabel("请输入要替换的字体名称，为空则不替换该字体：")
        main_layout.addWidget(info_label)

        if self.style_fonts:
            style_group_layout = QVBoxLayout()

            # 添加信息标题
            style_title_label = QLabel("从style.rpy提取的字体：")
            style_title_label.setFixedHeight(15)
            style_group_layout.addWidget(style_title_label)

            # 创建字体列表
            style_list_widget = QListWidget()
            style_list_widget.addItems(sorted(self.style_fonts))
            style_list_widget.setFixedHeight(90)

            style_group_layout.addWidget(style_list_widget)

            main_layout.addLayout(style_group_layout)

        # 创建滚动区域以容纳可能较多的输入框
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_content = QWidget()
        scroll_layout = QVBoxLayout(scroll_content)

        # 为每个字体创建输入框
        for font in self.fonts_strings:
            row_layout = QHBoxLayout()

            # 字体名称标签
            font_label = QLabel(f"{font}:")
            font_label.setFixedWidth(200)
            font_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            # 替换输入框
            replace_edit = QLineEdit()
            replace_edit.setPlaceholderText(f"替换为... (原: {font})")
            # 存储原始字体与输入框的关联
            self.replace_mapping[font] = replace_edit

            row_layout.addWidget(font_label)
            row_layout.addWidget(replace_edit)
            scroll_layout.addLayout(row_layout)

        scroll_area.setWidget(scroll_content)
        main_layout.addWidget(scroll_area)

        # 按钮区域
        btn_layout = QHBoxLayout()

        # 取消按钮
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)

        # 提交按钮
        submit_btn = QPushButton("提交替换")
        submit_btn.clicked.connect(self.process_replacement)

        btn_layout.addStretch()
        btn_layout.addWidget(cancel_btn)
        btn_layout.addWidget(submit_btn)

        main_layout.addLayout(btn_layout)
        self.setLayout(main_layout)

    def process_replacement(self):
        """处理字体替换逻辑"""
        # 收集替换映射
        replacement = {}
        for original_font, edit in self.replace_mapping.items():
            new_font = edit.text().strip()
            if new_font and new_font != original_font:
                replacement[original_font] = new_font

        if not replacement:
            QMessageBox.information(self, "提示", "没有需要替换的字体设置")
            return

        # 执行替换
        try:
            count = self.replace_fonts_in_files(replacement)
            QMessageBox.information(
                self, "成功",
                f"字体替换完成，共处理 {count} 个文件"
            )
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "错误", f"替换过程出错: {str(e)}")

    def replace_fonts_in_files(self, replacement: dict[str, str]) -> int:
        """替换RPY文件中的字体"""
        game_dir = Path(self.game_main_path) / "game"
        if not game_dir.exists():
            raise FileNotFoundError(f"游戏目录不存在: {game_dir}")

        # 编译正则表达式，匹配所有字体定义
        # pattern = re.compile(r'(font\s+["\'])([^"\']+\.(?:ttf|otf))(["\'])', re.IGNORECASE)
        pattern = re.compile(r'(["\'])([^"\']+\.(?:ttf|otf))(["\'])', re.IGNORECASE)

        file_count = 0

        # 递归查找所有.rpy文件
        for rpy_file in game_dir.rglob("*.rpy"):
            # 跳过翻译目录
            if "tl" in rpy_file.parts:
                continue

            try:
                # 读取文件内容
                content = rpy_file.read_text(encoding='utf-8', errors='ignore')
                original_content = content

                # 替换所有匹配的字体
                def replace_match(match):
                    prefix = match.group(1)
                    font_name = match.group(2)
                    suffix = match.group(3)

                    # 如果当前字体需要替换，则返回替换后的值
                    for original, new in replacement.items():
                        if font_name.lower() == original.lower():
                            return f"{prefix}{new}{suffix}"
                    return match.group(0)  # 不替换

                content = pattern.sub(replace_match, content)

                # 如果内容有变化，则写入文件
                if content != original_content:
                    rpy_file.write_text(content, encoding='utf-8')
                    file_count += 1

            except Exception as e:
                print(f"处理文件 {rpy_file} 时出错: {str(e)}")
                continue

        return file_count

    def extract_fonts_from_style(self):
        """从style.rpy文件中提取字体"""
        try:
            # 构建style.rpy文件路径
            style_file = Path(self.tl_path) / "style.rpy"

            # 检查文件是否存在
            if style_file.exists() and style_file.is_file():
                # 读取文件内容
                content = style_file.read_text(encoding='utf-8', errors='ignore')

                # 正则表达式匹配字体文件（xxx.ttf或xxx.otf）
                font_pattern = re.compile(r'["\']([^"\']+\.(?:ttf|otf))["\']', re.IGNORECASE)
                matches = font_pattern.findall(content)

                # 去重并存储匹配到的字体
                if matches:
                    self.style_fonts = list(set(matches))  # 去重
                    self.style_fonts.sort()  # 排序

        except Exception as e:
            log_print(f"提取字体时出错: {str(e)}")

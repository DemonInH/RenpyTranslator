from PyQt6.QtGui import QFont, QColor, QFontDatabase, QPalette
from PyQt6.QtWidgets import QWidget, QColorDialog, QMessageBox, QStyledItemDelegate, QApplication, QLineEdit

from my_log import log_print
from ui_style_edit_window import Ui_StyleEdit


class StyleDelegate(QStyledItemDelegate):
    """自定义代理，用于应用奇偶行样式"""

    def __init__(self, odd_style, even_style, parent=None):
        super().__init__(parent)

        # 获取系统默认字体和颜色
        self.system_font = QApplication.font()  # 获取系统默认字体
        # noinspection PyUnresolvedReferences
        self.default_text_color = self.parent().palette().color(QPalette.ColorRole.Text) \
            if parent else QColor(0, 0, 0)
        # noinspection PyUnresolvedReferences
        self.default_bg_color = self.parent().palette().color(QPalette.ColorRole.Base) \
            if parent else QColor(255, 255, 255)
        self.odd_style = odd_style
        self.even_style = even_style

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)

        # 根据行号选择样式
        if index.row() % 2 == 1:
            style = self.even_style
        else:  # 奇数行
            style = self.odd_style

        # 应用字体
        option.font = style["font"]

        # 应用文字颜色
        text_color = style.get("text_color", self.default_text_color)
        option.palette.setColor(QPalette.ColorRole.Text, text_color)

        # 应用背景颜色
        bg_color = style.get("bg_color")
        if bg_color:
            option.backgroundBrush = bg_color

    def createEditor(self, parent, option, index):
        # 创建编辑器（这里使用QLineEdit，可根据需要更换为其他控件）
        editor = QLineEdit(parent)

        # 根据行号获取对应样式
        if index.row() % 2 == 1:
            style = self.even_style
        else:
            style = self.odd_style

        # 应用字体样式
        editor.setFont(style["font"])

        # 应用文字颜色
        palette = editor.palette()
        palette.setColor(QPalette.ColorRole.Text, style["text_color"])
        palette.setColor(QPalette.ColorRole.Base, style["bg_color"])
        editor.setPalette(palette)

        return editor


class StyleEditWindow(QWidget):

    def __init__(self, parent=None, odd_style=None, even_style=None):
        # 关键修改：设置窗口标志为独立窗口
        super().__init__()
        self.ui = Ui_StyleEdit()
        self.ui.setupUi(self)

        self.parent = parent
        # 获取系统默认值
        self.system_font = QApplication.font()  # 系统默认字体
        self.default_text_color = self.palette().color(QPalette.ColorRole.Text)
        self.default_bg_color = self.palette().color(QPalette.ColorRole.Base)

        # 初始化样式
        self.odd_style = odd_style
        self.even_style = even_style

        self.system_fonts = sorted(QFontDatabase.families())

        self.init_connection()
        # 下拉框添加系统字体
        self.ui.comboBox_odd_font.addItems(self.system_fonts)
        self.ui.comboBox_even_font.addItems(self.system_fonts)

        self.restore_all_status()

    def init_connection(self):
        self.ui.btn_odd_text_color.clicked.connect(lambda: self.choose_color(True, True))
        self.ui.btn_even_text_color.clicked.connect(lambda: self.choose_color(False, True))
        self.ui.btn_odd_bg_color.clicked.connect(lambda: self.choose_color(True, False))
        self.ui.btn_even_bg_color.clicked.connect(lambda: self.choose_color(False, False))

        self.ui.btn_odd_text_color_reset.clicked.connect(lambda: self.reset_color(True, True))
        self.ui.btn_even_text_color_reset.clicked.connect(lambda: self.reset_color(False, True))
        self.ui.btn_odd_bg_color_reset.clicked.connect(lambda: self.reset_color(True, False))
        self.ui.btn_even_bg_color_reset.clicked.connect(lambda: self.reset_color(False, False))

        self.ui.btn_reset.clicked.connect(self.reset_to_default)
        self.ui.btn_apply.clicked.connect(self.apply_style)
        self.ui.btn_cancel.clicked.connect(self.close)

    def restore_all_status(self):
        """恢复组件状态"""
        self._restore_status(True)
        self._restore_status(False)

    def _restore_status(self, is_odd):
        """根据变量切换"""
        style = self.odd_style if is_odd else self.even_style
        combobox = self.ui.comboBox_odd_font if is_odd else self.ui.comboBox_even_font
        spinbox = self.ui.spinBox_odd_size if is_odd else self.ui.spinBox_even_size
        label_text = self.ui.label_odd_text_color if is_odd else self.ui.label_even_text_color
        label_bg = self.ui.label_odd_bg_color if is_odd else self.ui.label_even_bg_color

        font_family = style["font"].family()
        if font_family in self.system_fonts:
            combobox.setCurrentText(font_family)
        spinbox.setValue(style["font"].pointSize())
        label_text.setStyleSheet(f"background-color: {style['text_color'].name()};")
        label_bg.setStyleSheet(f"background-color: {style['bg_color'].name()};")

    def pop_message_box(self, msg, box_type='warning'):
        """弹出提示框"""
        if box_type == 'warning':
            QMessageBox.warning(self, "提示", msg, QMessageBox.StandardButton.Close)
        elif box_type == 'information':
            QMessageBox.information(self, "提示", msg, QMessageBox.StandardButton.Close)
        elif box_type == 'question':
            reply = QMessageBox.question(self, "确认", msg,
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            return reply == QMessageBox.StandardButton.Yes
        return None

    def choose_color(self, is_odd, is_text):
        """选择颜色"""
        if is_odd:
            color_label = self.ui.label_odd_text_color if is_text else self.ui.label_odd_bg_color
        else:
            color_label = self.ui.label_even_text_color if is_text else self.ui.label_even_bg_color
        current_color = QColor()

        # 从标签获取当前颜色
        style = color_label.styleSheet()
        if "background-color:" in style:
            color_str = style.split("background-color:")[1].strip("; ")
            current_color = QColor(color_str)

        # 打开颜色选择对话框
        color = QColorDialog.getColor(current_color, self, "选择颜色")
        if color.isValid():
            color_label.setStyleSheet(f"background-color: {color.name()};")
            # 更新样式字典
            if is_odd:
                self.odd_style["text_color" if is_text else "bg_color"] = color
            else:
                self.even_style["text_color" if is_text else "bg_color"] = color

    def reset_color(self, is_odd, is_text):
        """重置颜色"""
        if is_odd:
            color_label = self.ui.label_odd_text_color if is_text else self.ui.label_odd_bg_color
        else:
            color_label = self.ui.label_even_text_color if is_text else self.ui.label_even_bg_color
        default_color = self.default_text_color if is_text else self.default_bg_color
        color_label.setStyleSheet(f"background-color: {default_color.name()};")

    def reset_to_default(self):
        """重置为系统默认样式"""
        if self.system_font.family() in self.system_fonts:
            self.ui.comboBox_odd_font.setCurrentText(self.system_font.family())
            self.ui.comboBox_even_font.setCurrentText(self.system_font.family())
            self.ui.spinBox_odd_size.setValue(self.system_font.pointSize())
            self.ui.spinBox_even_size.setValue(self.system_font.pointSize())
            self.ui.label_odd_text_color.setStyleSheet(f"background-color: {self.default_text_color.name()};")
            self.ui.label_even_text_color.setStyleSheet(f"background-color: {self.default_text_color.name()};")
            self.ui.label_odd_bg_color.setStyleSheet(f"background-color: {self.default_bg_color.name()};")
            self.ui.label_even_bg_color.setStyleSheet(f"background-color: {self.default_bg_color.name()};")

            style = {
                "font": self.system_font,
                "text_color": self.default_text_color,
                "bg_color": self.default_bg_color
            }
            self.odd_style = style
            self.even_style = style

    def apply_style(self):
        """应用样式到主窗口的表格"""
        try:
            self.odd_style = {
                "font": QFont(self.ui.comboBox_odd_font.currentText(), self.ui.spinBox_odd_size.value()),
                "text_color": QColor(self.ui.label_odd_text_color.styleSheet().split(":")[1].strip("; ")),
                "bg_color": QColor(self.ui.label_odd_bg_color.styleSheet().split(":")[1].strip("; "))
            }
            self.even_style = {
                "font": QFont(self.ui.comboBox_even_font.currentText(), self.ui.spinBox_even_size.value()),
                "text_color": QColor(self.ui.label_even_text_color.styleSheet().split(":")[1].strip("; ")),
                "bg_color": QColor(self.ui.label_even_bg_color.styleSheet().split(":")[1].strip("; "))
            }
            # 通知主窗口更新样式
            if self.parent:
                # noinspection PyUnresolvedReferences
                self.parent.json_update_table_style(self.odd_style, self.even_style)
                # noinspection PyUnresolvedReferences
                self.parent.json_save_style_settings()
        except Exception as e:
            log_print(f"应用样式时报错：{str(e)}")

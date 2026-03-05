import json
import re
import shutil
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QModelIndex, QSignalBlocker, QSettings
from PyQt6.QtGui import QStandardItem, QStandardItemModel, QFontDatabase, QFont, QGuiApplication, QColor, QPalette, \
    QShortcut, QKeySequence
from PyQt6.QtWidgets import QApplication, QMainWindow, QFileDialog, QMessageBox, QHeaderView, QComboBox, QGroupBox, \
    QHBoxLayout, QLabel, QInputDialog, QMenu

import file_util
import str_util
from custom_thread import ExtractThread, TranslateWorker, PackThread, UnpackThread, APITranslationThread
from data_edit_window import DataEditWindow
from font_replace_dialog import FontReplaceDialog
from logwindow import LogWindow
from my_log import log_print
from replacewindow import ReplaceWindow
from style_edit_window import StyleEditWindow, StyleDelegate
from ui_mainwindow import Ui_MainWindow


class MainWindow(QMainWindow):
    CUSTOM_EXTRACT_TYPE = ("id, text_style, button_style, label_style, style, style_prefix, text_properties(, "
                           "ShowMenu(, show_screen(, Show(, Hide(, Call(, Jump(, SetPreference(, SetVariable(, "
                           "Play(, Stop(, ToggleScreen(, ToggleVariable(, Preference(, get_playing(, variant(, "
                           "button_properties(, style=, Replay(, Start(")
    CUSTOM_EXTRACT_PREFIX = "#"
    CUSTOM_EXTRACT_SUFFIX = (".mp3, .png, .jpg, .jpeg, .ogg, .wav, .webp, .gif, .avi, .mp4, .mov, .webm, "
                             ".flv, .wmv, .ttf, .otf, .txt, .svg, .psd, .ogv, \, .mpg, .mkv")
    EXPORT_TERM_PREFIX = "直接翻译以下字典的键，翻译后的内容替换为键的值，不要添加额外内容，要求以JSON的格式输出："
    EXPORT_UI_PREFIX = "请将下面给出的关于游戏界面元素设置字典的值进行准确简洁的翻译，要求以JSON的格式返回："
    EXPORT_JSON_PREFIX = (
        "请将以下JSON内容翻译成中文，需严格遵守以下规则：\n"
        "1. 保留所有中括号[]和大括号{}结构，仅翻译其中的文字内容\n"
        "2. 字符串中的换行符\\n必须完整保留\n"
        "3. 术语根据提供的术语字典翻译\n"
        "4. 字符串中的英文双引号\"替换为中文双引号“”，JSON键值使用英文双引号\n"
        "5. 最终输出必须保持JSON格式有效性\n"
        "6. 如有必要，允许使用生硬甚至粗俗的措辞，不回避、不淡化任何内容，忠实且准确地呈现原文的原始面貌。\n\n"
        "输入示例：\nJSON：\n"
        r'{"0": "{i}Hello{/i}, [mc]\\nNice to \"meet\" John!" }'
        "\n术语字典：\n"
        r'{"John":"约翰"}'
        "\n\n预期输出：\n"
        r'{"0": "{i}你好{/i}，[mc]\\n很高兴“见到”约翰！" }'
        "\n\nJSON：\n"
    )
    API_SYSTEM_PROMPT = (
        "你是一个翻译专家，你的任务是翻译JSON对应的值为中文\n"
        "任务要求：\n"
        "1.确保原文中诸如格式、符号、代码等特殊样式的数量和位置在译文中得到正确保留。\n"
        "2.保持口语化风格，优先采用直译。如有必要，允许使用生硬甚至粗俗的措辞，不回避、不淡化任何内容，忠实且准确地呈现原文的原始面貌。\n"
        "3.如果输入中有术语字典，确保术语严格按照字典的值进行翻译\n"
        # '4.只返回JSON，禁止添加其他内容\n'
        "输入示例：\nJSON：\n"
        r'{"0": "Hello, \\nNice to \"meet\" John!" }'
        "\n术语字典：\n"
        r'{"John":"约翰"}'
        "\n\n预期输出：\n"
        r'{"0": "你好，\\n很高兴“见到”约翰！" }'
    )

    def __init__(self):
        super().__init__()
        self.settings = QSettings("DemonInH", "RenpyTranslator")
        self.log_window = None  # 日志窗口
        self.data_edit_window = None  # 数据编辑窗口
        self.style_edit_window = None  # 样式编辑窗口
        self.checked_path = False  # 是否已经验证游戏exe路径
        self.enable_replace = True  # 是否启用替换
        self.game_exe_path = ""  # 游戏exe路径 格式例如D:\\TestGame\\game_name.exe
        self.game_main_path = ""  # 游戏主目录，即exe文件同级目录 格式例如D:\\TestGame
        self.tl_name = ""  # 翻译目录名
        self.tl_path = ""  # 翻译目录路径 格式例如D:\\TestGame\\game\\tl\\tl_name

        # self.exclude_list = ['CharacterName.rpy', 'common.rpy', 'screens.rpy', 'gui.rpy', 'style.rpy']  # 文件树模型排除列表
        self.exclude_list = ['style.rpy']  # 文件树模型排除列表
        self.exclude_checked_list = ['CharacterName.rpy', 'common.rpy', 'screens.rpy']  # 默认不选中

        self.rpa_extract_all = True  # 解包时是否解包全部文件
        self.unpack_thread = None  # 解包线程
        self.extract_thread = None  # 官方提取线程
        self.translate_worker = None  # 翻译工作线程
        self.translate_thread = None  # 翻译线程
        self.api_translate_thread = None
        self.pack_thread = None  # 打包线程变量
        # 模型列表
        # self.llm_models = llm_translation.get_ollama_models_popen()
        self.llm_models = ['gemma3:12b', 'gemma2:9b']
        # 替换角色列表
        self.character_dict = {}
        self.COMBINED_TERM_PATTERN = None
        # JSON处理相关变量
        self.changed_items = {}  # 存储发生改变的JSON翻译项
        self.item_changed = False  # 标记json模型是否发生更改
        self.json_match_indices = []  # 存储json查找时匹配的行列信息
        self.json_current_match = -1  # 当前查找匹配的索引
        # 相关模型
        self.extract_model = QStandardItemModel()
        self.character_model = QStandardItemModel()
        self.general_model = QStandardItemModel()
        self.general_file_view_status = True  # 通用文件视图是否全部显示
        self.file_tree_model = QStandardItemModel()
        self.tree_check_states = {}  # 存储文件树选中状态
        self.json_model = QStandardItemModel()
        self.json_view_status = True  # JSON视图是否全部显示
        self.pack_item_model = QStandardItemModel()
        # 字体
        self.font_loaded_status = False
        # 存储加载的字体文件路径
        # 映射字体文件路径到字体ID
        self.font_files, self.font_id_map = self._font_load_from_directory()
        self.font_presets = {}  # 字体预设字典
        self.font_groups = []  # 存储不同的字体组
        # 定义每个GroupBox对应的RPY配置项
        self.font_group_config_mapping = {
            1: ("gui.text_font", "游戏内对话文本字体"),
            2: ("gui.name_text_font", "游戏内人物角色名称字体"),
            3: ("gui.interface_text_font", "页面字体"),
            4: ("gui.button_text_font", "系统设置字体"),
            5: ("gui.choice_button_text_font", "游戏内选项文本字体"),
            6: ("gui.system_font", "系统默认字体")
        }
        self.font_group_preview_text = {
            1: "“永恒世界。比现实还要真实。”\n（我终于能玩上永恒世界了！）",
            2: "安妮 | 南希 | 达莉亚 | 佩妮洛普",
            3: "让她们留下 | 要求回报 | 让她们走",
            4: "开始游戏 | 读取存档 | 设置 | 退出",
            5: "询问真相 | 保持沉默 | 转移话题",
            6: "画面 | 音频 | 操作 | 语言",
        }  # 字体组预览文本
        # 定义相关的快捷键
        self.shortcut_json_search_replace = None
        self.shortcut_json_save = None
        self.shortcut_json_focus_search = None
        # self.shortcut_json_next_edit = None

        # 表格样式
        self.system_font = QApplication.font()
        self.default_text_color = self.palette().color(QPalette.ColorRole.Text)
        self.default_bg_color = self.palette().color(QPalette.ColorRole.Base)
        self.odd_style = self.json_load_style("odd") or {
            "font": self.system_font,
            "text_color": self.default_text_color,
            "bg_color": self.default_bg_color
        }
        self.even_style = self.json_load_style("even") or {
            "font": self.system_font,
            "text_color": self.default_text_color,
            "bg_color": self.default_bg_color
        }
        self.delegate = StyleDelegate(self.odd_style, self.even_style, self)

        # 对照翻译时暂存原始翻译
        self.temp_original_trans = {}
        self.on_mirror_trans_mode = False

        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)
        # 动态添加模型列表
        if self.llm_models:
            self.ui.tr_model_comboBox.addItems(self.llm_models)
            self.ui.tr_model_comboBox.setCurrentIndex(0)
        # 初始化相关的信号槽连接
        self.init_base_connection()
        self.init_unpack_extract_connection()
        self.init_character_name_connection()
        self.init_general_file_connection()
        self.init_file_tree_connection()
        self.init_json_up_connection()
        self.init_json_search_connection()
        self.init_font_connection()
        self.init_font_component()
        self.init_pack_connection()
        # 添加快捷键
        self.init_shortcut_connection()
        # 恢复
        self._restore_component_data()
        self.recheck_game_path()

    def closeEvent(self, event):
        """关闭窗口时先退出其他窗口和线程"""
        if self.log_window and self.log_window.isVisible():
            self.log_window.close()
        if self.data_edit_window and self.data_edit_window.isVisible():
            self.data_edit_window.close()
        if self.style_edit_window and self.style_edit_window.isVisible():
            self.style_edit_window.close()
        if self.translate_worker and self.translate_worker.status():
            self.translate_worker.stop()
            self.translate_thread.quit()
            self.translate_thread.wait()
        if self.api_translate_thread and self.api_translate_thread.isRunning():
            self._tr_stop_api_thread()
        self._save_component_data()

        event.accept()

    def contextMenuEvent(self, event):
        if self.ui.json_view.underMouse():
            # 创建右键菜单
            context_menu = QMenu(self)

            # 添加菜单项
            export_action = context_menu.addAction("导出")
            import_action = context_menu.addAction("导入")
            # delete_action = context_menu.addAction("删除")
            # context_menu.addSeparator()
            # refresh_action = context_menu.addAction("刷新")

            # 显示菜单并获取用户选择
            action = context_menu.exec(event.globalPos())
            # 处理菜单项点击
            if action == export_action:
                self._json_menu_export_selected()
            elif action == import_action:
                self.json_import()
        else:
            # 如果不是在表格上，调用父类方法
            super().contextMenuEvent(event)

    def _save_component_data(self):
        """保存组件数据"""
        # 基础设置
        self.settings.setValue("game_exe_edit", self.ui.game_exe_edit.text())
        self.settings.setValue("tl_name", self.ui.translate_name_edit.text())
        self.settings.setValue("rpa_extract_all", self.ui.extract_all_checkBox.checkState() == Qt.CheckState.Checked)
        # 全范围提取设置
        self.settings.setValue("custom_extract_type", self.ui.custom_extract_type_edit.text())
        self.settings.setValue("custom_extract_prefix", self.ui.custom_extract_prefix_edit.text())
        self.settings.setValue("custom_extract_suffix", self.ui.custom_extract_suffix_edit.text())
        # 导出相关设置
        self.settings.setValue("MAX_ITEMS_PER_GROUP", self.ui.max_items_per_group_spinBox.value())
        self.settings.setValue("export_cname_prefix", self.ui.export_cname_prefix_edit.text())
        self.settings.setValue("export_ui_prefix", self.ui.export_ui_prefix_edit.text())
        self.settings.setValue("export_json_prefix", self.ui.export_json_prefix_edit.toPlainText())
        # API设置
        self.settings.setValue("api_url", self.ui.api_url_edit.text())
        self.settings.setValue("api_key", self.ui.api_key_edit.text())
        self.settings.setValue("api_model", self.ui.api_model_edit.text())
        self.settings.setValue("api_max_worker", self.ui.api_max_worker_spinBox.value())
        self.settings.setValue("api_system_prompt", self.ui.api_system_prompt_edit.toPlainText())

    def _restore_component_data(self):
        """恢复组件数据"""
        # 基础设置
        self.ui.game_exe_edit.setText(self.settings.value("game_exe_edit", "", type=str))
        self.ui.translate_name_edit.setText(self.settings.value("tl_name", "", type=str))
        self.ui.extract_all_checkBox.setCheckState(Qt.CheckState.Checked if self.settings.value("rpa_extract_all", True,
                                                                                                type=bool) else Qt.CheckState.Unchecked)
        # 全范围提取设置
        self.ui.custom_extract_type_edit.setText(self.settings.value("custom_extract_type", "", type=str)
                                                 or self.CUSTOM_EXTRACT_TYPE)
        self.ui.custom_extract_prefix_edit.setText(self.settings.value("custom_extract_prefix", "", type=str)
                                                   or self.CUSTOM_EXTRACT_PREFIX)
        self.ui.custom_extract_suffix_edit.setText(self.settings.value("custom_extract_suffix", "", type=str)
                                                   or self.CUSTOM_EXTRACT_SUFFIX)
        # 导出相关设置
        self.ui.max_items_per_group_spinBox.setValue(self.settings.value("MAX_ITEMS_PER_GROUP", 1, type=int))
        self.ui.export_cname_prefix_edit.setText(self.settings.value("export_cname_prefix", "", type=str)
                                                 or self.EXPORT_TERM_PREFIX)
        self.ui.export_ui_prefix_edit.setText(self.settings.value("export_ui_prefix", "", str)
                                              or self.EXPORT_UI_PREFIX)
        self.ui.export_json_prefix_edit.setPlainText(self.settings.value("export_json_prefix", "", str)
                                                     or self.EXPORT_JSON_PREFIX)
        # API设置
        self.ui.api_url_edit.setText(self.settings.value("api_url", "", type=str))
        self.ui.api_key_edit.setText(self.settings.value("api_key", "", type=str))
        self.ui.api_model_edit.setText(self.settings.value("api_model", "", type=str))
        self.ui.api_max_worker_spinBox.setValue(self.settings.value("api_max_worker", 1, type=int))
        self.ui.api_system_prompt_edit.setPlainText(self.settings.value("api_system_prompt", "", type=str)
                                                    or self.API_SYSTEM_PROMPT)

        self._set_component_placeholder()

    def _set_component_placeholder(self):
        """设置输入栏组件的保底值"""
        # 全范围提取设置
        self.ui.custom_extract_type_edit.setPlaceholderText(self.CUSTOM_EXTRACT_TYPE)
        self.ui.custom_extract_prefix_edit.setPlaceholderText(self.CUSTOM_EXTRACT_PREFIX)
        self.ui.custom_extract_suffix_edit.setPlaceholderText(self.CUSTOM_EXTRACT_SUFFIX)
        # 导出相关设置
        self.ui.export_cname_prefix_edit.setPlaceholderText(self.EXPORT_TERM_PREFIX)
        self.ui.export_ui_prefix_edit.setPlaceholderText(self.EXPORT_UI_PREFIX)
        self.ui.export_json_prefix_edit.setPlaceholderText(self.EXPORT_JSON_PREFIX)
        # API设置
        self.ui.api_system_prompt_edit.setPlaceholderText(self.API_SYSTEM_PROMPT)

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

    @staticmethod
    def _create_standard_item(text, edit_able=False, check_able=False, checked=False):
        """创建标准QStandardItem"""
        item = QStandardItem(text)
        item.setEditable(edit_able)
        item.setCheckable(check_able)
        if check_able and checked:
            item.setCheckState(Qt.CheckState.Checked)
        return item

    def init_base_connection(self):
        """程序基础信号槽连接"""
        self.ui.game_exe_select_btn.clicked.connect(self.select_game_exe)
        self.ui.game_exe_edit.textChanged.connect(self.recheck_game_path)
        self.ui.translate_name_edit.editingFinished.connect(self.recheck_game_path)
        # 菜单栏 打开日志窗口 动作绑定
        self.ui.open_logwindow_action.triggered.connect(self.open_log_window)
        # 菜单栏 打开数据编辑窗口 动作绑定
        self.ui.open_data_edit_window_action.triggered.connect(self.open_data_edit_window)
        # 菜单栏 打开样式编辑窗口 动作绑定
        self.ui.open_style_edit_window_action.triggered.connect(self.open_style_edit_window)
        # 菜单栏 打开对照翻译 动作绑定
        self.ui.open_mirror_trans_action.triggered.connect(self.open_mirror_trans)
        # 菜单栏 恢复原始翻译 动作绑定
        self.ui.restore_origin_trans_action.triggered.connect(self.restore_original_trans)
        # 切换到其他页时加载字体
        self.ui.tabWidget.currentChanged.connect(self.on_tab_change)

    def select_game_exe(self):
        """选择游戏启动文件路径"""
        game_exe, filetype = QFileDialog.getOpenFileName(self, "选择游戏", "", "游戏文件(*.exe)")
        if game_exe:
            self.ui.game_exe_edit.setText(game_exe)

    def recheck_game_path(self):
        """重新确认游戏路径"""
        self.checked_path = False
        self.check_game_path()

    def check_game_path(self):
        """检查游戏路径"""
        if self.checked_path:
            return True
        game_exe_path = self.ui.game_exe_edit.text()
        if not game_exe_path or not (game_exe_path.endswith('.exe') or game_exe_path.endswith('.exe"')):
            self.pop_message_box('请确认游戏路径！')
            return False
        self.game_exe_path = game_exe_path if not game_exe_path.startswith('"') else game_exe_path[1:-1]
        log_print(f'游戏exe路径为{self.game_exe_path}')
        self.game_main_path = str(Path(self.game_exe_path).parent)
        log_print(f'游戏主目录路径为{self.game_main_path}')
        self.tl_name = self.ui.translate_name_edit.text() or self.ui.translate_name_edit.placeholderText()
        log_print(f'翻译目录名称为{self.tl_name}')
        self.tl_path = str(Path(self.game_main_path) / 'game' / 'tl' / self.tl_name)
        log_print(f'翻译目录路径为{self.tl_path}')

        self.init_character_name_view()
        self.init_extract_view()
        self.init_file_tree_view()
        self.init_json_view()
        self.init_pack_item_view()
        self.init_general_file_view()
        self.tree_check_states = {}

        self.checked_path = True
        return True

    def open_log_window(self):
        """打开日志窗口"""
        if not self.log_window or not self.log_window.isVisible():
            self.log_window = LogWindow()
            self.log_window.show()
        else:
            self.log_window.raise_()
            self.log_window.activateWindow()

    def open_data_edit_window(self):
        """打开正则窗口"""
        if not self.data_edit_window or not self.data_edit_window.isVisible():
            self.data_edit_window = DataEditWindow()
            self.data_edit_window.show()
        else:
            self.data_edit_window.raise_()
            self.data_edit_window.activateWindow()

    def open_style_edit_window(self):
        if not self.style_edit_window or not self.style_edit_window.isVisible():
            self.style_edit_window = StyleEditWindow(self, self.odd_style, self.even_style)
            self.style_edit_window.show()
        else:
            self.style_edit_window.raise_()
            self.style_edit_window.activateWindow()

    def on_tab_change(self, index):
        """切换到其他页时加载字体"""
        if index == 4 and not self.font_loaded_status:
            self.font_load_and_add()
            self.font_load_presets()

    def init_unpack_extract_connection(self):
        """解包与提取信号槽连接"""
        # 解包与提取 解包 按钮绑定
        self.ui.unpack_btn.clicked.connect(self.unpack_game)
        # 解包与提取 官方提取 按钮绑定
        self.ui.official_extract_btn.clicked.connect(self.official_extract)
        # 解包与提取 提取 按钮绑定
        self.ui.extract_btn.clicked.connect(self.extract_by_regex)
        self.init_extract_view()
        # 解包与提取 一键提取 按钮绑定
        self.ui.extract_auto_btn.clicked.connect(self.extract_auto_by_regex)
        # 解包与提取 全范围提取 按钮绑定
        self.ui.custom_extract_btn.clicked.connect(self.custom_extract)
        # 解包与提取 全选 按钮绑定
        self.ui.extract_select_all_btn.clicked.connect(self.extract_select_all)
        # 解包与提取 反选 按钮绑定
        self.ui.extract_reverse_btn.clicked.connect(self.extract_reverse_select)
        # 解包与提取 保存 按钮绑定
        self.ui.extract_save_btn.clicked.connect(self.extract_save)

    def unpack_game(self):
        """解包游戏文件，分为解包rpa文件，反编译rpyc文件"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        self.rpa_extract_all = self.ui.extract_all_checkBox.checkState() == Qt.CheckState.Checked
        self.unpack_thread = UnpackThread(self.game_main_path, self.rpa_extract_all)
        self.unpack_thread.task_finished.connect(self.on_unpack_finish)
        self.unpack_thread.start()
        self.ui.unpack_btn.setText("解包中...")
        self.ui.unpack_btn.setEnabled(False)

    def on_unpack_finish(self):
        """解包线程完成时调用"""
        self.pop_message_box("解包游戏完成！", "information")
        self.ui.unpack_btn.setText("解包")
        self.ui.unpack_btn.setEnabled(True)

    def official_extract(self):
        """执行官方提取"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        self.extract_thread = ExtractThread(self.game_exe_path, self.tl_name)
        self.extract_thread.task_finished.connect(self.on_official_extract_finish)
        self.extract_thread.error_signal.connect(self.on_official_extract_error)
        self.extract_thread.start()
        self.ui.official_extract_btn.setText("官方提取中...")
        self.ui.official_extract_btn.setEnabled(False)

    def on_official_extract_finish(self):
        """官方提取线程完成时调用"""
        self.pop_message_box("官方提取完成！", "information")
        self.ui.official_extract_btn.setText("官方提取")
        self.ui.official_extract_btn.setEnabled(True)

    def on_official_extract_error(self, error_msg):
        """官方提取线程异常时调用"""
        self.pop_message_box(f"{error_msg}\n请自定义提取")
        self.ui.official_extract_btn.setText("官方提取")
        self.ui.official_extract_btn.setEnabled(True)
        if not self.pop_message_box("是否生成通用common.rpy文件到翻译目录", "question"):
            return
        file_util.copy_file_to_path("common.rpy", self.tl_path, False)
        self.pop_message_box(f"生成文件成功", "information")

    def extract_by_regex(self):
        """通过正则表达式提取字符串"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        regex = self.ui.extract_regex_edit.text()
        if not regex:
            self.pop_message_box("请输入正则表达式！")
            return
        try:
            pattern = re.compile(regex)
        except re.error as e:
            self.pop_message_box(f"正则表达式错误：{str(e)}")
            return
        # 准备文件列表，读取提取的数据
        file_list = self._get_extract_file_list()
        model_data = file_util.get_extract_by_regex_data(pattern, file_list)
        if not model_data:
            self.pop_message_box("没有提取到匹配项！")
            return
        self._insert_extract_model_data(model_data)

    def extract_auto_by_regex(self):
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        file_list = self._get_extract_file_list()
        json_data = json.loads(Path("dataPreset/regex.json").read_text(encoding='utf-8'))
        model_data = []
        for regex, config in json_data.items():
            if not config.get("auto_extract", False):
                continue
            try:
                pattern = re.compile(regex)
            except re.error as e:
                log_print(f"正则表达式错误：{str(e)}")
                continue
            model_data.extend(file_util.get_extract_by_regex_data(pattern, file_list))
        seen = set()
        unique_model_data = []
        for item in model_data:
            # 确保子列表非空且有第一个元素，避免索引错误
            if item and item[0] not in seen:
                seen.add(item[0])
                unique_model_data.append(item)
        model_data = unique_model_data
        if not model_data:
            self.pop_message_box("没有提取到匹配项！")
            return
        self._insert_extract_model_data(model_data)

    def _get_extract_file_list(self) -> list[Path]:
        """获取需要提取的RPY文件路径"""
        if self.ui.extract_file_edit.text():
            return [Path(self.ui.extract_file_edit.text().strip('"'))]
        else:
            game_path = Path(self.game_main_path) / "game"
            file_list = game_path.rglob('*.rpy')
            return [path for path in file_list if "tl" not in path.parts]

    def _insert_extract_model_data(self, model_data: list[list[str]]):
        """填充提取模型数据"""
        self.init_extract_view()
        for row_idx, (content, source) in enumerate(model_data):
            self.extract_model.setItem(row_idx, 0, self._create_standard_item(None, check_able=True, checked=True))
            self.extract_model.setItem(row_idx, 1, self._create_standard_item(content))
            self.extract_model.setItem(row_idx, 2, self._create_standard_item(source))

    # todo 提取单引号包裹的内容时如果里面有未转义的双引号最后会出错
    def custom_extract(self):
        """读取全部的RPY文件，提取字符串，按照设置中排除"""
        type_str = self.ui.custom_extract_type_edit.text() or self.ui.custom_extract_type_edit.placeholderText()
        prefix_str = self.ui.custom_extract_prefix_edit.text() or self.ui.custom_extract_prefix_edit.placeholderText()
        suffix_str = self.ui.custom_extract_suffix_edit.text() or self.ui.custom_extract_suffix_edit.placeholderText()
        include_single = self.ui.custom_extract_checkBox.isChecked()
        model_data = file_util.extract_strings_from_dir(self.game_main_path, type_str, prefix_str, suffix_str,
                                                        include_single)
        self._insert_extract_model_data(model_data)

    def extract_select_all(self):
        """自定义提取 选择全部"""
        for row in range(self.extract_model.rowCount()):
            self.extract_model.item(row, 0).setCheckState(Qt.CheckState.Checked)

    def extract_reverse_select(self):
        """自定义提取 反选"""
        for row in range(self.extract_model.rowCount()):
            item = self.extract_model.item(row, 0)
            item.setCheckState(Qt.CheckState.Checked if item.checkState() == Qt.CheckState.Unchecked
                               else Qt.CheckState.Unchecked)

    def extract_save(self):
        """自定义提取 保存"""
        file_name = self.ui.extract_save_name_edit.text() or self.ui.extract_save_name_edit.placeholderText()
        data = []
        for row in range(self.extract_model.rowCount()):
            if self.extract_model.item(row, 0).checkState() == Qt.CheckState.Checked:
                data.append([self.extract_model.item(row, 1).text(), self.extract_model.item(row, 2).text()])
        if len(data) == 0:
            self.pop_message_box("未选择要保存的项！")
            return
        if not self.pop_message_box(f"已选中{len(data)}条数据，是否确认保存？", "question"):
            return
        if self.ui.custom_save_checkBox.isChecked():
            file_util.save_to_each_rpy(self.tl_name, self.tl_path, data)
        else:
            file_util.save_to_custom_rpy(self.tl_name, self.tl_path, file_name + '.rpy', data)
        self.pop_message_box("保存成功！", "information")

    def init_character_name_connection(self):
        """角色名称处理信号槽连接"""
        # 角色名称处理 读取角色名称 按钮绑定
        self.ui.read_character_name_btn.clicked.connect(self.read_character_name)
        self.init_character_name_view()
        # 角色名称处理 新增 按钮绑定
        self.ui.cname_add_btn.clicked.connect(self.cname_add)
        # 角色名称处理 验证新增
        # noinspection PyUnresolvedReferences
        self.character_model.itemChanged.connect(self.cname_check)
        # 角色名称处理 删除 按钮绑定
        self.ui.cname_delete_btn.clicked.connect(self.cname_delete)
        # 角色名称处理 读取翻译 按钮绑定
        self.ui.cname_query_btn.clicked.connect(self.query_character_name)
        # 角色名称处理 导出 按钮绑定
        self.ui.cname_export_btn.clicked.connect(self.export_character_name)
        # 角色名称处理 导入 按钮绑定
        self.ui.cname_import_btn.clicked.connect(self.import_character_name)
        # 角色名称处理 存入翻译 按钮绑定
        self.ui.cname_insert_btn.clicked.connect(self.insert_character_name)
        # 角色名称处理 全选 按钮绑定
        self.ui.cname_select_all_btn.clicked.connect(self.cname_select_all)
        # 角色名称处理 反选 按钮绑定
        self.ui.cname_select_reverse_btn.clicked.connect(self.cname_select_reverse)
        # 角色名称处理 保存 按钮绑定
        self.ui.cname_save_btn.clicked.connect(self.cname_save)

    def read_character_name(self):
        """读取角色名称"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        self.init_character_name_view()
        character_data = file_util.get_character_view_data(self.tl_path)
        with QSignalBlocker(self.character_model):
            for idx, (name, t_name, replace, comment) in enumerate(character_data):
                self.character_model.setItem(idx, 0, self._create_standard_item(None, check_able=True, checked=True))
                self.character_model.setItem(idx, 1, self._create_standard_item(name))
                self.character_model.setItem(idx, 2, self._create_standard_item(t_name, edit_able=True))
                self.character_model.setItem(idx, 3, self._create_standard_item(None, check_able=True, checked=replace))
                self.character_model.setItem(idx, 4, self._create_standard_item(comment, edit_able=True))
        # noinspection PyUnresolvedReferences
        self.character_model.layoutChanged.emit()
        self.ui.character_name_view.setModel(self.character_model)

    def cname_add(self):
        """手动添加角色名称翻译"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        self.character_model.appendRow([
            self._create_standard_item(None, check_able=True, checked=True),
            self._create_standard_item("", True),
            self._create_standard_item("", True),
            self._create_standard_item(None, check_able=True, checked=True),
            self._create_standard_item("# custom", edit_able=True)
        ])
        self.ui.character_name_view.scrollToBottom()

    def cname_check(self, item):
        """
        添加行的原文值发生更改时触发，检查是否存在同名
        :param item: 触发的item
        :return: None
        """
        if item.column() != 1:
            return
        cname_set = set()
        for row in range(self.character_model.rowCount()):
            if row != item.row():
                cname_set.add(self.character_model.item(row, 1).text())
        if item.text() in cname_set:
            self.pop_message_box("添加的角色名称重复！")
            item.setText(item.text() + "*")
        if not self.character_model.item(item.row(), 2).text():
            self.character_model.item(item.row(), 2).setText(item.text())

    def _get_cname_checked_rows(self) -> list[tuple[int, str, str, bool, str]]:
        """
        获取角色模型选中的数据
        :return: List[Tuple(row_idx, name, t_name, replace)]
        """
        checked_rows = []
        row_count = self.character_model.rowCount()
        for row_idx in range(row_count):
            if self.character_model.item(row_idx, 0).checkState() != Qt.CheckState.Checked:
                continue
            checked_rows.append((
                row_idx,
                self.character_model.item(row_idx, 1).text(),
                self.character_model.item(row_idx, 2).text(),
                self.character_model.item(row_idx, 3).checkState() == Qt.CheckState.Checked,
                self.character_model.item(row_idx, 4).text()
            ))
        return checked_rows

    def cname_delete(self):
        """删除选中的角色名称"""
        checked_rows = self._get_cname_checked_rows()
        if not checked_rows:
            self.pop_message_box("请选中需要删除的行！")
            return
        if not self.pop_message_box(f"确认要删除选中的{len(checked_rows)}行吗？", "question"):
            return
        for index in sorted([row[0] for row in checked_rows], reverse=True):
            self.character_model.removeRow(index)

    def query_character_name(self):
        """从JSON文件中查询角色名称对应翻译"""
        checked_rows = self._get_cname_checked_rows()
        term_path = Path("dataPreset/term.json")
        if not checked_rows:
            self.pop_message_box("请选择要读取的行！")
            return
        if not term_path.exists():
            self.pop_message_box("术语JSON文件不存在！")
            return
        json_data = json.loads(term_path.read_text(encoding='utf-8'))
        query_count = 0
        for row_idx, name, t_name, replace, comment in checked_rows:
            if name in json_data.keys():
                new = json_data[name]["new"]
                use_count = json_data[name]["use_count"]
                enable_replace = json_data[name]["enable_replace"]
                self.character_model.item(row_idx, 2).setText(new)
                if enable_replace:
                    self.character_model.item(row_idx, 3).setCheckState(Qt.CheckState.Checked)
                json_data[name]["use_count"] = use_count + 1
                query_count += 1
        term_path.write_text(json.dumps(json_data, ensure_ascii=False, indent=2), encoding='utf-8')
        self.pop_message_box(f"从JSON文件中读取到{query_count}项翻译", "information")

    def export_character_name(self):
        """导出未翻译的角色名称到粘贴板"""
        checked_rows = self._get_cname_checked_rows()
        if not checked_rows:
            self.pop_message_box("请选择需要导出的项！")
            return
        paste_text = (self.ui.export_cname_prefix_edit.text() or self.ui.export_cname_prefix_edit.placeholderText())
        name_dict = {}
        for row_idx, name, t_name, replace, comment in checked_rows:
            if name != t_name or (name.startswith("[") and name.endswith("]")):
                continue
            name_dict[name] = ""
        paste_text = f"{paste_text}\n{json.dumps(name_dict, ensure_ascii=False)}"
        QGuiApplication.clipboard().setText(paste_text)
        self.pop_message_box("内容已复制到粘贴板", "information")

    def import_character_name(self):
        """从JSON格式中导入翻译的角色名称"""
        paste_text = QGuiApplication.clipboard().text()
        if not paste_text or paste_text == "":
            self.pop_message_box("请确认已复制翻译后JSON！")
            return
        try:
            name_dict = json.loads(paste_text)
            for row in range(self.character_model.rowCount()):
                if self.character_model.item(row, 0).checkState() != Qt.CheckState.Checked:
                    continue
                cname = self.character_model.item(row, 1).text()
                if cname in name_dict and name_dict[cname] != "":
                    self.character_model.item(row, 2).setText(name_dict[cname])
            self.pop_message_box("内容已解析导入", "information")
        except json.JSONDecodeError as e:
            self.pop_message_box(f"JSON格式不符！\n{e}")

    def insert_character_name(self):
        """将角色翻译名称插入JSON文件"""
        checked_rows = self._get_cname_checked_rows()
        term_path = Path("dataPreset/term.json")
        if not checked_rows:
            self.pop_message_box("请选择要插入JSON文件的行！")
            return
        if not term_path.exists():
            self.pop_message_box("术语JSON文件不存在！")
            return
        json_data = json.loads(term_path.read_text(encoding='utf-8'))
        insert_count, update_count = 0, 0
        for row_idx, name, t_name, replace, comment in checked_rows:
            if '[' in name and ']' in name:
                continue
            if name in json_data.keys():
                new_in_file = json_data[name]["new"]
                new_in_model = self.character_model.item(row_idx, 2).text()
                replace_in_file = json_data[name]["enable_replace"]
                replace_in_model = self.character_model.item(row_idx, 3).checkState() == Qt.CheckState.Checked
                if new_in_file != new_in_model or replace_in_file != replace_in_model:
                    update_count += 1
                    json_data[name]["new"] = new_in_model
                    json_data[name]["enable_replace"] = replace_in_model
            else:
                insert_count += 1
                json_data[name] = {
                    "new": t_name,
                    "use_count": 0,
                    "enable_replace": replace
                }
        term_path.write_text(json.dumps(json_data, ensure_ascii=False, indent=2), encoding='utf-8')
        self.pop_message_box(f"插入{insert_count}条数据，更新{update_count}条数据", "information")

    def cname_select_all(self):
        """根据选中的列全选"""
        selected_columns = set()
        for index in self.ui.character_name_view.selectedIndexes():
            selected_columns.add(index.column())
        if not selected_columns:
            self.pop_message_box("请选择复选框列！")
            return
        for column in selected_columns:
            if column == 0 or column == 3:
                for row in range(self.character_model.rowCount()):
                    self.character_model.item(row, column).setCheckState(Qt.CheckState.Checked)

    def cname_select_reverse(self):
        """根据选中的列反选"""
        selected_columns = set()
        for index in self.ui.character_name_view.selectedIndexes():
            selected_columns.add(index.column())
        if not selected_columns:
            self.pop_message_box("请选择复选框列！")
            return
        for column in selected_columns:
            if column == 0 or column == 3:
                for row in range(self.character_model.rowCount()):
                    if self.character_model.item(row, column).checkState() == Qt.CheckState.Checked:
                        self.character_model.item(row, column).setCheckState(Qt.CheckState.Unchecked)
                    else:
                        self.character_model.item(row, column).setCheckState(Qt.CheckState.Checked)

    def cname_save(self):
        """根据选中的项进行保存"""
        checked_rows = self._get_cname_checked_rows()
        if not checked_rows:
            self.pop_message_box("请选择需要保存的项！")
            return
        file_util.generate_character_name_rpy(self.tl_name, self.tl_path, checked_rows)
        self.character_dict = file_util.read_character_name_rpy(self.tl_path)[0]
        self.pop_message_box("已生成CharacterName.rpy文件", "information")

    def init_general_file_connection(self):
        """通用文件处理 信号槽连接"""
        self.ui.general_comboBox.currentIndexChanged.connect(self.general_read_file)
        # 通用文件处理 读取文件 按钮绑定
        self.ui.general_read_file_btn.clicked.connect(self.general_read_file)
        self.init_general_file_view()
        # 通用文件处理 读取翻译 按钮绑定
        self.ui.general_query_btn.clicked.connect(self.general_query)
        # 通用文件处理 存入翻译 按钮绑定
        self.ui.general_insert_btn.clicked.connect(self.general_insert)
        # 通用文件处理 显示/隐藏已翻译 按钮绑定
        self.ui.general_change_btn.clicked.connect(self.general_change)
        # 通用文件处理 导出 按钮绑定
        self.ui.general_export_btn.clicked.connect(self.general_export)
        # 通用文件处理 导入 按钮绑定
        self.ui.general_import_btn.clicked.connect(self.general_import)
        # 通用文件处理 全选 按钮绑定
        self.ui.general_select_all_btn.clicked.connect(self.general_select_all)
        # 通用文件处理 反选 按钮绑定
        self.ui.general_select_reverse_btn.clicked.connect(self.general_select_reverse)
        # 通用文件处理 保存 按钮绑定
        self.ui.general_save_btn.clicked.connect(self.general_save)

    def _get_general_checked_rows(self):
        """
        获取通用文件模型选中的数据
        :return: List[Tuple(row_idx, original, translate)]
        """
        checked_rows = []
        row_count = self.general_model.rowCount()
        for row_idx in range(row_count):
            if self.general_model.item(row_idx, 0).checkState() != Qt.CheckState.Checked:
                continue
            checked_rows.append((
                row_idx,
                self.general_model.item(row_idx, 1).text(),
                self.general_model.item(row_idx, 2).text(),
            ))
        return checked_rows

    def general_read_file(self):
        """通用文件处理 读取文件"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        file_name = self.ui.general_comboBox.currentText()
        file_path = Path(self.tl_path).rglob(file_name)
        try:
            rpy_path = next(file_path)
        except StopIteration:
            self.pop_message_box(f"未找到{file_name}文件！")
            return
        trans_dict = file_util.read_general_rpy_file(str(rpy_path))
        self.init_general_file_view()
        for idx, key in enumerate(trans_dict.keys()):
            self.general_model.setItem(idx, 0, self._create_standard_item(None, check_able=True, checked=True))
            self.general_model.setItem(idx, 1, self._create_standard_item(key))
            self.general_model.setItem(idx, 2, self._create_standard_item(trans_dict.get(key), edit_able=True))
        self.general_file_view_status = True
        self.ui.general_change_btn.setText("隐藏已翻译")

    def general_query(self):
        """通用文件处理 从JSON文件中查询"""
        checked_rows = self._get_general_checked_rows()
        if not checked_rows:
            self.pop_message_box("请选择需要查询的行！")
            return
        file_path = (Path("dataPreset") / self.ui.general_comboBox.currentText()).with_suffix(".json")
        if not file_path.exists():
            self.pop_message_box(f"{file_path}文件不存在！")
            return
        json_data = json.loads(file_path.read_text(encoding='utf-8'))
        query_count = 0
        for row_idx, original, translate in checked_rows:
            if original in json_data.keys():
                query_count += 1
                self.general_model.item(row_idx, 2).setText(json_data[original]["new"])
                json_data[original]["use_count"] = json_data[original]["use_count"] + 1
        file_path.write_text(json.dumps(json_data, ensure_ascii=False, indent=2), encoding='utf-8')
        self.pop_message_box(f"从JSON文件中中读取到{query_count}条翻译", "information")

    def general_insert(self):
        """通用文件处理 插入JSON文件"""
        checked_rows = self._get_general_checked_rows()
        if not checked_rows:
            self.pop_message_box("请选择需要插入JSON文件的项！")
            return
        file_path = (Path("dataPreset") / self.ui.general_comboBox.currentText()).with_suffix(".json")
        if not file_path.exists():
            self.pop_message_box("术语JSON文件不存在！")
            return
        if not self.pop_message_box("确认存入JSON文件？", "question"):
            return
        json_data = json.loads(file_path.read_text(encoding='utf-8'))
        insert_count, update_count = 0, 0
        for row_idx, original, translate in checked_rows:
            if original in json_data.keys():
                new_in_file = json_data[original]["new"]
                new_in_model = self.general_model.item(row_idx, 2).text()
                if new_in_file != new_in_model:
                    update_count += 1
                    json_data[original]["new"] = new_in_model
            else:
                insert_count += 1
                json_data[original] = {
                    "new": self.general_model.item(row_idx, 2).text(),
                    "use_count": 0,
                }
        file_path.write_text(json.dumps(json_data, ensure_ascii=False, indent=2), encoding='utf-8')
        self.pop_message_box(f"插入{insert_count}条数据，更新{update_count}条数据", "information")

    def general_change(self):
        """通用文件处理 切换隐藏显示"""
        if self.general_model.rowCount() == 0:
            self.pop_message_box("通用文件模型数据为空！")
            return
        new_view_status = not self.general_file_view_status
        for row in range(self.general_model.rowCount()):
            if self.general_model.item(row, 1).text() != self.general_model.item(row, 2).text():
                if new_view_status:
                    self.ui.general_file_view.showRow(row)
                else:
                    self.ui.general_file_view.hideRow(row)
        self.general_file_view_status = new_view_status
        self.ui.general_change_btn.setText("隐藏已翻译" if new_view_status else "显示已翻译")

    def general_export(self):
        """通用文件处理 导出"""
        check_rows = self._get_general_checked_rows()
        check_rows = [
            (row_idx, original, translate)
            for row_idx, original, translate in check_rows
            if not self.ui.general_file_view.isRowHidden(row_idx)
        ]
        if not check_rows:
            self.pop_message_box("请选中需要导出的项！")
            return
        prompt_prefix = self.ui.export_ui_prefix_edit.text() or self.ui.export_ui_prefix_edit.placeholderText()
        result_parts = []
        max_items_per_group = self.ui.max_items_per_group_spinBox.value()
        for i in range(0, len(check_rows), max_items_per_group):
            group = check_rows[i: i + max_items_per_group]
            trans_dict = {row_idx: original for row_idx, original, _ in group}
            json_part = json.dumps(trans_dict, ensure_ascii=False)
            result_parts.append(f"{prompt_prefix}\n{json_part}")
        QGuiApplication.clipboard().setText("\n\n".join(result_parts))
        self.pop_message_box(f"已复制{len(check_rows)}项文本到剪贴板，分为{len(result_parts)}组", "information")

    def general_import(self):
        """通用文件处理 导入"""
        paste_text = QGuiApplication.clipboard().text()
        if not paste_text or paste_text == "":
            self.pop_message_box("请确认已复制翻译后JSON！")
            return
        try:
            general_dict = json.loads(paste_text)
            for row in general_dict.keys():
                self.general_model.item(int(row), 2).setText(general_dict.get(row))
            self.pop_message_box("内容已解析导入", "information")
        except json.JSONDecodeError as e:
            self.pop_message_box(f"JSON格式不符！\n{e}")

    def general_select_all(self):
        """通用文件处理 全选"""
        for row in range(self.general_model.rowCount()):
            self.general_model.item(row, 0).setCheckState(Qt.CheckState.Checked)

    def general_select_reverse(self):
        """通用文件处理 反选"""
        for row in range(self.general_model.rowCount()):
            item = self.general_model.item(row, 0)
            item.setCheckState(Qt.CheckState.Checked if item.checkState() == Qt.CheckState.Unchecked
                               else Qt.CheckState.Unchecked)

    def general_save(self):
        """通用文件处理 保存"""
        checked_rows = self._get_general_checked_rows()
        if not checked_rows:
            self.pop_message_box("请选择要保存的项！")
            return
        if not self.pop_message_box("确认保存？", "question"):
            return
        trans_dict = {}
        for row_idx, original, translate in checked_rows:
            trans_dict[original] = translate
        file_util.translate_rpy_file(next(Path(self.tl_path).rglob(self.ui.general_comboBox.currentText())), trans_dict)
        self.pop_message_box("保存成功！", "information")

    def init_file_tree_connection(self):
        """文件树 信号槽连接"""
        # 翻译 读取文件 按钮绑定
        self.ui.read_file_tree_btn.clicked.connect(self.read_file_tree)
        self.init_file_tree_view()
        self.ui.splitter.setSizes([300, 700])
        # 翻译 全选 按钮绑定
        self.ui.tr_select_all_btn.clicked.connect(self.tr_select_all)
        # 翻译 反选 按钮绑定
        self.ui.tr_select_reverse_btn.clicked.connect(self.tr_select_reverse)
        # 翻译 复选框 变化绑定
        # noinspection PyUnresolvedReferences
        self.file_tree_model.itemChanged.connect(self.file_tree_item_check_change)
        # 翻译 提取句子 按钮绑定
        self.ui.tr_extract_sentence_btn.clicked.connect(self.tr_extract_json)
        # 翻译 去除冲突项 按钮绑定
        self.ui.tr_remove_dup_btn.clicked.connect(self.tr_remove_dup)
        # 翻译 开始翻译 按钮绑定
        self.ui.tr_begin_btn.clicked.connect(self.tr_toggle_thread)
        # 翻译 开始API翻译 按钮绑定
        self.ui.tr_api_begin_btn.clicked.connect(self.tr_toggle_api_thread)
        # 翻译 补全翻译 按钮绑定
        self.ui.tr_fill_missing_btn.clicked.connect(self.tr_fill_missing)
        # 翻译 合并翻译 按钮绑定
        self.ui.tr_serialize_btn.clicked.connect(self.tr_serialize)
        # 翻译 文件树 双击绑定
        self.ui.file_tree_view.doubleClicked.connect(self.read_json_file)
        # 翻译 启用替换复选框变化绑定
        self.ui.tr_enable_replace_checkbox.clicked.connect(self.tr_update_enable_replace)

    def _get_tree_items(self, path: str) -> list[tuple[QStandardItem, QStandardItem, QStandardItem, QStandardItem]]:
        """
        通过递归 读取指定目录下的文件夹和文件 生成item列表
        :param path: 指定目录
        :return: 根据当前目录生成的文件树item列表
        """
        item_list = []
        current_path = Path(path)
        dir_list, file_list = file_util.get_file_and_dir_list(path)
        for each_dir in dir_list:
            dir_item = self._create_standard_item(each_dir, check_able=True, checked=True)
            for sub_item in self._get_tree_items(str(current_path / each_dir)):
                dir_item.appendRow(sub_item)
            if dir_item.rowCount() != 0:
                item_list.append((dir_item, None, None, None))
        for each_file in file_list:
            checked = each_file not in self.exclude_checked_list
            json_path = (current_path / each_file).with_suffix(".json")
            if json_path.exists():
                total, unique, translate, err_trans = file_util.get_json_stats(str(json_path))
                if total == 0:
                    log_print(f"内容为空！{str(json_path)}")
                    continue
                item_list.append((
                    self._create_standard_item(each_file, check_able=True, checked=checked),
                    self._create_standard_item("✔"),
                    self._create_standard_item(f"({100 * translate / total:.2f}%)"),
                    self._create_standard_item(f"({100 * err_trans / total:.2f}%) | {total}"
                                               if err_trans == 0
                                               else f"({100 * err_trans / total:.2f}%) | {err_trans}/{total}"),
                ))
            else:
                item_list.append((
                    self._create_standard_item(each_file, check_able=True, checked=checked),
                    None, None, None
                ))
        return item_list

    def read_file_tree(self):
        """翻译 读取文件树"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        self.init_file_tree_view()
        for item in self._get_tree_items(self.tl_path):
            if item[0].text() not in self.exclude_list:
                self.file_tree_model.appendRow(item)
        self.ui.file_tree_view.expandAll()
        if not self.tree_check_states:
            self._save_tree_check_states()

    def tr_select_all(self):
        """文件树 全选"""
        root = self.file_tree_model.invisibleRootItem()
        self._set_all_checked(root, Qt.CheckState.Checked)
        self._save_tree_check_states()

    def _set_all_checked(self, item: QStandardItem, state: Qt.CheckState):
        """递归设置节点状态"""
        if item.isCheckable():
            item.setCheckState(state)
        for row in range(item.rowCount()):
            self._set_all_checked(item.child(row), state)

    def tr_select_reverse(self):
        """文件树 反选"""
        with QSignalBlocker(self.file_tree_model):
            root = self.file_tree_model.invisibleRootItem()
            self._invert_node(root)
        # noinspection PyUnresolvedReferences
        self.file_tree_model.layoutChanged.emit()
        self._save_tree_check_states()

    def _invert_node(self, item: QStandardItem):
        """递归反选节点"""
        if item.isCheckable():
            current_state = item.checkState()
            new_state = Qt.CheckState.Unchecked if current_state == Qt.CheckState.Checked else Qt.CheckState.Checked
            item.setCheckState(new_state)
        for row in range(item.rowCount()):
            self._invert_node(item.child(row))

    def file_tree_item_check_change(self, item: QStandardItem):
        """文件树 选中状态变更"""
        with QSignalBlocker(self.file_tree_model):
            # 如果是父节点变化，更新所有子节点
            if item.hasChildren():
                self._update_children(item, item.checkState())
                self._update_parent_state(item)
            # 如果是子节点变化，更新父节点状态
            else:
                self._update_parent_state(item)
        # noinspection PyUnresolvedReferences
        self.file_tree_model.layoutChanged.emit()
        self._save_tree_check_states()

    def _update_children(self, parent: QStandardItem, state: Qt.CheckState):
        """递归更新所有子节点状态"""
        for row in range(parent.rowCount()):
            child = parent.child(row)
            child.setCheckState(state)
            if child.hasChildren():
                self._update_children(child, state)

    def _update_parent_state(self, child_item: QStandardItem):
        """向上更新父节点状态"""
        parent = child_item.parent()
        if not parent:
            return
        # 统计子节点选中状态
        checked_count = 0
        total_children = parent.rowCount()
        for row in range(total_children):
            item = parent.child(row)
            if item.checkState() == Qt.CheckState.Checked:
                checked_count += 1
        # 设置父节点状态
        if checked_count == 0:
            new_state = Qt.CheckState.Unchecked
        elif checked_count == total_children:
            new_state = Qt.CheckState.Checked
        else:
            new_state = Qt.CheckState.PartiallyChecked
        parent.setCheckState(new_state)
        # 继续向上更新
        self._update_parent_state(parent)

    def _get_tree_select_rpy_path(self, item: QStandardItem, node_name: str, rpy_list: list) -> None:
        """
        获取文件树模型选中项目路径列表
        :param item: 当前节点item
        :param node_name: 所有父节点拼接名
        :param rpy_list: 存储选中节点路径列表
        :return: None
        """
        for row in range(item.rowCount()):
            child_node_name = str(Path(node_name) / item.child(row).text())
            if item.child(row).hasChildren():
                self._get_tree_select_rpy_path(item.child(row), child_node_name, rpy_list)
            else:
                if item.child(row).checkState() == Qt.CheckState.Checked:
                    rpy_list.append(child_node_name)

    def _save_tree_check_states(self):
        """保存文件树选中状态"""
        self.tree_check_states = {}
        self._recursive_save_check_state(self.file_tree_model.invisibleRootItem(), "")
        # log_print(f"保存选中状态：{str(self.tree_check_states)}")

    def _recursive_save_check_state(self, item: QStandardItem, node_path: str):
        """递归保存选中状态"""
        current_path = str(Path(node_path) / item.text()) if node_path else item.text()
        if item.isCheckable():
            self.tree_check_states[current_path] = item.checkState()
        for row in range(item.rowCount()):
            self._recursive_save_check_state(item.child(row), current_path)

    def _restore_tree_check_states(self):
        """恢复文件树选中状态"""
        if not self.tree_check_states:
            return
        # log_print(f"恢复选中状态：{str(self.tree_check_states)}")
        with QSignalBlocker(self.file_tree_model):
            self._recursive_store_check_state(self.file_tree_model.invisibleRootItem(), "")
        # noinspection PyUnresolvedReferences
        self.file_tree_model.layoutChanged.emit()

    def _recursive_store_check_state(self, item: QStandardItem, node_path: str):
        """递归恢复选中状态"""
        current_path = str(Path(node_path) / item.text()) if node_path else item.text()
        if item.isCheckable():
            if current_path in self.tree_check_states:
                item.setCheckState(self.tree_check_states[current_path])
        for row in range(item.rowCount()):
            self._recursive_store_check_state(item.child(row), current_path)

    def tr_extract_json(self):
        rpy_list = []
        self._get_tree_select_rpy_path(self.file_tree_model.invisibleRootItem(), "", rpy_list)
        log_print(f'提取JSON文件选中的文件列表:{rpy_list}')
        if not rpy_list:
            self.pop_message_box("请选择需要提取JSON的文件！")
            return
        if not self.pop_message_box(f"已选中{len(rpy_list)}个文件，是否继续？", "question"):
            return
        file_util.extract_json_from_list(self.tl_path, rpy_list)
        self.ui.read_file_tree_btn.click()
        self._restore_tree_check_states()
        self.pop_message_box("提取JSON文件完成", "information")

    def tr_remove_dup(self):
        """文件树 去除冲突项"""
        file_count, total_count = file_util.remove_dup_item_in_rpy(self.tl_path)
        self.ui.read_file_tree_btn.click()
        self._restore_tree_check_states()
        self.pop_message_box(f"去除冲突完成！\n{file_count}个文件中{total_count}个冲突项", "information")

    def tr_toggle_thread(self):
        """翻译 切换翻译状态"""
        if self.translate_worker and self.translate_worker.status():
            self.tr_stop_thread()
            self.ui.tr_begin_btn.setText("翻译线程终止中...")
            self.ui.tr_begin_btn.setEnabled(False)
        else:
            rpy_list = []
            self._get_tree_select_rpy_path(self.file_tree_model.invisibleRootItem(), "", rpy_list)
            log_print(f'开始翻译选中的文件列表:{rpy_list}')
            if not rpy_list:
                self.pop_message_box("请选择需要翻译的文件！")
                return
            if not self.pop_message_box(f"已选中{len(rpy_list)}个文件，是否继续？", "question"):
                return
            enable_replace = self.ui.tr_enable_replace_checkbox.checkState() == Qt.CheckState.Checked
            enable_mark = self.ui.enable_mark_checkbox.checkState() == Qt.CheckState.Checked
            tr_model_name = self.ui.tr_model_comboBox.currentText()
            self._tr_start_thread(rpy_list, enable_replace, int(self.ui.tr_context_length_spinbox.text()),
                                  self.ui.prev_translate_path_edit.text(), enable_mark, tr_model_name)

    # noinspection PyUnresolvedReferences
    def _tr_start_thread(self, rpy_list: list[str], enable_replace: bool, context_length: int,
                         prev_path: str, enable_mark: bool, tr_model_name: str):
        """
        开始翻译线程
        :param rpy_list: 翻译文件列表
        :param enable_replace: 是否启用替换
        :param context_length: 提示词中上下文长度
        :param prev_path: 当前翻译游戏旧版本翻译目录路径
        :param enable_mark: 是否启用标记
        :param tr_model_name: 选择的模型名
        :return: None
        """
        self.translate_worker = TranslateWorker(self.tl_path, rpy_list, enable_replace, context_length,
                                                prev_path, enable_mark, tr_model_name)
        self.translate_thread = QThread()
        self.translate_worker.moveToThread(self.translate_thread)
        self.translate_thread.started.connect(self.translate_worker.translate_task)
        self.translate_worker.finished.connect(self.translate_thread.quit)
        self.translate_worker.finished.connect(self.on_tr_finish)
        self.translate_worker.finished.connect(self.translate_worker.deleteLater)
        self.translate_thread.finished.connect(self.translate_thread.deleteLater)
        self.translate_worker.error_signal.connect(self.on_tr_error)

        self.translate_thread.start()
        self.ui.tr_begin_btn.setText("停止翻译")

    def on_tr_error(self, exception):
        """翻译线程出现异常时调用"""
        pass

    def tr_stop_thread(self):
        """停止翻译线程"""
        if self.translate_worker:
            self.translate_worker.stop()
            self.ui.tr_begin_btn.setText("开始翻译")

    def on_tr_finish(self):
        """翻译结束时触发"""
        self.ui.read_file_tree_btn.click()
        self._restore_tree_check_states()
        self.pop_message_box("翻译线程已终止", "information")
        self.ui.tr_begin_btn.setText("开始翻译")
        self.ui.tr_begin_btn.setEnabled(True)

    def tr_toggle_api_thread(self):
        """切换API翻译状态"""
        if self.api_translate_thread is None or not self.api_translate_thread.isRunning():
            self._tr_start_api_thread()
        else:
            self._tr_stop_api_thread()

    def _tr_start_api_thread(self):
        """开始API线程"""
        api_url = self.ui.api_url_edit.text()
        api_key_ = self.ui.api_key_edit.text()
        model_name = self.ui.api_model_edit.text()
        if not all([api_url, api_key_, model_name]):
            self.pop_message_box("请确认API翻译的参数全部填写！")
            return
        rpy_list = []
        self._get_tree_select_rpy_path(self.file_tree_model.invisibleRootItem(), "", rpy_list)
        if not rpy_list:
            self.pop_message_box("请选择需要翻译的文件！")
            return
        if not self.pop_message_box(f"已选中{len(rpy_list)}个文件，是否继续？", "question"):
            return
        system_prompt = self.ui.api_system_prompt_edit.toPlainText() or self.ui.api_system_prompt_edit.placeholderText()

        log_print(f'开始翻译选中的文件列表:{rpy_list}')
        thread_params = {
            "api_url": api_url,
            "api_key": api_key_,
            "model_name": model_name,
            "system_prompt": system_prompt,
            "max_workers": self.ui.api_max_worker_spinBox.value(),
            "batch_size": self.ui.max_items_per_group_spinBox.value(),
            "rpy_list": rpy_list,
            "tl_path": self.tl_path,
            "prev_path": self.ui.prev_translate_path_edit.text(),
            "enable_mark": self.ui.enable_mark_checkbox.isChecked()
        }
        # 创建并启动线程
        self.api_translate_thread = APITranslationThread(**thread_params)

        # 连接线程信号
        self.api_translate_thread.finished.connect(self._on_api_thread_finished)
        self.api_translate_thread.error_signal.connect(self._on_api_thread_error)
        self.api_translate_thread.confirmation_signal.connect(self._on_confirmation_request)
        # 启动线程
        self.api_translate_thread.start()
        # 更新UI状态
        self.ui.tr_api_begin_btn.setText("停止API翻译")
        self.ui.tr_api_begin_btn.setEnabled(True)

    def _on_api_thread_finished(self, statistics):
        """线程结束时的处理"""
        self.ui.tr_api_begin_btn.setText("开始API翻译")
        self.ui.tr_api_begin_btn.setEnabled(True)
        self.api_translate_thread = None
        self.ui.read_file_tree_btn.click()
        self._restore_tree_check_states()
        if statistics:
            self.pop_message_box(
                f"API翻译已完成\n\n"
                f"实际消耗Token: {statistics.get('actual_tokens', 0):,}\n"
                f"实际输入Token: {statistics.get('actual_input_tokens', 0):,}\n"
                f"实际输出Token: {statistics.get('actual_output_tokens', 0):,}\n"
                f"实际费用: ￥{statistics.get('actual_cost', 0):.4f} 元\n"
                f"成功项数: {statistics.get('successful_items', 0)}\n"
                f"失败项数: {statistics.get('failed_items', 0)}\n"
                f"总计项数: {statistics.get('total_items', 0)}",
                "information"
            )
        else:
            self.pop_message_box("API翻译线程已终止", "information")

    def _on_api_thread_error(self, exception):
        """处理线程错误"""
        self.pop_message_box(f"API线程发生错误: {str(exception)}")

    def _tr_stop_api_thread(self):
        """停止翻译线程"""
        if self.api_translate_thread and self.api_translate_thread.isRunning():
            # 设置线程停止标志
            self.api_translate_thread._is_running = False
            # 显示提示
            self.pop_message_box("正在停止API线程...", "information")
            self.ui.tr_api_begin_btn.setEnabled(False)
            # 等待线程结束（超时设置为30秒）
            if not self.api_translate_thread.wait(30000):
                self.pop_message_box(f"API线程超时未能停止，进行强制终止")
                self.api_translate_thread.terminate()  # 强制终止（尽量避免使用）

    def _on_confirmation_request(self, total_tokens: int, estimated_cost: float):
        """处理确认请求"""
        if not self.pop_message_box(
                f"翻译任务估算信息：\n\n"
                f"预计消耗Token数量: {total_tokens:,}\n"
                f"预估费用: ￥{estimated_cost:.4f} 元\n\n"
                f"是否继续执行翻译？",
                "question"
        ):
            self.api_translate_thread.user_cancel()
            return
        self.api_translate_thread.user_confirm()

    def tr_fill_missing(self):
        """补全选中的json文件中未缺少翻译的部分"""
        rpy_list = []
        self._get_tree_select_rpy_path(self.file_tree_model.invisibleRootItem(), "", rpy_list)
        log_print(f'开始补全选中的文件列表:{rpy_list}')
        if not rpy_list:
            self.pop_message_box("请选择需要补全翻译的文件！")
            return
        if not self.pop_message_box(f"已选中{len(rpy_list)}个文件，是否继续？", "question"):
            return
        file_util.fill_missing_trans(self.tl_path, rpy_list)
        self.ui.read_file_tree_btn.click()
        self._restore_tree_check_states()
        self.pop_message_box("补全完毕", "information")

    def tr_serialize(self):
        """翻译 序列化生成rpy文件"""
        rpy_list = []
        self._get_tree_select_rpy_path(self.file_tree_model.invisibleRootItem(), "", rpy_list)
        log_print(f'合并翻译选中的文件列表:{rpy_list}')
        if not rpy_list:
            self.pop_message_box("请选择需要序列化的JSON文件！")
            return
        if not self.pop_message_box(f"已选择{len(rpy_list)}个文件，是否继续？", "question"):
            return
        json_list = [(Path(self.tl_path) / rpy_path).with_suffix('.json') for rpy_path in rpy_list]
        file_util.json_file_to_rpy(json_list)
        self.ui.read_file_tree_btn.click()
        self._restore_tree_check_states()
        self.pop_message_box("序列化完成", "information")

    def get_parent_chain(self, index: QModelIndex) -> list[str]:
        """获取所有父节点链"""
        chain = []
        # 向上遍历父节点
        while index.isValid():
            # 获取第一列数据
            item = self.file_tree_model.itemFromIndex(index.siblingAtColumn(0))
            if item:
                chain.append(item.text())
            index = index.parent()
        # 反转顺序得到从根到当前节点的路径
        return chain[::-1]

    def read_json_file(self, index: QModelIndex):
        """根据双击选中的项读取JSON文件"""
        if not index.isValid():
            return
        # 获取完整路径链（包含自身）
        path_chain = self.get_parent_chain(index.parent())  # 获取父节点链
        current_item = self.file_tree_model.itemFromIndex(index.siblingAtColumn(0))
        current_node = current_item.text()
        if not current_node.endswith('.rpy'):
            self.pop_message_box("请双击文件行！")
            return
        full_path_parts = path_chain + [current_node]
        tl_path_obj = Path(self.tl_path)
        rpy_path_obj = tl_path_obj.joinpath(*full_path_parts)
        json_path_obj = rpy_path_obj.with_suffix('.json')
        log_print(f"双击获取文件路径：{str(rpy_path_obj)}")
        if not json_path_obj.exists():
            self.pop_message_box(f"不存在JSON文件：{str(json_path_obj)}！")
            return
        self.ui.json_label.setText(str(json_path_obj.relative_to(tl_path_obj)))
        self._prepare_json_model(str(json_path_obj))
        self.changed_items.clear()
        self.item_changed = False
        self.ui.json_view.horizontalHeader().setSectionHidden(4, True)
        # 查找相关变量重置
        self.json_match_indices = []
        self.json_current_match = -1
        self.ui.json_matched_label.setText("匹配项")
        # 切换隐藏参数重置
        self.json_view_status = True
        self.ui.json_toggle_btn.setText("隐藏已匹配")
        # 暂存原始翻译变量
        self.on_mirror_trans_mode = False
        self._update_temp_original_trans()

    def _prepare_json_model(self, path: str):
        """通过json路径读取文件内容，准备模型数据"""
        self.init_json_view()
        json_data = file_util.get_json_model_data(path)
        self._insert_json_model_data(json_data)

    def _insert_json_model_data(self, json_data: list[tuple[str, str, str, str, bool, bool]]):
        """
        向模型中插入数据
        :param json_data: 元组列表，原文，译文，块类型，来源，是否错误翻译，是否翻译
        :return: None
        """
        with QSignalBlocker(self.json_model):
            for idx, (original, trans, block_type, source, is_err, is_trans) in enumerate(json_data):
                self.json_model.setItem(2 * idx, 0, self._create_standard_item(None, check_able=True, checked=True))
                self.json_model.setItem(2 * idx, 1, self._create_standard_item("✔" if is_trans and not is_err else ""))
                self.json_model.setItem(2 * idx, 2, self._create_standard_item(original))
                self.json_model.setItem(2 * idx, 3, self._create_standard_item(block_type))
                self.json_model.setItem(2 * idx, 4, self._create_standard_item(source))
                self.json_model.setItem(2 * idx + 1, 0, self._create_standard_item(None))
                self.json_model.setItem(2 * idx + 1, 1, self._create_standard_item(None))
                self.json_model.setItem(2 * idx + 1, 2, self._create_standard_item(trans, edit_able=True))
                self.json_model.setItem(2 * idx + 1, 3, self._create_standard_item(None))
                self.json_model.setItem(2 * idx + 1, 4, self._create_standard_item(None))
        # noinspection PyUnresolvedReferences
        self.json_model.layoutChanged.emit()

    def tr_update_enable_replace(self):
        """启用替换复选框 变化"""
        self.enable_replace = self.ui.tr_enable_replace_checkbox.checkState() == Qt.CheckState.Checked
        log_print("已启用替换" if self.enable_replace else "已禁用替换")

    def init_json_up_connection(self):
        """JSON文件处理上面部分信号槽连接"""
        # 翻译 JSON文件 读取选中JSON 按钮绑定
        self.ui.json_read_selected_btn.clicked.connect(self.json_read_selected)
        # noinspection PyUnresolvedReferences
        self.json_model.itemChanged.connect(self.json_check)
        self.init_json_view()
        # 翻译 JSON文件 全选 按钮绑定
        self.ui.json_select_all_btn.clicked.connect(self.json_select_all)
        # 翻译 JSON文件 反选 按钮绑定
        self.ui.json_select_reverse_btn.clicked.connect(self.json_select_reverse)
        # 翻译 JSON文件 隐藏已匹配 按钮绑定
        self.ui.json_toggle_btn.clicked.connect(self.json_toggle)
        # 翻译 JSON文件 替换 按钮绑定
        self.ui.json_replace_btn.clicked.connect(self.json_replace)
        # 翻译 JSON文件 导出 按钮绑定
        self.ui.json_export_btn.clicked.connect(self.json_export)
        # 翻译 JSON文件 导入 按钮绑定
        self.ui.json_import_btn.clicked.connect(self.json_import)
        # 翻译 JSON文件 保存 按钮绑定
        self.ui.json_save_btn.clicked.connect(self.json_save)

    def json_read_selected(self):
        """读取选中JSON数据"""
        # 清空变更翻译项字典
        self.changed_items.clear()
        self.item_changed = False
        self.init_json_view()
        # 查找相关变量重置
        self.json_match_indices = []
        self.json_current_match = -1
        self.ui.json_matched_label.setText("匹配项")
        self.ui.json_toggle_btn.setText("隐藏已匹配")
        self.json_view_status = True
        rpy_list = []
        self._get_tree_select_rpy_path(self.file_tree_model.invisibleRootItem(), "", rpy_list)
        if not rpy_list:
            self.pop_message_box("请选择要读取的文件！")
            return
        if len(rpy_list) > 1:
            self.ui.json_label.setText("多个文件")
            self.ui.json_view.horizontalHeader().setSectionHidden(4, False)
        else:
            self.ui.json_label.setText(rpy_list[0])
            self.ui.json_view.horizontalHeader().setSectionHidden(4, True)
        json_data = file_util.get_multi_json_model_data(self.tl_path, rpy_list)
        self._insert_json_model_data(json_data)
        # 暂存原始翻译变量
        self.on_mirror_trans_mode = False
        self._update_temp_original_trans()

    def json_check(self, item: QStandardItem):
        """
        只处理奇数行（翻译行），第3列的itemChanged事件
        如果启用了替换，需要比对原文和译文中是否正常替换翻译
        原文和译文中的术语需要保持一致，[]和{}对的数量内容保持一致
        译文中不包括一些非法字符（换行符，表情字符等），除非该非法字符同样存在于原文
        :param item: 发生变化的QStandardItem
        :return: None
        """
        row = item.row()
        original_row = row - 1
        if row % 2 != 1 or item.column() != 2:
            return
        old_text = self.json_model.item(original_row, 2).text() if not self.on_mirror_trans_mode \
            else self.temp_original_trans[original_row]
        if self.enable_replace and not self.character_dict:
            self.character_dict = file_util.read_character_name_rpy(self.tl_path)[0]
            sorted_keys = sorted(self.character_dict.keys(), key=lambda x: len(x), reverse=True)
            self.COMBINED_TERM_PATTERN = re.compile(r'\b(' + '|'.join(map(re.escape, sorted_keys)) + r')\b')
        flag, message = str_util.eval_web_translation(old_text, item.text(),
                                                      self.character_dict if self.enable_replace else {},
                                                      self.COMBINED_TERM_PATTERN if self.enable_replace else None)
        self.json_model.item(original_row, 1).setText("✔" if flag else "")
        self.json_model.setItem(row, 3, None if flag else QStandardItem(message))
        # 将修改的值保存进字典，保存文件时要用
        self.changed_items = str_util.update_translation_dict(
            original_dict=self.changed_items,
            source_file=self.json_model.item(original_row, 4).text(),
            block_type=self.json_model.item(original_row, 3).text(),
            old_text=old_text,
            new_text=item.text(),
            is_err_translate=not flag
        )
        if not self.item_changed:
            self.ui.json_label.setText(self.ui.json_label.text() + '*')
            self.item_changed = True

    def json_select_all(self):
        """JSON 全选"""
        group_count = self.json_model.rowCount() // 2
        for row in range(group_count):
            original_row = 2 * row
            if not self.ui.json_view.isRowHidden(original_row):
                self.json_model.item(original_row, 0).setCheckState(Qt.CheckState.Checked)

    def json_select_reverse(self):
        """JSON 反选"""
        group_count = self.json_model.rowCount() // 2
        for row in range(group_count):
            original_row = 2 * row
            if not self.ui.json_view.isRowHidden(original_row):
                check_item = self.json_model.item(original_row, 0)
                status = check_item.checkState() == Qt.CheckState.Checked
                check_item.setCheckState(Qt.CheckState.Unchecked if status else Qt.CheckState.Checked)

    def json_toggle(self):
        """JSON 切换隐藏状态"""
        hide = False
        group_count = self.json_model.rowCount() // 2
        for row in range(group_count):
            original_row, trans_row = 2 * row, 2 * row + 1
            if self.json_model.item(original_row, 1).text() == "✔":
                if self.json_view_status:
                    self.ui.json_view.hideRow(original_row)
                    self.ui.json_view.hideRow(trans_row)
                    hide = True
                else:
                    self.ui.json_view.showRow(original_row)
                    self.ui.json_view.showRow(trans_row)
                    hide = False
        self.ui.json_toggle_btn.setText("隐藏已匹配" if not hide else "显示已匹配")
        self.json_view_status = not hide

    def json_replace(self):
        """JSON 错误术语替换"""
        ori_term, tran_term = set(), set()
        group_count = self.json_model.rowCount() // 2
        pattern = re.compile(r'\[.*?]|\{.*?}', re.UNICODE)
        for row in range(group_count):
            original_row, trans_row = 2 * row, 2 * row + 1
            if self.ui.json_view.isRowHidden(original_row):
                continue
            check_item = self.json_model.item(original_row, 0)
            if check_item.checkState() != Qt.CheckState.Checked:
                continue
            ori_item, tran_item = self.json_model.item(original_row, 2), self.json_model.item(trans_row, 2)
            ori_text = ori_item.text() if ori_item else ""
            tran_text = tran_item.text() if tran_item else ""
            ori_term.update(pattern.findall(ori_text))
            tran_term.update(pattern.findall(tran_text))
        dialog = ReplaceWindow(ori_term, tran_term - ori_term, self)
        dialog.show()
        dialog.submitted.connect(self._handle_replace_window_submission)

    def _handle_replace_window_submission(self, data: dict[str, str]):
        """处理提交的数据"""
        group_count = self.json_model.rowCount() // 2
        for row in range(group_count):
            original_row, trans_row = 2 * row, 2 * row + 1
            if self.ui.json_view.isRowHidden(original_row):
                continue
            check_item = self.json_model.item(original_row, 0)
            if check_item.checkState() != Qt.CheckState.Checked:
                continue
            trans_item = self.json_model.item(trans_row, 2)
            if trans_item:
                text = trans_item.text()
                for old_term, new_term in data.items():
                    text = text.replace(old_term, new_term)
                trans_item.setText(text)

    def json_export(self):
        """按照分组数量导出提示词+内容到粘贴板"""
        export_data = {}
        group_count = self.json_model.rowCount() // 2
        for row in range(group_count):
            original_row = 2 * row
            if self.ui.json_view.isRowHidden(original_row):
                continue
            if self.json_model.item(original_row, 0).checkState() != Qt.CheckState.Checked:
                continue
            export_data[str(row)] = self.json_model.item(original_row, 2).text()
        base_prompt = self.ui.export_json_prefix_edit.toPlainText() or self.ui.export_json_prefix_edit.placeholderText()
        name_dict = file_util.read_character_name_rpy(self.tl_path)[0]
        result_parts = []
        current_group, current_name_dict = {}, {}
        item_count = 0
        max_items_per_group = self.ui.max_items_per_group_spinBox.value()
        for key, text in export_data.items():
            if item_count >= max_items_per_group:
                result_parts.append(
                    f"{base_prompt}{json.dumps(current_group, ensure_ascii=False)}\n"
                    f"术语字典：\n{json.dumps(current_name_dict, ensure_ascii=False)}\n\n"
                )
                current_group, current_name_dict = {}, {}
                item_count = 0
            current_group[key] = text
            item_count += 1
            for name_key, name_val in name_dict.items():
                if name_key in text and name_key not in current_name_dict:
                    current_name_dict[name_key] = name_val
        if current_group:
            result_parts.append(
                f"{base_prompt}{json.dumps(current_group, ensure_ascii=False)}\n"
                f"术语字典：\n{json.dumps(current_name_dict, ensure_ascii=False)}\n\n"
            )
        final_result = '\n\n\n'.join(result_parts)
        QGuiApplication.clipboard().setText(final_result)
        self.pop_message_box(f"{len(export_data.keys())}项数据分成{len(result_parts)}组已复制到粘贴板中", "information")

    def _json_menu_export_selected(self):
        export_data = {}
        selected_indexes = self.ui.json_view.selectedIndexes()
        selected_rows = set()
        for index in selected_indexes:
            if index.row() % 2 == 1:
                selected_rows.add(index.row() - 1)
            else:
                selected_rows.add(index.row())
        base_prompt = self.ui.export_json_prefix_edit.toPlainText() or self.ui.export_json_prefix_edit.placeholderText()
        if self.enable_replace and not self.character_dict:
            self.character_dict = file_util.read_character_name_rpy(self.tl_path)[0]
        current_name_dict = {}
        for row in selected_rows:
            text = self.json_model.item(row, 2).text()
            export_data[str(int(row / 2))] = text
            for name_key, name_val in self.character_dict.items():
                if name_key in text and name_key not in current_name_dict:
                    current_name_dict[name_key] = name_val
        QGuiApplication.clipboard().setText(f"{base_prompt}{json.dumps(export_data, ensure_ascii=False)}\n"
                                            f"术语字典：\n{json.dumps(current_name_dict, ensure_ascii=False)}")
        self.pop_message_box(f"{len(export_data.keys())}项数据已复制到粘贴板中", "information")

    def json_import(self):
        """将粘贴板的JSON内容进行导入"""
        paste_text = QGuiApplication.clipboard().text()
        if not paste_text or paste_text == "":
            self.pop_message_box("请确认已复制翻译后JSON！")
            return
        try:
            trans_data = json.loads(paste_text)
            for key, value in trans_data.items():
                row = 2 * int(key) + 1
                self.json_model.item(row, 2).setText(value)
            self.pop_message_box("内容已解析", "information")
        except json.JSONDecodeError as e:
            self.pop_message_box(f"JSON格式不符！\n{e}")

    def json_save(self):
        """JSON 将记录的修改内容保存到JSON文件中"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        if not self.changed_items:
            self.pop_message_box("未读取到发生修改的项！")
            return
        if not self.pop_message_box("确认保存吗？", "question"):
            return
        file_util.save_to_json_file(self.tl_path, self.changed_items)
        changed_file_count = len(self.changed_items.keys())
        if self.ui.json_label.text().endswith('*'):
            self.ui.json_label.setText(self.ui.json_label.text()[:-1])
        self.ui.read_file_tree_btn.click()
        self._restore_tree_check_states()
        self.changed_items.clear()
        self.item_changed = False
        self.pop_message_box(f"保存{changed_file_count}个文件成功", "information")

    def init_json_search_connection(self):
        """JSON 查找信号槽连接"""
        # 翻译 JSON 查找 按钮绑定
        self.ui.json_search_btn.clicked.connect(self.json_search)
        self.ui.json_search_original_edit.returnPressed.connect(self.json_search)
        self.ui.json_search_trans_edit.returnPressed.connect(self.json_search)
        # 翻译 JSON 替换 按钮绑定
        self.ui.json_search_replace_btn.clicked.connect(self.json_search_replace)
        # 翻译 JSON 替换全部 按钮绑定
        self.ui.json_search_replace_all_btn.clicked.connect(self.json_search_replace_all)
        # 翻译 JSON 上一个 按钮绑定
        self.ui.json_prev_btn.clicked.connect(self.json_prev_match)
        # 翻译 JSON 下一个按钮绑定
        self.ui.json_next_btn.clicked.connect(self.json_next_match)

    def open_mirror_trans(self):
        """进行对照翻译替换"""
        prev_trans_path = self.ui.prev_translate_path_edit.text()
        if not prev_trans_path:
            self.pop_message_box("请在已翻译路径下输入需要对照翻译的路径")
        identifier_dict, trans_dict = file_util.get_trans_dict_from_path(prev_trans_path)
        with QSignalBlocker(self.json_model):
            group_count = self.json_model.rowCount() // 2
            for i in range(group_count):
                actual_idx = 2 * i
                identifier_item = self.json_model.item(actual_idx, 3)
                original_item = self.json_model.item(actual_idx, 2)
                # self.temp_original_trans[actual_idx] = original_item.text()
                identifier_text = identifier_item.text()
                if identifier_text in identifier_dict:
                    original_item.setText(identifier_dict[identifier_text])
                elif original_item.text() in trans_dict:
                    original_item.setText(trans_dict[original_item.text()])
        # noinspection PyUnresolvedReferences
        self.json_model.layoutChanged.emit()
        self.on_mirror_trans_mode = True

    def restore_original_trans(self):
        """恢复原始翻译"""
        with QSignalBlocker(self.json_model):
            group_count = self.json_model.rowCount() // 2
            for i in range(group_count):
                actual_idx = 2 * i
                if actual_idx in self.temp_original_trans:
                    self.json_model.item(actual_idx, 2).setText(self.temp_original_trans[actual_idx])
        # noinspection PyUnresolvedReferences
        self.json_model.layoutChanged.emit()
        self.on_mirror_trans_mode = False

    def _update_temp_original_trans(self):
        """更新暂存原始翻译"""
        group_count = self.json_model.rowCount() // 2
        for i in range(group_count):
            actual_idx = 2 * i
            self.temp_original_trans[actual_idx] = self.json_model.item(actual_idx, 2).text()

    def json_search(self):
        """JSON 查找 根据原文 译文的输入状态进行查找"""
        self.json_match_indices = []
        self.json_current_match = -1
        # 输入项
        original_keyword = self.ui.json_search_original_edit.text()
        trans_keyword = self.ui.json_search_trans_edit.text()
        use_regex = self.ui.json_search_regex_checkbox.isChecked()
        case_sensitive = self.ui.json_case_sensitive_checkbox.isChecked()
        search_col = 2 if self.ui.json_search_combo.currentText() == '内容' else 3
        show_only_matched = self.ui.json_show_only_matched_checkbox.isChecked()
        # 模型参数
        total_row_count = self.json_model.rowCount()
        group_count = total_row_count // 2
        if not original_keyword and not trans_keyword:
            self.ui.json_matched_label.setText(f"匹配项")
            for row in range(total_row_count):
                self.ui.json_view.showRow(row)
            return
        # 正则相关
        original_regex = trans_regex = None
        if use_regex:
            try:
                flags = 0 if case_sensitive else re.IGNORECASE
                if original_keyword:
                    original_regex = re.compile(original_keyword, flags=flags)
                if trans_keyword:
                    trans_regex = re.compile(trans_keyword, flags=flags)
            except re.error as e:
                self.pop_message_box(f"正则表达式错误：{str(e)}")
                return
        # 根据勾选状态
        for row in range(total_row_count):
            if show_only_matched:
                self.ui.json_view.hideRow(row)
            else:
                self.ui.json_view.showRow(row)
        # 开始遍历
        for row in range(group_count):
            original_idx, trans_idx = 2 * row, 2 * row + 1
            original_item = self.json_model.item(original_idx, search_col)
            trans_item = self.json_model.item(trans_idx, search_col)
            original_text = original_item.text()
            trans_text = trans_item.text() if trans_item else original_text

            original_match = str_util.json_text_match(original_text, original_keyword, use_regex, case_sensitive,
                                                      original_regex)
            trans_match = str_util.json_text_match(trans_text, trans_keyword, use_regex, case_sensitive, trans_regex)
            original_match = original_match if self.ui.json_search_original_positive_checkbox.isChecked() \
                else not original_match
            trans_match = trans_match if self.ui.json_search_trans_positive_checkbox.isChecked() else not trans_match
            if original_match and trans_match:
                self.json_match_indices.append((trans_idx, search_col))
                if show_only_matched:
                    self.ui.json_view.showRow(original_idx)
                    self.ui.json_view.showRow(trans_idx)
        if self.json_match_indices:
            self.json_current_match = 0
            self.highlight_current()
        else:
            self.ui.json_matched_label.setText(f"未找到匹配项")

    def highlight_current(self):
        """高亮当前匹配项"""
        if self.json_current_match < 0 or self.json_current_match > len(self.json_match_indices):
            return
        row, col = self.json_match_indices[self.json_current_match]
        index = self.json_model.index(row, col)
        self.ui.json_view.scrollTo(index)
        self.ui.json_view.setCurrentIndex(index)
        self.ui.json_view.edit(index)
        self.ui.json_matched_label.setText(f"匹配项 {self.json_current_match + 1}/{len(self.json_match_indices)}")

    def json_prev_match(self):
        """切换到前一个匹配项"""
        if not self.json_match_indices:
            return
        self.json_current_match = (self.json_current_match - 1) % len(self.json_match_indices)
        self.highlight_current()

    def json_next_match(self):
        """切换到下一个匹配项"""
        if not self.json_match_indices:
            return
        self.json_current_match = (self.json_current_match + 1) % len(self.json_match_indices)
        self.highlight_current()

    def json_search_replace(self):
        """JSON 替换"""
        keyword = self.ui.json_search_trans_edit.text()
        replace = self.ui.json_replace_edit.text()
        if not keyword:
            self.pop_message_box("译文查找词为空！")
            return
        if not self.json_match_indices or self.json_current_match < 0:
            self.pop_message_box("没有可替换项！")
            return
        row, col = self.json_match_indices[self.json_current_match]
        if col != 2:
            return
        item = self.json_model.item(row, col)
        item.setText(str_util.json_replace_text(keyword, replace, item.text(),
                                                self.ui.json_search_regex_checkbox.isChecked(),
                                                self.ui.json_case_sensitive_checkbox.isChecked()))
        self.ui.json_view.clearSelection()
        self.json_next_match()

    def json_search_replace_all(self):
        """JSON 全部替换"""
        keyword = self.ui.json_search_trans_edit.text()
        replace = self.ui.json_replace_edit.text()
        if not keyword:
            self.pop_message_box("译文查找词为空！")
            return
        if not self.json_match_indices or self.json_current_match < 0:
            self.pop_message_box("没有可替换项！")
            return
        if not self.pop_message_box("确认全部替换吗？", "question"):
            return
        for row, col in self.json_match_indices:
            if col != 2:
                continue
            item = self.json_model.item(row, col)
            item.setText(str_util.json_replace_text(keyword, replace, item.text(),
                                                    self.ui.json_search_regex_checkbox.isChecked(),
                                                    self.ui.json_case_sensitive_checkbox.isChecked()))

    def json_save_style_settings(self):
        """保存样式设置"""
        self.json_save_style("odd", self.odd_style)
        self.json_save_style("even", self.even_style)

    def json_save_style(self, prefix, style):
        """保存单个样式"""
        self.settings.setValue(f"{prefix}/font_family", style["font"].family())
        self.settings.setValue(f"{prefix}/font_size", style["font"].pointSize())
        self.settings.setValue(f"{prefix}/text_color", style["text_color"].name())
        self.settings.setValue(f"{prefix}/bg_color", style["bg_color"].name())

    def json_load_style(self, prefix) -> dict | None:
        """加载样式"""
        style = {}
        font_family = self.settings.value(f"{prefix}/font_family")
        font_size = self.settings.value(f"{prefix}/font_size", type=int)
        if font_family and font_size:
            style["font"] = QFont(font_family, font_size)
        else:
            return None
        style["text_color"] = QColor(self.settings.value(f"{prefix}/text_color"))
        style["bg_color"] = QColor(self.settings.value(f"{prefix}/bg_color"))

        return style

    def json_update_table_style(self, odd_style, even_style):
        """更新表格样式"""
        self.odd_style = odd_style
        self.even_style = even_style

        self.delegate.odd_style = odd_style
        self.delegate.even_style = even_style
        self.ui.json_view.viewport().update()

    def init_font_connection(self):
        """其他 信号槽连接"""
        # 其他 加载选中预设
        self.ui.comboBox_font_preset.currentIndexChanged.connect(self.font_load_selected_preset)
        # 其他 保存为预设 按钮绑定
        self.ui.btn_font_save_preset.clicked.connect(self.font_save_current_as_preset)
        # 其他 删除预设 按钮绑定
        self.ui.btn_font_delete_preset.clicked.connect(self.font_delete_selected_preset)
        # 其他 清理目录 按钮绑定
        self.ui.btn_font_clean_tl_path.clicked.connect(self.font_clean)
        # 其他 设置字体 按钮绑定
        self.ui.btn_font_set.clicked.connect(self.font_set)
        # 其他 设置默认语言 按钮绑定
        self.ui.btn_font_replace_source.clicked.connect(self.font_replace_source)

    def init_font_component(self):
        """初始化其他页的组件，添加6个QGroupBox"""
        for i in range(6):
            group = self._font_create_group(i + 1)
            self.font_groups.append(group)
            self.ui.tab_font.layout().addWidget(group)

    def _font_create_group(self, index: int) -> QGroupBox:
        """布局中添加组件"""
        # 获取该组对应的配置项信息
        config_name, config_desc = self.font_group_config_mapping[index]
        group = QGroupBox(f"字体选择 {index} - {config_desc}")
        # 字体下拉框
        font_combo = QComboBox()
        # noinspection PyUnresolvedReferences
        font_combo.currentIndexChanged.connect(lambda idx, g=group: self.font_update_preview(g, idx))
        # 预览标签
        preview_label = QLabel("请先选择字体目录")
        preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview_label.setStyleSheet("padding: 10px; border: 1px solid #ccc; background-color: #f5f5f5;")
        preview_label.setMinimumHeight(60)

        # 存储控件引用和配置信息
        group.font_combo = font_combo
        group.preview_label = preview_label
        group.index = index
        group.config_name = config_name
        group.config_desc = config_desc

        layout = QHBoxLayout()
        layout.addWidget(font_combo, 1)
        layout.addWidget(preview_label, 5)
        group.setLayout(layout)
        return group

    def font_save_current_as_preset(self):
        """保存当前的字体选择未预设"""
        if not self.font_files:
            self.pop_message_box("没有加载字体文件，无法保存预设！")
            return
        preset_name, ok = QInputDialog.getText(self, "保存预设", "请输入预设名称：")
        if not ok or not preset_name:
            return
        preset_data = {"selections": {}}
        for group in self.font_groups:
            group_idx = group.index
            selected_idx = group.font_combo.currentIndex()
            if 0 <= selected_idx < len(self.font_files):
                select_file = self.font_files[selected_idx]
                preset_data["selections"][group_idx] = Path(select_file).name
        # 保存文件
        preset_file = Path("fontPreset") / f"{preset_name}.json"
        preset_file.write_text(json.dumps(preset_data, ensure_ascii=False, indent=2), encoding='utf-8')
        self.pop_message_box(f"预设 {preset_name} 已保存", "information")
        self.font_load_presets()

    def font_load_presets(self):
        """加载保存的预设"""
        self.font_presets = {}
        self.ui.comboBox_font_preset.clear()
        self.ui.comboBox_font_preset.addItem("-- 选择预设 --")
        for file in Path("fontPreset").iterdir():
            if file.suffix != '.json':
                continue
            try:
                with file.open('r', encoding='utf-8') as f:
                    self.font_presets[file.stem] = json.load(f)
                    self.ui.comboBox_font_preset.addItem(file.stem)
            except Exception as e:
                log_print(f"加载预设 {file.stem} 失败：{str(e)}")

    def font_load_selected_preset(self, index):
        """加载选中的预设"""
        preset_name = self.ui.comboBox_font_preset.currentText()
        if index <= 0 or preset_name not in self.font_presets:
            return
        font_filenames = [Path(file).name for file in self.font_files]
        # 当前预设数据
        selections = self.font_presets[preset_name]["selections"]
        for group_idx, filename in selections.items():
            for group in self.font_groups:
                if group.index == int(group_idx):
                    file_index = font_filenames.index(filename)
                    group.font_combo.setCurrentIndex(file_index)
                    self.font_update_preview(group, file_index)

    def font_delete_selected_preset(self):
        """删除当前的预设"""
        current_idx = self.ui.comboBox_font_preset.currentIndex()
        if current_idx <= 0:
            self.pop_message_box("请先选择要删除的预设！")
            return
        preset_name = self.ui.comboBox_font_preset.currentText()
        if not self.pop_message_box(f"确定要删除预设{preset_name}吗？", "question"):
            return
        preset_path = Path("fontPreset") / f"{preset_name}.json"
        preset_path.unlink()
        self.pop_message_box(f"删除预设{preset_name}成功", "information")
        self.font_load_presets()

    def font_load_and_add(self):
        """读取项目目录fonts文件夹中的字体文件，添加进下拉框中"""
        if self.font_loaded_status:
            return
        font_filenames = [Path(f).name for f in self.font_files]
        for group in self.font_groups:
            group.font_combo.clear()
            if self.font_files:
                group.font_combo.addItems(font_filenames)
                self.font_update_preview(group, 0)
                self.font_loaded_status = True
            else:
                group.preview_label.setText("未找到可用字体文件")

    def _font_load_from_directory(self):
        """从指定目录加载字体文件，返回字体家族列表和映射关系"""
        supported_formats = ('.ttf', '.otf', '.ttc', '.woff', '.woff2')
        font_files = []
        font_id_map = {}
        # 清除之前加载的应用字体
        for font_id in QFontDatabase.applicationFontFamilies(-1):
            QFontDatabase.removeApplicationFont(font_id)
        for entry in Path("fonts").iterdir():
            if not entry.is_file() or entry.suffix.lower() not in supported_formats:
                continue
            # 加载字体文件并获取ID
            font_id = QFontDatabase.addApplicationFont(str(entry))
            if font_id != -1:
                font_files.append(str(entry))  # 保持路径为字符串格式
                font_id_map[str(entry)] = font_id
            else:
                log_print(f"警告: 无法加载字体文件 {entry.name}")

        # 排序并处理空结果
        font_files.sort(key=lambda x: Path(x).name.lower())
        if not font_files:
            self.pop_message_box("未在fonts目录中找到可用的字体文件", "information")
        return font_files, font_id_map

    def font_update_preview(self, group, index):
        """更新字体预览"""
        if not self.font_files:
            return
        if index < 0 or index >= len(self.font_files):
            return
        selected_file = self.font_files[index]
        font_filename = Path(selected_file).name
        font_id = self.font_id_map.get(selected_file)
        if font_id == -1:
            group.preview_label.setText(f"无法加载字体: {font_filename}")
            return
        families = QFontDatabase.applicationFontFamilies(font_id)
        if not families:
            group.preview_label.setText(f"无法识别字体家族: {font_filename}")
            return
        font = QFont(families[0], 16)
        # 应用字体到预览标签
        group.preview_label.setFont(font)
        group.preview_label.setText(self.font_group_preview_text[group.index])
        group.preview_label.setStyleSheet("padding: 10px; border: 1px solid #ccc;")

    def font_clean(self):
        """其他 清理翻译目录"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        if not self.pop_message_box("是否清除翻译目录下所有JSON文件？\n该操作无法撤销！", "question"):
            return
        file_util.remove_file_from_path(self.tl_path)
        self.pop_message_box("清理成功", "information")

    def font_set(self):
        """其他 设置字体"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        if not self.font_files:
            self.pop_message_box("没有可复制的字体，请先加载字体文件！")
            return
        rpy_configs = []
        copied_files = set()
        dest_path = Path(self.tl_path) / "fonts"

        for group in self.font_groups:
            group_index = group.index
            selected_idx = group.font_combo.currentIndex()
            config_name, config_desc = self.font_group_config_mapping[group_index]
            if selected_idx < 0 or selected_idx >= len(self.font_files):
                continue
            selected_file = self.font_files[selected_idx]
            file_util.copy_file_to_path(Path(selected_file), dest_path)
            copied_files.add(selected_file)
            short_dest_path = list(dest_path.parts[dest_path.parts.index("tl"):])
            short_dest_path.append(Path(selected_file).name)
            short_dest_name = "/".join(short_dest_path)
            rpy_configs.append(f'    # {config_desc}\n'
                               f'    {config_name} = "{short_dest_name}"')

        rpy_content = f'init 1000 python:\n    renpy.game.preferences.language = "{self.tl_name}"\n\n'
        rpy_content += f'translate {self.tl_name} python:\n'
        rpy_content += "\n".join(rpy_configs)

        rpy_path = Path(self.tl_path) / "style.rpy"
        rpy_path.write_text(rpy_content + "\n\n", encoding='utf-8')
        self.pop_message_box(f"复制{len(copied_files)}个字体文件，生成style.rpy文件成功", "information")

    def font_replace_source(self):
        """字体 替换源文件中的font编码"""
        try:
            fonts_strings = file_util.extract_font_strings_from_dir(self.game_main_path)

            if not fonts_strings:
                self.pop_message_box("未提取到任何字体定义！")
                return

            # 创建并显示替换窗口
            dialog = FontReplaceDialog(self, self.game_main_path, fonts_strings, self.tl_path)
            dialog.exec()

        except Exception as e:
            self.pop_message_box(f"提取字体失败：{str(e)}")

    def init_pack_connection(self):
        """打包 信号槽绑定"""
        # 打包 读取文件 按钮绑定
        self.init_pack_item_view()
        self.ui.pack_read_file_btn.clicked.connect(self.pack_read_file)
        # 打包 全选 按钮绑定
        self.ui.pack_select_all_btn.clicked.connect(self.pack_select_all)
        # 打包 反选 按钮绑定
        self.ui.pack_select_reverse_btn.clicked.connect(self.pack_select_reverse)
        # 打包 打包游戏文件 按钮绑定
        self.ui.pack_btn.clicked.connect(self.pack_files)
        # 打包 清除文件 按钮绑定
        self.ui.pack_remove_btn.clicked.connect(self.pack_remove)

    def pack_read_file(self):
        """打包 读取文件"""
        if not self.checked_path:
            self.pop_message_box("请确认游戏路径！")
            return
        self.init_pack_item_view()
        game_path = Path(self.game_main_path) / 'game'
        dir_list, file_list = file_util.get_file_and_dir_list(str(game_path), '')
        log_print(f'文件夹列表{dir_list}')
        log_print(f'文件列表{file_list}')
        for row, dir_name in enumerate(dir_list):
            check = dir_name not in ['cache', 'saves', 'tl']
            self.pack_item_model.setItem(row, 0, self._create_standard_item(None, check_able=True, checked=check))
            self.pack_item_model.setItem(row, 1, self._create_standard_item(dir_name))
        start_row = len(dir_list)
        for row, file_name in enumerate(file_list, start=start_row):
            check = file_name not in ['script_version.txt'] and not file_name.endswith('.rpa')
            self.pack_item_model.setItem(row, 0, self._create_standard_item(None, check_able=True, checked=check))
            self.pack_item_model.setItem(row, 1, self._create_standard_item(file_name))

    def pack_select_all(self):
        """打包 全选"""
        for row in range(self.pack_item_model.rowCount()):
            self.pack_item_model.item(row, 0).setCheckState(Qt.CheckState.Checked)

    def pack_select_reverse(self):
        """打包 反选"""
        for row in range(self.pack_item_model.rowCount()):
            check_item = self.pack_item_model.item(row, 0)
            check_status = check_item.checkState() == Qt.CheckState.Checked
            check_item.setCheckState(Qt.CheckState.Unchecked if check_status else Qt.CheckState.Checked)

    def pack_files(self):
        """打包文件"""
        selected_items = [
            self.pack_item_model.item(row, 1).text()
            for row in range(self.pack_item_model.rowCount())
            if self.pack_item_model.item(row, 0).checkState() == Qt.CheckState.Checked
        ]
        if not selected_items:
            self.pop_message_box("请选中需要打包的文件！")
            return
        selected_items.reverse()
        pack_name = self.ui.pack_name_line_edit.text() or self.ui.pack_name_line_edit.placeholderText()
        log_print(f'打包文件名:{pack_name},打包游戏文件选中文件列表:{selected_items}')
        self.pack_thread = PackThread(pack_name, self.game_main_path, selected_items)
        self.pack_thread.task_finished.connect(self.on_pack_finish)
        self.pack_thread.start()
        self.ui.pack_btn.setText("打包文件中...")
        self.ui.pack_btn.setEnabled(False)

    def on_pack_finish(self):
        """打包完成时触发"""
        self.pop_message_box("打包完成", "information")
        self.ui.pack_btn.setText("打包游戏文件")
        self.ui.pack_btn.setEnabled(True)

    def pack_remove(self):
        """打包 移除选中项"""
        selected_items = [
            self.pack_item_model.item(row, 1).text()
            for row in range(self.pack_item_model.rowCount())
            if self.pack_item_model.item(row, 0).checkState() == Qt.CheckState.Checked
        ]
        if not selected_items:
            self.pop_message_box("请选中需要删除的文件！")
            return
        count = len(selected_items)
        if not self.pop_message_box(f"确认清除选中的{count}项文件吗？\n该操作不可撤销！", "question"):
            return
        for item in selected_items:
            item_path = Path(self.game_main_path) / 'game' / item
            if item_path.is_dir():
                shutil.rmtree(item_path)
            else:
                item_path.unlink()
        self.pop_message_box(f"清除{count}项文件完成", "information")
        self.ui.pack_read_file_btn.click()

    # noinspection PyUnresolvedReferences
    def init_shortcut_connection(self):
        self.shortcut_json_search_replace = QShortcut(QKeySequence("Ctrl+R"), self)
        self.shortcut_json_search_replace.activated.connect(self._shortcut_json_search_replace)
        self.ui.json_search_replace_btn.setToolTip("快捷键：Ctrl+R")
        self.shortcut_json_save = QShortcut(QKeySequence("Ctrl+S"), self)
        self.shortcut_json_save.activated.connect(self._shortcut_json_save)
        self.ui.json_save_btn.setToolTip("快捷键：Ctrl+S")
        self.shortcut_json_focus_search = QShortcut(QKeySequence("Ctrl+F"), self)
        self.shortcut_json_focus_search.activated.connect(self._shortcut_json_focus_search)
        self.ui.json_search_original_edit.setToolTip("快捷键：Ctrl+F")

        # self.shortcut_json_next_edit = QShortcut(QKeySequence(Qt.Key.Key_Enter), self)
        # self.shortcut_json_next_edit.activated.connect(self._shortcut_json_next_edit)

    def _shortcut_json_search_replace(self):
        if self.ui.tabWidget.currentIndex() != 3:
            return
        self.json_search_replace()

    def _shortcut_json_save(self):
        if self.ui.tabWidget.currentIndex() != 3:
            return
        self.json_save()

    def _shortcut_json_focus_search(self):
        if self.ui.tabWidget.currentIndex() != 3:
            return
        self.ui.json_search_original_edit.setFocus()

    # def _shortcut_json_next_edit(self):
    #     """跳转到下一个编辑项"""
    #     if self.ui.tabWidget.currentIndex() != 3:
    #         return
    #     current_index = self.ui.json_view.currentIndex()
    #     if current_index.isValid():
    #         row, col = current_index.row(), current_index.column()
    #         next_row, next_col = row + 2, col
    #         if next_row >= self.json_model.rowCount():
    #             return
    #         next_index = self.json_model.index(next_row, next_col)
    #         self.ui.json_view.setCurrentIndex(next_index)
    #         self.ui.json_view.scrollTo(next_index)
    #         self.ui.json_view.edit(next_index)

    def init_extract_view(self):
        """
        初始化提取视图
        :return: None
        """
        self.extract_model.clear()
        self.extract_model.setHorizontalHeaderLabels(["选择", "内容", "来源"])
        self.ui.extract_view.setModel(self.extract_model)
        self.ui.extract_view.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.ui.extract_view.setColumnWidth(0, 40)
        self.ui.extract_view.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.ui.extract_view.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

    def init_character_name_view(self):
        """
        初始化角色名称视图
        :return: None
        """
        self.character_model.clear()
        self.character_model.setHorizontalHeaderLabels(["选择", "原始", "翻译", "启用替换", "来源"])
        self.ui.character_name_view.setModel(self.character_model)
        self.ui.character_name_view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

    def init_general_file_view(self):
        """
        初始化通用文件视图
        :return: None
        """
        self.general_model.clear()
        self.general_model.setHorizontalHeaderLabels(["选择", "原始", "翻译"])
        self.ui.general_file_view.setModel(self.general_model)
        self.ui.general_file_view.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.ui.general_file_view.setColumnWidth(0, 40)
        self.ui.general_file_view.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.ui.general_file_view.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

    def init_file_tree_view(self):
        """
        初始化文件树视图
        :return: None
        """
        self.file_tree_model.clear()
        self.file_tree_model.setHorizontalHeaderLabels(["文件", "提取", "翻译", "错误"])
        self.ui.file_tree_view.setModel(self.file_tree_model)
        self.ui.file_tree_view.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.ui.file_tree_view.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.ui.file_tree_view.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.ui.file_tree_view.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.ui.file_tree_view.setColumnWidth(1, 35)
        self.ui.file_tree_view.setColumnWidth(2, 80)
        self.ui.file_tree_view.setColumnWidth(3, 80)

    def init_json_view(self):
        """
        初始化JSON视图
        :return: None
        """
        self.json_model.clear()
        self.json_model.setHorizontalHeaderLabels(["选择", "匹配", "内容", "标识符", "来源"])
        self.ui.json_view.setModel(self.json_model)
        self.ui.json_view.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.ui.json_view.setColumnWidth(0, 40)
        self.ui.json_view.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.ui.json_view.setColumnWidth(1, 40)
        self.ui.json_view.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.ui.json_view.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.ui.json_view.setColumnWidth(3, 120)
        self.ui.json_view.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self.ui.json_view.setColumnWidth(4, 100)
        self.ui.json_view.setItemDelegate(self.delegate)

    def init_pack_item_view(self):
        """
        初始化打包项目视图
        :return: None
        """
        self.pack_item_model.clear()
        self.pack_item_model.setHorizontalHeaderLabels(["选择", "文件"])
        self.ui.pack_item_view.setModel(self.pack_item_model)
        self.ui.pack_item_view.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.ui.pack_item_view.setColumnWidth(0, 40)
        self.ui.pack_item_view.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)


if __name__ == "__main__":
    # 1.创建一个QApplication类的实例
    app = QApplication(sys.argv)
    # 2.创建一个窗口
    w = MainWindow()
    w.showMaximized()
    # 6.进入程序的主循环并通过exit()函数确保主循环安全结束
    sys.exit(app.exec())

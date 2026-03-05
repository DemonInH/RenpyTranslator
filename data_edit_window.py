import json
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QStandardItemModel, QStandardItem
from PyQt6.QtWidgets import QWidget, QMessageBox, QHeaderView

from ui_data_edit_window import Ui_DataEdit


class DataEditWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.ui = Ui_DataEdit()
        self.ui.setupUi(self)

        self.data_model = QStandardItemModel()
        self.model_data = {}
        self.current_file = ""
        self.base_path = Path("dataPreset")
        self.config = {
            "regex": {
                "header_labels": ["正则", "备注", "自动提取"],
                "resize_modes": [QHeaderView.ResizeMode.Stretch] * 2 + [QHeaderView.ResizeMode.Fixed],
                "fixed_widths": {2: 80}  # 列索引: 固定宽度
            },
            "common": {
                "header_labels": ["原文", "译文", "调用次数"],
                "resize_modes": [QHeaderView.ResizeMode.Stretch] * 2 + [QHeaderView.ResizeMode.Fixed],
                "fixed_widths": {2: 80}
            },
            "screens": {
                "header_labels": ["原文", "译文", "调用次数"],
                "resize_modes": [QHeaderView.ResizeMode.Stretch] * 2 + [QHeaderView.ResizeMode.Fixed],
                "fixed_widths": {2: 80}
            },
            "term": {
                "header_labels": ["原文", "译文", "调用次数", "启用替换"],
                "resize_modes": [QHeaderView.ResizeMode.Stretch] * 2 + [QHeaderView.ResizeMode.Fixed] * 2,
                "fixed_widths": {2: 80, 3: 80}
            }
        }

        self._connect_signals()
        self.load_data()

    def _connect_signals(self) -> None:
        """连接信号槽"""
        self.ui.comboBox_select.currentIndexChanged.connect(self.load_data)
        self.ui.btn_save.clicked.connect(self.save_data)
        self.ui.btn_search.clicked.connect(self.search_data)
        self.ui.btn_add.clicked.connect(self.add_data)
        self.ui.btn_delete.clicked.connect(self.delete_data)

        self.ui.lineEdit_old.returnPressed.connect(self.search_data)
        self.ui.lineEdit_new.returnPressed.connect(self.search_data)
        # noinspection PyUnresolvedReferences
        self.data_model.itemChanged.connect(self.model_data_changed)

    @staticmethod
    def _create_item(text, edit_able=False, check_able=False, checked=False) -> "QStandardItem":
        """创建标准QStandardItem"""
        item = QStandardItem(text)
        item.setEditable(edit_able)
        item.setCheckable(check_able)
        if check_able and checked:
            item.setCheckState(Qt.CheckState.Checked)
        return item

    def model_data_changed(self, item: QStandardItem):
        if self.ui.label_select.text().endswith("*"):
            return
        self.ui.label_select.setText(self.ui.label_select.text() + "*")

    def load_data(self) -> None:
        self.current_file = self.ui.comboBox_select.currentText()
        self.init_data_view()
        # 插入模型数据
        self._insert_model_data()
        self.model_data = self._collect_data_from_model()
        self.ui.label_select.setText(f"{self.base_path}/{self.current_file}.json")

    def init_data_view(self) -> None:
        """
        1. 清空模型数据
        2. 初始化表头列宽
        3. 插入模型数据
        """
        self.data_model.clear()
        self.ui.data_view.setModel(self.data_model)
        # 根据配置读取
        current_config = self.config[self.current_file]
        # 表头列宽
        self._configure_headers(current_config)

    def _configure_headers(self, config: dict[str, Any]) -> None:
        """配置表头列宽"""
        header = self.ui.data_view.horizontalHeader()
        self.data_model.setHorizontalHeaderLabels(config["header_labels"])
        for col_idx, mode in enumerate(config["resize_modes"]):
            header.setSectionResizeMode(col_idx, mode)

        for col_idx, width in config["fixed_widths"].items():
            self.ui.data_view.setColumnWidth(col_idx, width)

    def _insert_model_data(self) -> None:
        """插入模型数据"""
        file_path = self.base_path / f"{self.current_file}.json"
        if not file_path.exists():
            QMessageBox.warning(self, "警告", f"文件{file_path}不存在！")
            return
        try:
            json_data = json.loads(file_path.read_text(encoding='utf-8'))
            self._populate_data(json_data)
        except json.JSONDecodeError as e:
            QMessageBox.warning(self, "解析错误", f"JSON文件解析失败: {str(e)}")
        except Exception as e:
            QMessageBox.warning(self, "错误", f"加载数据失败: {str(e)}")

    def _populate_data(self, json_data: dict[str, Any]) -> None:
        """根据选中类型填充数据"""
        if self.current_file == "regex":
            self._populate_regex_data(json_data)
        elif self.current_file in ["common", "screens"]:
            self._populate_common_data(json_data)
        elif self.current_file == "term":
            self._populate_term_data(json_data)

    def _populate_regex_data(self, json_data: dict[str, Any]) -> None:
        """填充正则类型数据"""
        for row, key in enumerate(json_data.keys()):
            self.data_model.setItem(row, 0, self._create_item(key, edit_able=True))
            key_data = json_data[key]
            comment = key_data.get("comment", "")
            auto_extract = key_data.get("auto_extract", False)
            self.data_model.setItem(row, 1, self._create_item(comment, edit_able=True))
            self.data_model.setItem(row, 2, self._create_item(None, check_able=True, checked=auto_extract))

    def _populate_common_data(self, json_data: dict[str, Any]) -> None:
        """填充通用类型数据"""
        for row, key in enumerate(json_data.keys()):
            self.data_model.setItem(row, 0, self._create_item(key, edit_able=True))
            key_data = json_data[key]
            new = key_data.get("new", "")
            use_count = str(key_data.get("use_count", 0))
            self.data_model.setItem(row, 1, self._create_item(new, edit_able=True))
            self.data_model.setItem(row, 2, self._create_item(use_count))

    def _populate_term_data(self, json_data: dict[str, Any]) -> None:
        """填充正则类型数据"""
        for row, key in enumerate(json_data.keys()):
            self.data_model.setItem(row, 0, self._create_item(key, edit_able=True))
            key_data = json_data[key]
            new = key_data.get("new", "")
            use_count = str(key_data.get("use_count", 0))
            enable_replace = key_data.get("enable_replace", False)
            self.data_model.setItem(row, 1, self._create_item(new, edit_able=True))
            self.data_model.setItem(row, 2, self._create_item(use_count))
            self.data_model.setItem(row, 3, self._create_item(None, check_able=True, checked=enable_replace))

    def save_data(self) -> None:
        """保存数据"""
        file_path = self.base_path / f"{self.current_file}.json"
        data_to_save = self._collect_data_from_model()
        file_path.write_text(json.dumps(data_to_save, ensure_ascii=False, indent=2), encoding='utf-8')
        label_select = self.ui.label_select.text()
        if label_select.endswith("*"):
            self.ui.label_select.setText(label_select[:-1])
        QMessageBox.information(self, "成功", f"已保存到{file_path}")

    def _collect_data_from_model(self) -> dict[str, Any]:
        """从模型收集数据"""
        if self.current_file == "regex":
            return self._collect_regex_data()
        elif self.current_file in ["common", "screens"]:
            return self._collect_common_data()
        elif self.current_file == "term":
            return self._collect_term_data()
        return {}

    def _collect_regex_data(self) -> dict[str, Any]:
        data = {}
        row_count = self.data_model.rowCount()
        for row in range(row_count):
            key_item = self.data_model.item(row, 0)
            if key_item and key_item.text().strip():
                key = key_item.text()
                data[key] = {
                    "comment": self.data_model.item(row, 1).text(),
                    "auto_extract": self.data_model.item(row, 2).checkState() == Qt.CheckState.Checked
                }
        return data

    def _collect_common_data(self) -> dict[str, Any]:
        data = {}
        row_count = self.data_model.rowCount()
        for row in range(row_count):
            key_item = self.data_model.item(row, 0)
            if key_item and key_item.text().strip():
                key = key_item.text()
                data[key] = {
                    "new": self.data_model.item(row, 1).text(),
                    "use_count": int(self.data_model.item(row, 2).text())
                }
        return data

    def _collect_term_data(self) -> dict[str, Any]:
        data = {}
        row_count = self.data_model.rowCount()
        for row in range(row_count):
            key_item = self.data_model.item(row, 0)
            if key_item and key_item.text().strip():
                key = key_item.text()
                data[key] = {
                    "new": self.data_model.item(row, 1).text(),
                    "use_count": int(self.data_model.item(row, 2).text()),
                    "enable_replace": self.data_model.item(row, 3).checkState() == Qt.CheckState.Checked
                }
        return data

    def search_data(self) -> None:
        """查找"""
        row_count = self.data_model.rowCount()
        old_text = self.ui.lineEdit_old.text()
        new_text = self.ui.lineEdit_new.text()
        if not old_text and not new_text:
            for row in range(row_count):
                self.ui.data_view.showRow(row)
            return
        for row_idx, key in enumerate(self.model_data.keys()):
            old_match = old_text.lower() in key.lower() if old_text else True
            if self.current_file == "regex":
                new_match = new_text.lower() in self.model_data[key]["comment"].lower() if new_text else True
            else:
                new_match = new_text.lower() in self.model_data[key]["new"].lower() if new_text else True

            if not (old_match and new_match):
                self.ui.data_view.hideRow(row_idx)

    def add_data(self) -> None:
        """添加新行"""
        row = self.data_model.rowCount()
        self.data_model.setItem(row, 0, self._create_item("", edit_able=True))
        self.data_model.setItem(row, 1, self._create_item("", edit_able=True))
        if self.current_file == "regex":
            self.data_model.setItem(row, 2, self._create_item(None, check_able=True))
        elif self.current_file in ["common", "screens"]:
            self.data_model.setItem(row, 2, self._create_item("0", edit_able=False))
        elif self.current_file == "term":
            self.data_model.setItem(row, 2, self._create_item("0", edit_able=False))
            self.data_model.setItem(row, 3, self._create_item(None, check_able=True))
        self.ui.data_view.scrollToBottom()

    def delete_data(self) -> None:
        """删除选中的数据"""
        selected_rows = set()
        # 获取所有选中的单元格
        for index in self.ui.data_view.selectedIndexes():
            selected_rows.add(index.row())
        if not selected_rows:
            QMessageBox.information(self, "提示", "请先选择要删除的行")
            return
        reply = QMessageBox.question(self, "确认", f"确认删除选中的{len(selected_rows)}行数据？",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.No:
            return
        # 从最后一行开始删除，避免索引变化问题
        for row in sorted(selected_rows, reverse=True):
            self.data_model.removeRow(row)

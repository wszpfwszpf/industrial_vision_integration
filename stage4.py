"""阶段四 · PyCharm 直接运行。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "outputs" / "stage4"
DEFAULT_RECIPE = ROOT / "recipes" / "standard.json"
PROTOCOL = "Modbus TCP"
PORT = 15040
BATCH_SIZE = 10
POLL_MS = 40
TIMEOUT_MS = 1800

import asyncio
import json
import logging
import sqlite3

from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QGridLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QAbstractItemView)

from communication.links import JsonLink, ModbusLink
from communication.session import run
from controller.trace_station import TraceStation
from stage3 import Workstation
from storage.history import History, COLUMNS


class Records(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.source = parent.archive
        self.setWindowTitle("历史追溯 · 双击单元格查看完整内容")
        self.resize(1100, 540)
        grid = QGridLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("工件号、日期、产品或故障代码")
        self.filter = QComboBox()
        self.filter.addItems(["全部", "OK", "NG", "ERROR"])
        refresh, export = QPushButton("查询"), QPushButton("导出当前结果 CSV")
        for i, widget in enumerate([self.search, self.filter, refresh, export]):
            grid.addWidget(widget, 0, i)
        self.stats = QLabel()
        grid.addWidget(self.stats, 1, 0, 1, 4)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setColumnWidth(0, 260)
        self.table.setColumnWidth(1, 230)
        self.table.itemDoubleClicked.connect(lambda item: QMessageBox.information(
            self, COLUMNS[item.column()], item.text()))
        grid.addWidget(self.table, 2, 0, 1, 4)
        refresh.clicked.connect(self.query)
        self.search.returnPressed.connect(self.query)
        export.clicked.connect(self.export)
        self.query()

    def query(self):
        archive = self.source
        self.rows = archive.rows(self.search.text().strip(),
                                 self.filter.currentText() if self.filter.currentIndex() else "")
        self.table.setRowCount(len(self.rows))
        for i, row in enumerate(self.rows):
            for j, value in enumerate(row):
                self.table.setItem(i, j, QTableWidgetItem("" if value is None else str(value)))
        states = [row[4] for row in self.rows]
        ok, ng = states.count("OK"), states.count("NG")
        rate = f"{ok/(ok+ng):.1%}" if ok+ng else "—"
        self.stats.setText(f"合格 {ok}    不合格 {ng}    异常 {states.count('ERROR')}    合格率 {rate}")

    def export(self):
        try:
            path = self.source.export(self.rows)
            QMessageBox.information(self, "导出完成", str(path))
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", str(exc))


class RecipeEditor(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("产品配方 · 修改参数请增加 version，新增产品请更改 product")
        self.resize(660, 510)
        grid = QGridLayout(self)
        self.list = QComboBox()
        self.editor = QPlainTextEdit()
        for product, version, raw in parent.archive.db.execute(
                "SELECT * FROM recipes ORDER BY product, version DESC"):
            self.list.addItem(f"{product} v{version}", raw)
        self.list.currentIndexChanged.connect(self.load)
        self.editor.setPlainText(json.dumps(parent.recipe, ensure_ascii=False, indent=2))
        self.list.setCurrentText(f"{parent.recipe['product']} v{parent.recipe['version']}")
        grid.addWidget(self.list, 0, 0)
        read, save = QPushButton("加载 JSON 文件"), QPushButton("保存并切换")
        read.clicked.connect(self.read)
        save.clicked.connect(self.apply)
        grid.addWidget(read, 0, 1)
        grid.addWidget(self.editor, 1, 0, 1, 2)
        grid.addWidget(QLabel("save 可填 ALL（全部）、NG（仅不合格）、NONE（不保存）"), 2, 0)
        grid.addWidget(save, 2, 1)

    def load(self):
        self.editor.setPlainText(json.dumps(json.loads(self.list.currentData()), ensure_ascii=False, indent=2))

    def read(self):
        name, _ = QFileDialog.getOpenFileName(self, "加载配方", str(ROOT/"recipes"), "JSON (*.json)")
        if name:
            try:
                self.editor.setPlainText(Path(name).read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError) as exc:
                QMessageBox.warning(self, "E401", str(exc))

    def apply(self):
        try:
            data = json.loads(self.editor.toPlainText())
            if not isinstance(data, dict):
                raise ValueError("需要 JSON 对象")
            self.parent().archive.register(data)
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "配方未应用", str(exc))
            return
        self.parent().submit(data)
        self.accept()


class TracePanel(Workstation):
    def __init__(self, root=DATA, batch=BATCH_SIZE):
        self.archive = History(root)
        self.recipe = None
        super().__init__(batch)
        self.setWindowTitle(f"IVSI 04 · 故障诊断与质量追溯 · {PROTOCOL}")
        self.product = QLabel("等待配方")
        self.edit = QPushButton("产品配方")
        self.edit.setEnabled(False)
        self.edit.clicked.connect(lambda: RecipeEditor(self).exec())
        records = QPushButton("历史查询与导出")
        records.clicked.connect(lambda: Records(self).exec())
        self.faults = QComboBox()
        for title, cmd in [("相机断线", "camera"), ("采集超时", "timeout"),
                           ("算法异常", "algorithm"), ("数据库异常", "database"),
                           ("重复触发", "duplicate")]:
            self.faults.addItem(title, cmd)
        self.test = QPushButton("执行故障测试")
        self.test.setEnabled(False)
        self.test.clicked.connect(lambda: self.submit(self.faults.currentData()))
        for i, widget in enumerate([self.product, self.edit, records, self.faults, self.test]):
            self.layout().addWidget(widget, 9+i//3, i%3)

    def work(self):
        station = None
        try:
            recipe = json.loads(DEFAULT_RECIPE.read_text(encoding="utf-8-sig"))
            station = TraceStation(DATA, recipe, self.update_received.emit)
            link = {"TCP": JsonLink, "Modbus TCP": ModbusLink}[PROTOCOL]()
            asyncio.run(run(link, PORT, self.commands, self.stop, self.update_received.emit,
                            period=POLL_MS/1000, timeout=TIMEOUT_MS/1000, station=station))
        except Exception as exc:
            logging.exception("工作站停止")
            self.update_received.emit("fatal", f"启动或运行失败 {exc}")
        finally:
            if station:
                station.close()

    def display(self, kind, data):
        if kind == "recipe":
            self.recipe = data
            self.product.setText(f"{data['product']} v{data['version']} · 存图 {data['save']}")
            return
        super().display(kind, data)
        if kind in ("status", "fatal"):
            for button in (self.edit, self.test):
                button.setEnabled(self.buttons[1].isEnabled())

    def closeEvent(self, event):
        super().closeEvent(event)
        self.archive.db.close()


if __name__ == "__main__":
    app = QApplication([])
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=DATA/"stage4.log", encoding="utf-8", level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s")
        panel = TracePanel()
        panel.show()
        app.exec()
    except (OSError, sqlite3.Error) as exc:
        QMessageBox.critical(None, "E501 存储初始化失败", str(exc))

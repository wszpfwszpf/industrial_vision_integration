"""IVSI · Windows / PyCharm 直接运行。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "outputs" / "stage5"
DEFAULT_RECIPE = ROOT / "recipes" / "standard.json"
PROTOCOL = "Modbus TCP"    # 或 TCP
PLC_PORT = 15050
ROBOT_PORT = 15051
BATCH_SIZE = 10
POLL_MS = 40
TIMEOUT_MS = 1800

import asyncio
import json
import logging
import sqlite3
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QHBoxLayout, QVBoxLayout,
                               QTabWidget, QComboBox, QPushButton, QPlainTextEdit,
                               QSpinBox, QMessageBox, QScrollArea)

from communication.links import JsonLink, ModbusLink
from communication.session import run
from controller.integrated import Integrated, CASES
from stage4 import TracePanel, Records, RecipeEditor

LABELS = ["零件外径测量与分拣", "四相机表面缺陷检测", "机器人视觉引导"]
WORDS = "Task_ID Trigger ACK Reset PLC心跳 Ready Busy Done OK NG Error Result_ID 视觉心跳".split()


async def operate(station, commands, stop, report, plc_port=PLC_PORT,
                  robot_port=ROBOT_PORT, protocol=PROTOCOL, period=POLL_MS/1000):
    link = {"TCP": JsonLink, "Modbus TCP": ModbusLink}[protocol]()
    await station.robot.start(robot_port)
    try:
        await run(link, plc_port, commands, stop, report, period=period,
                  timeout=TIMEOUT_MS/1000, station=station)
    finally:
        await station.robot.close()


class Console(TracePanel):
    def __init__(self):
        super().__init__(DATA, BATCH_SIZE)
        self.status.hide()
        self.stats.hide()
        self.active = CASES[0]
        self.mode = QComboBox()
        self.mode.addItems(LABELS)
        self.mode.setEnabled(False)
        self.mode.activated.connect(self.change)
        self.current_case = QLabel("当前 · 外径测量")
        self.feedback = QLabel("等待任务")

        self.faults.addItem("机器人断线", "robot")
        self.faults.addItem("方向标记缺失", "marker")
        self.monitor = QLabel("等待连接")
        self.monitor.setWordWrap(True)
        self.devices = QLabel()
        self.matrix = QLabel("引导案例运行后显示位姿")
        self.logbook = QPlainTextEdit()
        self.logbook.setReadOnly(True)
        self.logbook.setMaximumBlockCount(3000)
        self.summary = QLabel()
        self.recipe_text = QPlainTextEdit()
        self.recipe_text.setReadOnly(True)
        self.custom = QPushButton("运行自定义批次")
        self.custom.setEnabled(False)
        self.size_box = QSpinBox()
        self.size_box.setRange(1, 10000)
        self.size_box.setValue(BATCH_SIZE)
        self.custom.clicked.connect(lambda: self.submit(self.size_box.value()))
        self.manage = QPushButton("新增、修改或加载配方")
        self.manage.setEnabled(False)
        self.manage.clicked.connect(lambda: RecipeEditor(self).exec())
        self.last_signals = None
        self.trace = QPlainTextEdit()
        self.trace.setReadOnly(True)
        self.trace.setMaximumBlockCount(300)

    def submit(self, value):
        if value in ("robot", "marker") and self.active != "引导":
            self.display("log", "请先切换到机器人视觉引导")
            return
        super().submit(value)

    def change(self, index):
        self.mode.setCurrentIndex(CASES.index(self.active))
        self.submit((CASES[index],))

    def work(self):
        station = None
        try:
            recipe = json.loads(DEFAULT_RECIPE.read_text(encoding="utf-8-sig"))
            station = Integrated(DATA, recipe, self.update_received.emit)
            asyncio.run(operate(station, self.commands, self.stop, self.update_received.emit))
        except Exception as exc:
            logging.exception("工作站已停止")
            self.update_received.emit("fatal", f"检查端口、配方及数据目录 · {exc}")
        finally:
            if station:
                station.close()

    def display(self, kind, data):
        if kind == "case":
            self.active = data
            index = CASES.index(data)
            self.mode.setCurrentIndex(index)
            self.current_case.setText("当前 · " + data)
            self.feedback.setText("等待任务")
            self.matrix.setText("等待引导任务")
            for i, image in enumerate(self.images):
                image.setText("等待新任务")
                self.details[i].setText(f"CAM-{i+1}")
            self.display("log", f"切换至{LABELS[index]}，本次计数累计")
            return
        if kind == "registers":
            req, resp, states = data
            words = req + resp
            self.monitor.setText("    ".join(f"{n} = {v}" for n, v in zip(WORDS[:5], req))
                                 + "\n\n" + "    ".join(f"{n} = {v}" for n, v in zip(WORDS[5:], resp)))
            signals = tuple(words[:4]+words[5:12])
            if signals != self.last_signals:
                self.trace.appendPlainText(f"#{req[0]}  " + "  ".join(
                    WORDS[i] for i in (1, 2, 3, 5, 6, 7, 8, 9, 10) if words[i]))
                self.last_signals = signals
            self.devices.setText("      ".join(f"CAM-{i+1} · {s}" for i, s in enumerate(states)))
            return
        if kind == "pose":
            task, m = data
            xyz = " / ".join(f"{row[3]:.2f}" for row in m[:3])
            self.feedback.setText(f"#{task} ACK → DONE  ·  {xyz} mm")
            self.matrix.setText(f"#{task}   基座系 XYZ (mm)   {xyz}   ·   ACK → DONE\n\n" +
                                "\n".join("    ".join(f"{x:10.5f}" for x in row) for row in m))
            return
        if kind in ("log", "fatal"):
            self.logbook.appendPlainText(datetime.now().strftime("%H:%M:%S  ") + data)
        if kind == "recipe":
            self.recipe_text.setPlainText(json.dumps(data, indent=2, ensure_ascii=False))
        if kind == "phase" and data in ("ERROR", "ACQUIRING"):
            self.feedback.setText("异常，需复位" if data == "ERROR" else "采集中")
            self.matrix.setText("当前任务无有效回执")
        super().display(kind, data)
        if kind == "views":
            views = data[0]
            self.feedback.setText("等待机器人回执" if self.active == "引导" else
                                  ("OK" if all(v.ok for v in views) else "NG"))
            if self.active == "引导":
                for i, view in enumerate(views):
                    self.details[i].setText(f"#{view.part}  {view.camera}  " +
                                            ("定位视角" if not i else "辅助视角"))
        if kind in ("status", "fatal"):
            for widget in (self.mode, self.custom, self.manage):
                widget.setEnabled(self.buttons[1].isEnabled())
            self.summary.setText(self.status.text()+"      "+self.stats.text())
            if kind == "status" and not data[0]:
                self.monitor.setText("PLC 离线，寄存器值无效")


class Main(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("IVSI 05   ·   工业视觉自动检测工作站")
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1120, screen.width()-40), min(880, screen.height()-80))
        layout = QVBoxLayout(self)
        c = self.console = Console()
        layout.addWidget(c.summary)
        row = QHBoxLayout()
        for widget in (c.mode, c.current_case, c.feedback):
            row.addWidget(widget)
        layout.addLayout(row)
        self.tabs = tabs = QTabWidget()
        layout.addWidget(tabs)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(c)
        tabs.addTab(scroll, "实时检测")

        def page(title, *widgets):
            container = QWidget()
            box = QVBoxLayout(container)
            for widget in widgets:
                box.addWidget(widget)
            box.addStretch()
            tabs.addTab(container, title)

        page("相机与配方", c.devices, c.manage, c.recipe_text)
        page("PLC 与机器人", QLabel(f"{PROTOCOL}  ·  127.0.0.1:{PLC_PORT}       机器人 TCP  ·  {ROBOT_PORT}"),
             c.monitor, c.trace, c.matrix)
        self.records = Records(c)
        self.records.search.setPlaceholderText("编号、产品、日期、故障或案例（测量 / 缺陷 / 引导）")
        self.records.setWindowFlags(Qt.WindowType.Widget)
        tabs.addTab(self.records, "历史与质量统计")
        tabs.currentChanged.connect(self.refresh)
        tabs.addTab(c.logbook, "报警与日志")
        page("系统参数", QLabel(f"通信周期 {POLL_MS} ms    超时 {TIMEOUT_MS} ms\n数据目录 {DATA}\n"
                             "通信参数与启动配方在 stage5.py 顶部设置，重启生效。"),
             QLabel("自定义批次数量（按当前案例运行）"), c.size_box, c.custom)
        self.setStyleSheet("""
            QWidget {font-size: 14px;}
            QTabBar::tab {padding: 10px 14px;}
            QTabBar::tab:selected {background: #17635e; color: white;}
            QPushButton,QComboBox,QSpinBox {padding: 5px 8px;}
            QPlainTextEdit {font-family: Consolas, 'Microsoft YaHei';}
        """)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.console.preview_width = max(146, min(245, int((self.height()-440)/1.5)))

    def refresh(self, index):
        if self.tabs.widget(index) == self.records:
            self.records.query()

    def closeEvent(self, event):
        self.console.close()
        super().closeEvent(event)


def main():
    app = QApplication([])
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=DATA/"stage5.log", encoding="utf-8", level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s")
        window = Main()
        window.show()
        app.exec()
    except (OSError, sqlite3.Error) as exc:
        QMessageBox.critical(None, "E501 存储初始化失败", str(exc))


if __name__ == "__main__":
    main()

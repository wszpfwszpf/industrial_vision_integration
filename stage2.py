"""PyCharm 直接运行。两个协议分别在本机测试。"""
PROTOCOL = "Modbus TCP"  # 可改为 "TCP"
PORTS = {"Modbus TCP": 15020, "TCP": 15021}
BATCH_SIZE = 10
POLL_MS = 50
DETECTION_MS = 250
TIMEOUT_MS = 1500
OUTAGE_MS = 2000

import asyncio
import logging
import threading
from pathlib import Path
from queue import Queue

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QWidget, QGridLayout, QLabel, QPushButton, QPlainTextEdit

from communication.links import JsonLink, ModbusLink
from communication.session import run


class Panel(QWidget):
    update_received = Signal(str, object)

    def __init__(self, batch=BATCH_SIZE, title=None, queue_size=0):
        super().__init__()
        self.setWindowTitle(title or f"IVSI 02   /   虚拟 PLC     {PROTOCOL} · 127.0.0.1:{PORTS[PROTOCOL]}")
        self.resize(700, 420)
        layout = QGridLayout(self)
        self.status = QLabel("连接中")
        self.stats = QLabel()
        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setMaximumBlockCount(500)
        layout.addWidget(self.status, 0, 0, 1, 3)
        layout.addWidget(self.stats, 1, 0, 1, 3)
        layout.addWidget(self.history, 4, 0, 1, 3)
        self.commands = Queue(queue_size)
        self.stop = threading.Event()
        self.buttons = {}
        for i, (title, cmd) in enumerate([
            ("单次任务", 1), (f"连续 {batch} 次", batch), ("停止派发", "stop"),
            ("模拟断线", "cut"), ("冻结心跳", "freeze"), ("故障复位", "reset")
        ]):
            button = QPushButton(title)
            button.setEnabled(False)
            button.clicked.connect(lambda checked=False, value=cmd: self.submit(value))
            self.buttons[cmd] = button
            layout.addWidget(button, 2 + i // 3, i % 3)
        self.update_received.connect(self.display)
        self.worker = threading.Thread(target=self.work, daemon=True)
        self.worker.start()

    def submit(self, value):
        from queue import Full
        try:
            self.commands.put_nowait(value)
        except Full:
            self.history.appendPlainText("命令队列已满，操作未提交")

    def work(self):
        link = ModbusLink() if PROTOCOL == "Modbus TCP" else JsonLink()
        try:
            asyncio.run(run(link, PORTS[PROTOCOL], self.commands, self.stop,
                            self.update_received.emit, POLL_MS/1000, DETECTION_MS/1000,
                            TIMEOUT_MS/1000, OUTAGE_MS/1000))
        except Exception as exc:
            logging.exception("通信线程退出")
            self.update_received.emit("fatal", f"通信启动或运行失败，请检查端口及日志 · {exc}")

    def display(self, kind, data):
        if kind != "status":
            logging.info(data)
            self.history.appendPlainText(data)
            if kind == "fatal":
                self.status.setText("已停止")
                for button in self.buttons.values():
                    button.setEnabled(False)
            return
        online, phase, task, count, ng, beat, left = data
        self.status.setText(f"{'在线' if online else '离线'}   |   {phase}   |   Task ID {task}   |   心跳 {beat}")
        self.stats.setText(f"完成 {count}      OK {count-ng}      NG {ng}      待派发 {left}")
        for cmd, button in self.buttons.items():
            if isinstance(cmd, int):
                enabled = phase == "就绪" and not left
            elif cmd == "reset":
                enabled = phase == "待复位"
            elif cmd == "stop":
                enabled = left > 0
            else:
                enabled = phase != "待复位"
            button.setEnabled(online and enabled)

    def closeEvent(self, event):
        self.stop.set()
        self.worker.join(timeout=3)
        super().closeEvent(event)


if __name__ == "__main__":
    output = Path(__file__).resolve().parent / "outputs"
    output.mkdir(exist_ok=True)
    logging.basicConfig(filename=output / "stage2.log", encoding="utf-8",
                        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    app = QApplication([])
    panel = Panel()
    panel.show()
    app.exec()

"""四相机工作站 · 直接运行本文件。"""
PROTOCOL = "Modbus TCP"
PORT = 15030
BATCH_SIZE = 10
POLL_MS = 40
TIMEOUT_MS = 1800
FRAME_CAPACITY = 4
# CAM-1 至 CAM-4，各自为 (曝光 µs, 增益 dB)
CAMERAS = [(10000, 0), (9500, 0), (10500, 0), (9000, 1)]
MM_PER_PIXEL = 0.05
NOMINAL_MM = 12.0
TOLERANCE_MM = 0.2
DARK_LIMIT_PX = 60

import asyncio
import logging
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from communication.links import JsonLink, ModbusLink
from communication.session import run
from controller.station import Station
from stage2 import Panel

OUTPUT = Path(__file__).resolve().parent / "outputs"


class Workstation(Panel):
    def __init__(self, batch=BATCH_SIZE):
        super().__init__(batch, f"IVSI 03   /   四相机自动分拣   ·   {PROTOCOL}", 8)
        self.resize(860, 760)
        grid = self.layout()
        grid.removeWidget(self.history)
        self.phase = QLabel("INITIALIZING")
        grid.addWidget(self.phase, 4, 2)
        for col, (cmd, title) in enumerate([("missing", "缺图测试"), ("overflow", "队列满测试")]):
            button = QPushButton(title)
            button.setEnabled(False)
            button.clicked.connect(lambda checked=False, key=cmd: self.submit(key))
            self.buttons[cmd] = button
            grid.addWidget(button, 4, col)
        self.images, self.details = [], []
        for i in range(4):
            image = QLabel("等待采集")
            image.setAlignment(Qt.AlignmentFlag.AlignCenter)
            image.setStyleSheet("background:#192934;color:white")
            detail = QLabel(f"CAM-{i+1}")
            row, col = 5 + 2*(i//2), i%2
            grid.addWidget(image, row, col)
            grid.addWidget(detail, row+1, col)
            self.images.append(image)
            self.details.append(detail)
        grid.addWidget(self.history, 5, 2, 4, 1)
        self.history.setMinimumWidth(285)

    def work(self):
        station = None
        try:
            link = {"TCP": JsonLink, "Modbus TCP": ModbusLink}[PROTOCOL]()
            limits = (MM_PER_PIXEL, NOMINAL_MM, TOLERANCE_MM, DARK_LIMIT_PX)
            station = Station(OUTPUT/"stage3", CAMERAS, limits,
                              self.update_received.emit, FRAME_CAPACITY)
            asyncio.run(run(link, PORT, self.commands, self.stop, self.update_received.emit,
                            period=POLL_MS/1000, timeout=TIMEOUT_MS/1000, station=station))
        except Exception as exc:
            logging.exception("工作站停止")
            self.update_received.emit("fatal", str(exc))
        finally:
            if station:
                station.close()

    def display(self, kind, data):
        if kind == "phase":
            self.phase.setText(data)
            if data in ("ERROR", "ACQUIRING"):
                for i, image in enumerate(self.images):
                    image.setText("故障" if data == "ERROR" else "采集中")
                    self.details[i].setText(f"CAM-{i+1}")
            return
        if kind == "views":
            views, capture, process = data
            for i, v in enumerate(views):
                raw = v.image.tobytes()
                img = QImage(raw, *v.image.size, v.image.width*3, QImage.Format.Format_RGB888)
                self.images[i].setPixmap(QPixmap.fromImage(img).scaledToWidth(getattr(self, "preview_width", 245)))
                self.details[i].setText(f"#{v.part} {v.camera}  {v.diameter:.2f} mm  暗点 {v.dark}  "
                                        + ("OK" if v.ok else "NG"))
            super().display("log", f"#{views[0].part} 采集 {capture:.1f} ms · 检测 {process:.1f} ms")
            return
        super().display(kind, data)
        if kind == "status":
            for key in ("missing", "overflow"):
                self.buttons[key].setEnabled(self.buttons[1].isEnabled())


if __name__ == "__main__":
    OUTPUT.mkdir(exist_ok=True)
    logging.basicConfig(filename=OUTPUT/"stage3.log", encoding="utf-8",
                        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    app = QApplication([])
    window = Workstation()
    window.show()
    app.exec()

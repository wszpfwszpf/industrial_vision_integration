import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QGridLayout,
                               QLabel, QPushButton, QSpinBox, QWidget)

from devices.camera_base import CameraError, Mode, State


class CameraPanel(QWidget):
    def __init__(self, camera, exposure, gain):
        super().__init__()
        self.camera = camera
        self.setWindowTitle(f"IVSI   /   01   模拟采集     {camera.camera_id}")
        grid = QGridLayout(self)
        grid.setSpacing(10)
        self.preview = QLabel("等待采集")
        self.preview.setFixedSize(640, 400)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background:#152432;color:white")
        grid.addWidget(self.preview, 0, 0, 10, 1)
        self.status, self.meta, self.notice = QLabel(), QLabel(), QLabel()
        self.notice.setWordWrap(True)
        self.notice.setMaximumWidth(840)
        self.mode = QComboBox()
        self.mode.addItems([m.value for m in Mode])
        self.exposure = QSpinBox()
        self.exposure.setRange(10, 100000)
        self.exposure.setSuffix(" µs  曝光")
        self.exposure.setValue(exposure)
        self.gain = QDoubleSpinBox()
        self.gain.setRange(0, 24)
        self.gain.setSuffix(" dB  增益")
        self.gain.setValue(gain)
        self.link, self.run = QPushButton(), QPushButton()
        self.soft = QPushButton("软件触发一次")
        self.line = QPushButton("模拟硬件脉冲 ↑")
        self.timeout = QPushButton("模拟超时")
        self.loss = QPushButton("模拟断线")
        controls = [self.status, self.link, self.mode, self.exposure, self.gain,
                    self.run, self.soft, self.line, self.timeout, self.loss]
        for row, widget in enumerate(controls):
            grid.addWidget(widget, row, 1)
        grid.addWidget(self.meta, 10, 0, 1, 2)
        grid.addWidget(self.notice, 11, 0, 1, 2)
        for button, action in [(self.link, self.toggle_link), (self.run, self.toggle_run),
                               (self.soft, camera.trigger), (self.line, self.pulse),
                               (self.loss, camera.simulate_disconnect),
                               (self.timeout, camera.simulate_timeout)]:
            button.clicked.connect(lambda checked=False, fn=action: self.execute(fn))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(5)
        self.refresh("请连接相机，选择模式后启动")

    def toggle_link(self):
        if self.camera.state in (State.OFF, State.ERROR):
            self.camera.connect()
        else:
            self.camera.disconnect()

    def toggle_run(self):
        if self.camera.state == State.READY:
            self.camera.configure(self.exposure.value(), self.gain.value())
            self.camera.start(Mode(self.mode.currentText()))
            self.preview.setText("等待新帧")
            self.meta.clear()
        else:
            self.camera.stop()

    def pulse(self):
        self.camera.set_line(True)
        self.camera.set_line(False)

    def execute(self, action):
        try:
            action()
            msg = "已注入超时，触发模式需再触发一次" if self.camera.drop else "操作成功"
            self.refresh(msg)
        except CameraError as exc:
            self.refresh(str(exc), True)

    def refresh(self, message, error=False):
        c = self.camera
        online = c.state not in (State.OFF, State.ERROR)
        active = c.state in (State.RUNNING, State.ARMED)
        self.status.setText(f"{c.camera_id}   ·   {c.state.value}")
        self.link.setText("断开" if online else "连接")
        self.run.setText("停止" if active else "启动")
        self.run.setEnabled(online)
        for widget in (self.mode, self.exposure, self.gain):
            widget.setEnabled(not active)
        self.soft.setEnabled(active and c.mode == Mode.SOFTWARE)
        self.line.setEnabled(active and c.mode == Mode.HARDWARE)
        self.timeout.setEnabled(active and not c.drop)
        self.loss.setEnabled(online)
        if not online:
            self.preview.setText(c.state.value)
            self.meta.clear()
        self.notice.setStyleSheet("color:#dc6241" if error else "")
        self.notice.setText(message)
        logging.log(logging.ERROR if error else logging.INFO,
                    "%s %s %s %s", c.camera_id, c.state.value, c.mode.value, message)

    def tick(self):
        try:
            frame = self.camera.poll()
        except CameraError as exc:
            self.refresh(str(exc), True)
            return
        if frame is None:
            return
        w, h = frame.image.size
        data = frame.image.tobytes()
        img = QImage(data, w, h, w * 3, QImage.Format.Format_RGB888)
        self.preview.setPixmap(QPixmap.fromImage(img).scaled(
            self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio))
        stamp = frame.timestamp.astimezone().strftime("%H:%M:%S.%f")[:-3]
        self.meta.setText(f"帧 {frame.number}   ·   {stamp}   ·   {frame.elapsed_ms:.1f} ms"
                          f"   ·   {w} × {h} px   ·   {frame.source}")

    def closeEvent(self, event):
        self.timer.stop()
        self.camera.disconnect()
        super().closeEvent(event)

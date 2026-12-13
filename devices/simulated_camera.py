from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from PIL import Image, ImageDraw, ImageEnhance

from .camera_base import CameraError, Frame, Mode, State


def demo_images(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(12):
        path = folder / f"ring_{i:02}.png"
        if path.exists():
            continue
        image = Image.new("RGB", (640, 400), "#243340")
        draw = ImageDraw.Draw(image)
        x = 188 + 24 * i
        for radius, color in [(120, "#b4c4cc"), (55, "#243340")]:
            draw.ellipse((x-radius, 200-radius, x+radius, 200+radius), color)
        image.save(path)


class SimulatedCamera:
    def __init__(self, camera_id, folder, fps, timeout_ms, clock=monotonic):
        if not 0 < fps <= 120 or not 0 < timeout_ms <= 60000:
            raise ValueError("帧率范围 (0,120]，超时范围 (0,60000] ms")
        self.camera_id = camera_id
        self.folder = Path(folder)
        self.period = 1 / fps
        self.timeout = timeout_ms / 1000
        self.clock = clock
        self.state = State.OFF
        self.mode = Mode.FREE
        self.number = 0
        self.exposure_us, self.gain_db = 10000, 0
        self._clear()

    def _clear(self):
        self.pending = None
        self.high = self.drop = False

    def connect(self):
        if self.state not in (State.OFF, State.ERROR):
            raise CameraError("设备已连接")
        try:
            self.files = sorted(p for p in self.folder.iterdir()
                                if p.is_file() and p.suffix.lower() in
                                {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"})
        except OSError as exc:
            self._fail(str(exc))
        if not self.files:
            self._fail(f"没有可读图片文件名，请检查目录 {self.folder}")
        self._clear()
        self.state = State.READY

    def _fail(self, message):
        self._clear()
        self.state = State.ERROR
        raise CameraError(message)

    def disconnect(self):
        self._clear()
        self.state = State.OFF

    def configure(self, exposure_us, gain_db):
        if self.state != State.READY:
            raise CameraError("请先连接并停止采集")
        if not 10 <= exposure_us <= 100000 or not 0 <= gain_db <= 24:
            raise CameraError("曝光或增益超出范围")
        self.exposure_us, self.gain_db = exposure_us, gain_db

    def start(self, mode):
        if self.state != State.READY or not isinstance(mode, Mode):
            raise CameraError("设备未就绪或模式无效")
        self.mode = mode
        self.due = self.clock()
        self.state = State.RUNNING if mode == Mode.FREE else State.ARMED

    def stop(self):
        self._clear()
        if self.state in (State.RUNNING, State.ARMED):
            self.state = State.READY

    def _request(self, mode):
        if self.state != State.ARMED or self.mode != mode:
            raise CameraError("当前模式不接受该触发")
        if self.pending is not None:
            raise CameraError("上一帧尚未完成")
        self.pending = self.clock()

    def trigger(self):
        self._request(Mode.SOFTWARE)

    def set_line(self, high):
        if high and not self.high:
            self._request(Mode.HARDWARE)
        self.high = high

    def simulate_disconnect(self):
        self.disconnect()
        raise CameraError("模拟断线，请重新连接并启动")

    def simulate_timeout(self):
        if self.state not in (State.RUNNING, State.ARMED):
            raise CameraError("请先启动")
        self.drop = True

    def poll(self):
        now = self.clock()
        if self.state == State.RUNNING and self.pending is None and now >= self.due:
            self.pending = now
            self.due = now + self.period
        if self.pending is None:
            return None
        elapsed = now - self.pending
        if elapsed >= self.timeout:
            self._fail("采集超时，请重新连接并启动")
        if self.drop or elapsed < self.exposure_us / 1e6:
            return None
        path = self.files[self.number % len(self.files)]
        try:
            with Image.open(path) as src:
                image = src.convert("RGB")
            scale = self.exposure_us / 10000 * 10 ** (self.gain_db / 20)
            image = ImageEnhance.Brightness(image).enhance(scale)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            self._fail(f"读图失败 {path.name} · {exc}")
        elapsed = self.clock() - self.pending
        if elapsed >= self.timeout:
            self._fail("读图超时，请重新连接")
        self.pending = None
        self.number += 1
        return Frame(self.camera_id, self.number, datetime.now(timezone.utc),
                     self.mode, image, path.name, elapsed * 1000)

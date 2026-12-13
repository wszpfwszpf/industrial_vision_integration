from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Protocol

from PIL import Image


class Mode(Enum):
    FREE = "连续采集"
    SOFTWARE = "软件触发"
    HARDWARE = "硬件触发"


class State(Enum):
    OFF = "未连接"
    READY = "就绪"
    RUNNING = "连续采集中"
    ARMED = "等待触发"
    ERROR = "故障"


class CameraError(RuntimeError):
    pass


@dataclass(frozen=True)
class Frame:
    camera_id: str
    number: int
    timestamp: datetime
    mode: Mode
    image: Image.Image
    source: str
    elapsed_ms: float
    workpiece_id: str | None = None


class Camera(Protocol):
    """真实 SDK 适配器也应实现此协议。poll 非阻塞，未到帧时返回 None。"""
    camera_id: str
    state: State
    mode: Mode
    exposure_us: int
    gain_db: float

    def connect(self) -> None: ...
    def disconnect(self) -> None: ...
    def configure(self, exposure_us: int, gain_db: float) -> None: ...
    def start(self, mode: Mode) -> None: ...
    def stop(self) -> None: ...
    def trigger(self) -> None: ...
    def set_line(self, high: bool) -> None: ...
    def poll(self) -> Frame | None: ...

import json
import logging
import sqlite3
from datetime import datetime
from threading import Lock
from time import monotonic
from uuid import uuid4

from algorithms.ring import inspect
from controller.station import Station
from devices.camera_base import Mode, State
from storage.history import History


def diagnose(reason):
    if reason.startswith("E"):
        return reason
    for hint, code in [("缺图", "E103"), ("队列", "E104"), ("模拟断线", "E101"),
                       ("采集超时", "E102"), ("通信", "E201"), ("心跳", "E202"),
                       ("握手", "E203"), ("编号", "E204"), ("错配", "E204"),
                       ("视觉端故障", "E204"), ("关闭", "E601")]:
        if hint in reason:
            return f"{code} {reason}"
    return reason if reason.startswith("E") else f"E301 {reason}"


class TraceStation(Station):
    injections = Station.injections + ("camera", "timeout", "algorithm", "database", "duplicate")

    def __init__(self, root, recipe, report):
        self.archive = History(root)
        self.session = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8]
        self.pending = self.simulation = None
        self.devices_lock = Lock()
        self.register(recipe)
        super().__init__(root/"demo", self.recipe["cameras"], self.parameters(), report)
        self.report("recipe", self.recipe)

    def register(self, recipe):
        try:
            self.recipe = json.loads(self.archive.register(recipe))
        except sqlite3.Error as exc:
            raise ValueError(f"E501 数据库异常 {exc}") from exc

    def parameters(self):
        return tuple(self.recipe[k] for k in
                     ("mm_per_px", "nominal_mm", "tolerance_mm", "dark_limit", "roi"))

    def configure(self):
        with self.devices_lock:
            for cam, (exposure, gain) in zip(self.cameras, self.recipe["cameras"]):
                cam.stop()
                if cam.state in (State.ERROR, State.OFF):
                    cam.connect()
                cam.configure(exposure, gain)
                cam.start(Mode.SOFTWARE)

    def apply_recipe(self, recipe):
        self.register(recipe)
        self.limits = self.parameters()
        self.configure()
        self.report("recipe", self.recipe)

    def capture(self, number, fault):
        with self.devices_lock:
            return super().capture(number, fault)

    def inspect_view(self, frame, *params):
        if self.simulation == "algorithm":
            raise ValueError("模拟算法异常")
        return inspect(frame, *params)

    def step(self, request, now):
        number, trigger, _, reset, _ = request
        if reset and self.state == "Error":
            self.register(self.recipe)
            self.configure()
        if self.state == "Ready" and trigger and not reset:
            self.pending = f"{self.session}-{number:05d}"
            self.started = now
            self.simulation = self.inject
            if self.simulation == "duplicate":
                raise ValueError("重复触发编号，拒绝执行")
        super().step(request, now)

    def commit(self, number, ok):
        if (self.current != number or not self.pending or self.state != "Done"
                or bool(ok) != all(v.ok for v in self.result[0])):
            raise ValueError("分拣结果错配")
        self.archive.save(self.pending, self.recipe, (monotonic()-self.started)*1000,
                          self.result, simulate=self.simulation == "database")
        self.pending = None

    def abort(self, reason=""):
        error = diagnose(reason)
        self.report("log", error)
        part = self.pending or f"{self.session}-event-{uuid4().hex[:8]}"
        elapsed = (monotonic()-self.started)*1000 if self.pending else 0
        self.pending = None
        super().abort(reason)
        try:
            self.archive.save(part, self.recipe, elapsed, error=error)
        except (ValueError, OSError):
            logging.exception("E501 故障记录写入失败 %s %s", part, error)
            self.report("log", f"E501 未入库，请检查日志 · {part} {error}")

    def close(self):
        try:
            if self.pending:
                self.abort("窗口关闭，取消在检任务")
            super().close()
        finally:
            self.archive.db.close()

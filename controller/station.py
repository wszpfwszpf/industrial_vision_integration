from dataclasses import replace
from queue import Queue, Full, Empty
from threading import Thread
from time import monotonic, sleep

from PIL import Image, ImageDraw

from algorithms.ring import inspect
from devices.camera_base import Mode
from devices.simulated_camera import SimulatedCamera
from devices.virtual_plc import Vision


def samples(root, index):
    folder = root / f"CAM-{index}"
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(1, 11):
        image = Image.new("RGB", (400, 300), "#233345")
        draw = ImageDraw.Draw(image)
        x, y = 175 + index*10, 150
        radius = 110 if n in (5, 10) else 120
        for r, color in [(radius, "#bdcbd4"), (54, "#233345")]:
            draw.ellipse((x-r, y-r, x+r, y+r), color)
        if (n, index) in {(3, 2), (8, 4)}:
            draw.line((x+70, y-20, x+93, y+20), "#111111", width=7)
        image.save(folder / f"{n:02}.png")
    return folder


class Station(Vision):
    """Communication loop owns handshake. Worker owns all camera operations."""
    injections = ("missing", "overflow")

    def __init__(self, root, settings, limits, report, capacity=4):
        super().__init__(0)
        if len(settings) != 4 or capacity < 4:
            raise ValueError("需要四路参数和至少四个帧缓存位")
        self.report, self.limits = report, limits
        self.jobs, self.batches, self.results = Queue(1), Queue(1), Queue(1)
        self.capacity = capacity
        self.cameras = []
        self.inject = None
        self.generation = 0
        self.result = None
        self.phase("INITIALIZING")
        for i, (exposure, gain) in enumerate(settings, 1):
            cam = SimulatedCamera(f"CAM-{i}", samples(root, i), 10, 800)
            cam.connect()
            cam.configure(exposure, gain)
            cam.start(Mode.SOFTWARE)
            self.cameras.append(cam)
        self.worker = Thread(target=self.loop, daemon=True)
        self.processor = Thread(target=self.process_loop, daemon=True)
        self.processor.start()
        self.worker.start()

    def phase(self, name):
        self.report("phase", name)

    def close(self):
        self.jobs.put(None)
        self.worker.join()
        self.batches.put(None)
        self.processor.join()
        for cam in self.cameras:
            cam.disconnect()
        self.phase("STOPPED")

    def loop(self):
        while True:
            job = self.jobs.get()
            if job is None:
                return
            generation, number, fault = job
            try:
                batch, elapsed = self.capture(number, fault)
                self.batches.put_nowait((generation, number, batch, elapsed))
            except Full:
                self.publish(generation, number, "检测队列满")
            except Exception as exc:
                self.publish(generation, number, str(exc) or type(exc).__name__)

    def publish(self, generation, number, answer):
        if generation != self.generation:
            return
        try:
            self.results.put_nowait((generation, number, answer))
        except Full:
            # Never overwrite an unconsumed result with a pass decision.
            try:
                self.results.get_nowait()
            except Empty:
                pass
            self.results.put_nowait((generation, number, "结果队列满"))

    def process_loop(self):
        while True:
            job = self.batches.get()
            if job is None:
                return
            generation, number, batch, elapsed = job
            if generation != self.generation:
                continue
            self.phase("PROCESSING")
            start = monotonic()
            try:
                views = [self.inspect_view(f, *self.limits) for f in sorted(batch, key=lambda f: f.camera_id)]
                answer = views, elapsed, (monotonic()-start)*1000
            except Exception as exc:
                answer = str(exc) or type(exc).__name__
            self.publish(generation, number, answer)

    inspect_view = staticmethod(inspect)

    def capture(self, number, fault):
        start = monotonic()
        frames = Queue(self.capacity)
        for cam in self.cameras:
            cam.stop()
            cam.start(Mode.SOFTWARE)
            # Select the same simulated part on all views, including after abort.
            cam.number = number - 1
            cam.trigger()
            if cam.camera_id == "CAM-1":
                if fault == "timeout":
                    cam.simulate_timeout()
                elif fault == "camera":
                    cam.simulate_disconnect()
        pending = list(self.cameras)
        while pending:
            for cam in pending.copy():
                frame = cam.poll()
                if frame:
                    pending.remove(cam)
                    if fault == "missing" and cam.camera_id == "CAM-3":
                        continue
                    frames.put_nowait(replace(frame, workpiece_id=str(number)))
            if pending:
                sleep(.002)
        acquired = monotonic()
        if fault == "overflow":
            try:
                for _ in range(self.capacity):
                    frames.put_nowait(None)
            except Full:
                raise ValueError("帧队列满，停止派发") from None
        if frames.qsize() != 4:
            raise ValueError("CAM-3 缺图，禁止放行")
        batch = [frames.get_nowait() for _ in range(4)]
        if ({f.camera_id for f in batch} != {c.camera_id for c in self.cameras}
                or any(f.workpiece_id != str(number) or f.number != number for f in batch)):
            raise ValueError("相机或工件编号错配")
        return batch, (acquired-start)*1000

    def reply(self, heartbeat):
        words = super().reply(heartbeat)
        if self.state == "Done":
            ok = all(v.ok for v in self.result[0])
            words[3:5] = [int(ok), int(not ok)]
        return words

    def abort(self, reason=""):
        self.generation += 1
        self.inject = self.result = None
        self.phase("ERROR")

    def step(self, request, now):
        number, trigger, ack, reset, _ = request
        try:
            generation, task, payload = self.results.get_nowait()
        except Empty:
            pass
        else:
            if generation == self.generation and not reset:
                if task != self.current or isinstance(payload, str):
                    raise ValueError(f"#{task} {payload if isinstance(payload, str) else '编号错配'}")
                self.result = payload
        if reset:
            self.result = None
            super().step(request, now)
            self.phase("READY")
        elif self.state == "Busy":
            if number != self.current:
                raise ValueError("在检工件编号变化")
            if self.result and not trigger:
                self.state = "Done"
                self.phase("WAIT_ACK")
                self.report("views", self.result)
        else:
            previous = self.state
            super().step(request, now)
            if previous == "Ready" and self.state == "Busy":
                self.result = None
                self.started = now
                self.phase("ACQUIRING")
                try:
                    self.jobs.put_nowait((self.generation, number, self.inject))
                except Full:
                    raise ValueError("任务队列满") from None
                self.inject = None
            elif previous == "Done" and ack and self.state == "Ready":
                self.report("log", f"#{number} 接单至收到 ACK {(now-self.started)*1000:.1f} ms")
                self.result = None
                self.phase("READY")

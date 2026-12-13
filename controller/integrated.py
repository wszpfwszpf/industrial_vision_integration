from dataclasses import replace

from algorithms.guidance import observations, locate
from controller.trace_station import TraceStation
from devices.virtual_robot import VirtualRobot

CASES = ("测量", "缺陷", "引导")


class Integrated(TraceStation):
    injections = TraceStation.injections + ("robot", "marker")

    def __init__(self, root, recipe, report):
        self.case = CASES[0]
        self.robot = VirtualRobot()
        super().__init__(root, recipe, report)

    def select(self, case):
        if case in CASES:
            self.case = case
        self.report("case", self.case)

    def monitor(self, request, reply):
        self.report("registers", (request, reply, [c.state.value for c in self.cameras]))

    def inspect_view(self, frame, *params):
        view = super().inspect_view(frame, *params)
        info = {"case": self.case}
        if self.case == "测量":
            ok = abs(view.diameter-params[1]) <= params[2]
        elif self.case == "缺陷":
            ok = view.dark < params[3]
        else:
            ok = True
            if frame.camera_id == "CAM-1":
                depth = observations(view.image, frame.number, self.simulation == "marker")
                info["base_target_mm"] = locate(view.image, depth)
        return replace(view, ok=ok, metadata=info)

    async def guide(self):
        if self.case != "引导":
            return
        info = self.result[0][0].metadata
        matrix = info["base_target_mm"]
        await self.robot.send(self.pending, matrix, self.simulation == "robot")
        info["feedback"] = ["ACK", "DONE"]
        self.report("pose", (self.current, matrix))
        self.report("log", f"#{self.current} 虚拟机器人 ACK → DONE")

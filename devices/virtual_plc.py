"""One outstanding job. IDs never wrap during a session."""


class VirtualPLC:
    def __init__(self):
        self.number = self.remaining = self.completed = self.ng = 0
        self.reset = 1
        self.trigger = self.ack = 0
        self.phase = "同步"

    def abort(self):
        self.remaining = self.trigger = self.ack = 0
        self.phase = "待复位"
        self.reset = 0

    def request(self, beat):
        return [self.number, self.trigger, self.ack, self.reset, beat]

    def step(self, reply, log, commit=None):
        ready, busy, done, ok, ng, error, result_id, _ = reply
        if self.phase == "待复位":
            return
        if error:
            raise ValueError("视觉端故障")
        if self.reset:
            if ready and not any(reply[1:7]):
                self.reset = 0
                self.phase = "就绪"
            return
        if done:
            if (result_id != self.number or ok + ng != 1 or busy or ready
                    or self.phase not in ("检测中", "确认")):
                raise ValueError("结果错配或握手顺序错误")
            if not self.ack:
                if commit:
                    commit(result_id, ok)
                self.completed += 1
                self.ng += ng
                self.ack = 1
                self.phase = "确认"
                log(f"#{result_id} Done → {'NG' if ng else 'OK'} → ACK")
        elif self.ack:
            if ready:
                self.ack = 0
                self.phase = "就绪"
        elif self.trigger and busy:
            if result_id != self.number:
                raise ValueError("Busy 编号错误")
            self.trigger = 0
            self.phase = "检测中"
            log(f"#{self.number} Busy")
        elif self.phase == "就绪" and self.remaining and ready:
            if self.number >= 65535:
                raise ValueError("编号用尽，请重启")
            self.number += 1
            self.remaining -= 1
            self.trigger = 1
            self.phase = "已触发"
            log(f"#{self.number} Trigger")


class Vision:
    def __init__(self, delay):
        self.delay = delay
        self.last = self.current = 0
        self.state = "Ready"

    def reply(self, heartbeat):
        done = int(self.state == "Done")
        ng = int(done and self.current % 5 == 0)
        return [int(self.state == "Ready"), int(self.state == "Busy"), done,
                done - ng, ng, int(self.state == "Error"), self.current, heartbeat]

    def step(self, request, now):
        number, trigger, ack, reset, _ = request
        if reset:
            self.current = 0
            self.state = "Ready"
        elif self.state == "Ready" and trigger:
            if number <= self.last or ack:
                self.state = "Error"
                return
            self.current = self.last = number
            self.state = "Busy"
            self.deadline = now + self.delay
        elif self.current and number != self.current:
            self.state = "Error"
        elif self.state == "Busy" and not trigger and now >= self.deadline:
            self.state = "Done"
        elif self.state == "Done" and ack:
            self.current = 0
            self.state = "Ready"

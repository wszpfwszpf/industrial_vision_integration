import asyncio
from queue import Empty
from time import monotonic

from devices.virtual_plc import VirtualPLC, Vision


async def run(link, port, commands, stop, report, period=.05, delay=.25,
              timeout=1.5, outage=2, station=None):
    plc, vision = VirtualPLC(), station or Vision(delay)
    beat = blocked = 0
    previous = None
    last_change = phase_since = monotonic()
    online = frozen = False

    def log(message):
        report("log", message)

    def fault(reason):
        plc.abort()
        if station:
            station.abort(reason)
        vision.state = "Error"
        log(f"报警 · {reason}，取消剩余任务，需复位")

    await link.start(port)
    try:
        while not stop.is_set():
            now = monotonic()
            try:
                action = commands.get_nowait()
            except Empty:
                action = None
            if action == "cut" and online:
                link.disconnect()
                blocked = now + outage
                online = frozen = False
                fault("通信中断")
            elif action == "reset" and online and plc.phase == "待复位":
                plc.reset = 1
                plc.phase = "同步"
                frozen = False
                phase_since = last_change = now
                log("Reset")
            elif action == "freeze" and online:
                frozen = True
                log("冻结心跳")
            elif isinstance(action, tuple) and hasattr(station, "select"):
                if online and plc.phase == "就绪" and not plc.remaining:
                    station.select(*action)
                else:
                    log("当前任务未结束，案例未切换")
            elif isinstance(action, dict) and hasattr(station, "apply_recipe"):
                if online and plc.phase == "就绪" and not plc.remaining:
                    try:
                        station.apply_recipe(action)
                    except ValueError as exc:
                        fault(str(exc))
                else:
                    log("配方未切换，请等待就绪")
            elif isinstance(action, int) and online and plc.phase == "就绪" and not plc.remaining:
                plc.remaining = action
            elif station and action in station.injections and online and plc.phase == "就绪" and not plc.remaining:
                station.inject = action
                plc.remaining = 1
                log("异常测试 · " + action)
            elif action == "stop":
                plc.remaining = 0
                log("已停止派发，当前任务完成握手后结束")

            if now >= blocked:
                if not frozen:
                    beat = (beat + 1) % 65536
                request = plc.request(beat)
                link.plc(request)
                try:
                    received = await asyncio.wait_for(
                        link.exchange(vision.reply(beat)), timeout)
                    reply = link.plc(request)
                    if hasattr(station, "monitor"):
                        station.monitor(received, reply)
                    if not online:
                        online = True
                        last_change = monotonic()
                        log("通信已连接")
                    now = monotonic()
                    pair = received[4], reply[7]
                    if previous is None or (pair[0] != previous[0] and pair[1] != previous[1]):
                        previous, last_change = pair, now
                    if plc.phase != "待复位":
                        if now - last_change > timeout:
                            raise ValueError("心跳超时")
                        before = plc.phase
                        previous_state = vision.state
                        vision.step(received, now)
                        if previous_state == "Busy" and vision.state == "Done" and hasattr(station, "guide"):
                            await station.guide()
                        # Reset must reach the vision side before accepting Ready.
                        if plc.reset and reply[5]:
                            pass
                        else:
                            completed = plc.completed
                            plc.step(reply, log, getattr(station, "commit", None))
                            if station and plc.completed > completed:
                                if getattr(station, "case", "") == "引导":
                                    log(f"#{plc.number} 引导完成，PLC 已确认")
                                else:
                                    log(f"#{plc.number} 模拟分拣 · {'剔除' if reply[4] else '放行'}")
                        if before != plc.phase or plc.phase == "就绪":
                            phase_since = now
                        elif now - phase_since > timeout + delay:
                            raise ValueError("握手超时")
                except (OSError, asyncio.TimeoutError) as exc:
                    link.disconnect()
                    if online or plc.phase != "待复位":
                        fault(f"通信失败 {exc}")
                    online = frozen = False
                    blocked = monotonic() + outage
                except ValueError as exc:
                    fault(str(exc))
            report("status", (online, plc.phase, plc.number, plc.completed,
                              plc.ng, beat, plc.remaining))
            await asyncio.sleep(period)
    finally:
        await link.close()

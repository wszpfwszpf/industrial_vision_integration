import asyncio
from queue import Queue
from threading import Event
import socket

import pytest
from communication.links import ModbusLink, JsonLink
from communication.session import run
from controller.station import Station


@pytest.mark.parametrize("adapter", [ModbusLink, JsonLink])
def test_sorting(tmp_path, adapter):
    commands, stop = Queue(), Event()
    logs, results = [], {}
    actions = iter([10, "missing", "reset", "overflow", "reset", 1, "finish"])
    action = next(actions)

    def report(kind, data):
        nonlocal action
        if kind == "log":
            logs.append(data)
        elif kind == "views":
            views, acq, proc = data
            assert len({v.camera for v in views}) == 4
            assert len({v.part for v in views}) == 1
            assert acq > 0 and proc > 0
            results[int(views[0].part)] = [v.camera for v in views if not v.ok]
        elif kind == "status":
            online, phase, task, count, ng, beat, left = data
            if action == "reset" and phase == "待复位":
                commands.put(action)
            elif phase == "就绪" and not left and action != "reset":
                if action == "finish":
                    assert (task, count, ng) == (13, 11, 5)
                    stop.set()
                    return
                commands.put(action)
            else:
                return
            action = next(actions)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    station = Station(tmp_path, [(10000, 0)]*4, (.05, 12, .2, 60), report)

    async def check():
        await asyncio.wait_for(run(adapter(), port, commands, stop, report,
                                   period=.006, station=station), 10)
    try:
        asyncio.run(check())
    finally:
        station.close()
    assert results[3] == ["CAM-2"] and results[8] == ["CAM-4"]
    assert len(results[5]) == len(results[10]) == 4
    assert 11 not in results and 12 not in results
    assert sum(line.endswith("模拟分拣 · 放行") for line in logs) == 6
    assert sum(line.endswith("模拟分拣 · 剔除") for line in logs) == 5
    assert any("缺图" in line for line in logs)
    assert any("队列满" in line for line in logs)
    assert [int(line.split()[0][1:]) for line in logs if "模拟分拣" in line] == [
        *range(1, 11), 13]

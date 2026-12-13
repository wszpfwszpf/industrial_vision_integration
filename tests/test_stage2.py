import asyncio
import socket
from queue import Queue
from threading import Event

import pytest

from communication.links import JsonLink, ModbusLink
from communication.session import run
from devices.virtual_plc import VirtualPLC, Vision


@pytest.mark.parametrize("adapter", [JsonLink, ModbusLink])
def test_session(adapter):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    commands, stop = Queue(), Event()
    logs = []
    step = 0

    def report(kind, data):
        nonlocal step
        if kind == "log":
            logs.append(data)
            return
        online, phase, task, count, ng, beat, left = data
        if step == 0 and phase == "就绪":
            commands.put(10)
        elif step == 1 and count == 10 and phase == "就绪":
            assert (task, ng) == (10, 2)
            commands.put(3)
        elif step == 2 and phase == "检测中":
            commands.put("cut")
        elif step == 3 and online and phase == "待复位":
            assert not left and count == 10
            commands.put("reset")
        elif step == 4 and phase == "就绪":
            commands.put("freeze")
        elif step == 5 and phase == "待复位":
            commands.put("reset")
        elif step == 6 and phase == "就绪":
            commands.put(1)
        elif step == 7 and count == 11 and phase == "就绪":
            assert task == 12
            stop.set()
        else:
            return
        step += 1

    async def check():
        await asyncio.wait_for(run(adapter(), port, commands, stop, report,
                                   .005, .01, .5, .05), 8)
    asyncio.run(check())
    assert any("心跳超时" in line for line in logs)
    assert [line.split()[0] for line in logs if "Done" in line] == [
        f"#{i}" for i in [*range(1, 11), 12]]


def test_duplicate_and_mismatch():
    v = Vision(0)
    for trigger, ack in [(1, 0), (1, 0), (0, 0), (0, 1), (1, 0)]:
        v.step([1, trigger, ack, 0, 0], 1)
    assert v.state == "Error"
    p = VirtualPLC()
    p.reset = 0
    p.phase = "检测中"
    with pytest.raises(ValueError):
        p.step([0, 0, 1, 1, 0, 0, 99, 1], print)
    assert not p.completed

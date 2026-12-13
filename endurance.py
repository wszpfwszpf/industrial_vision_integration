"""PyCharm 可直接运行，独立的临时数据库，不影响上位机数据。"""
import asyncio
import json
from pathlib import Path
from queue import Queue
import socket
from tempfile import TemporaryDirectory
from threading import Event

from stage5 import DEFAULT_RECIPE, Integrated, operate


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def trial(root):
    commands, stop = Queue(), Event()
    recipe = json.loads(DEFAULT_RECIPE.read_text(encoding="utf-8-sig"))
    recipe["save"] = "NONE"
    actions = iter([400, ("缺陷",), 400, ("引导",), 200, "finish"])

    def report(kind, data):
        if kind == "log" and "报警" in data:
            print(data)
        if kind != "status":
            return
        if data[1] == "待复位":
            raise RuntimeError(data)
        if data[1] == "就绪" and data[-1] == 0:
            action = next(actions)
            print(f"已完成 {data[3]}，NG {data[4]}，下一操作 {action}", flush=True)
            if action == "finish":
                assert data[3:5] == (1000, 160)
                stop.set()
            else:
                commands.put(action)

    station = Integrated(root, recipe, report)
    try:
        asyncio.run(operate(station, commands, stop, report, free_port(), 0,
                            protocol="Modbus TCP", period=.002))
        rows = station.archive.rows()
        assert len(rows) == 1000 and station.robot.executions == 200
        assert [int(r[0][-5:]) for r in rows] == list(range(1000, 0, -1))
        print("通过，1000 条连续记录，机器人完成 200 次模拟执行。")
    finally:
        station.close()


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        trial(Path(root))

import asyncio
import json
from queue import Queue
from threading import Event

import numpy as np
from PIL import Image
import pytest

from algorithms.guidance import observations, locate
from devices.virtual_robot import VirtualRobot
from stage5 import DEFAULT_RECIPE, Integrated, operate


def test_geometry_and_missing_direction():
    image = Image.new("RGB", (400, 300), "white")
    depth = observations(image, 6)
    pose = np.array(locate(image, depth))
    assert np.allclose(pose[:3, 3], [300, 100, 114])
    assert np.allclose(pose[:3, 0], [0, -1, 0])
    assert np.isclose(np.linalg.det(pose[:3, :3]), 1)
    with pytest.raises(ValueError):
        locate(image, depth*0)


def test_robot_duplicate():
    async def check():
        robot = VirtualRobot()
        await robot.start(0)
        try:
            await robot.send("part", np.eye(4).tolist())
            with pytest.raises(ValueError, match="E701"):
                await robot.send("part", np.eye(4).tolist())
            assert robot.executions == 1
        finally:
            await robot.close()
    asyncio.run(check())


def test_cases_and_recovery(tmp_path):
    commands, stop = Queue(), Event()
    actions = iter([10, ("缺陷",), 10, ("引导",), "marker", "reset",
                    "robot", "reset", 1, "finish"])
    action = next(actions)
    logs = []

    def report(kind, data):
        nonlocal action
        if kind == "log":
            logs.append(data)
        if kind != "status":
            return
        if action == "reset":
            if data[1] != "待复位":
                return
        elif data[1] != "就绪" or data[-1]:
            return
        if action == "finish":
            assert data[2:5] == (23, 21, 4)
            stop.set()
            return
        commands.put(action)
        action = next(actions)

    station = Integrated(tmp_path, json.loads(DEFAULT_RECIPE.read_text()), report)

    async def check():
        await asyncio.wait_for(operate(station, commands, stop, report, 0, 0, "TCP", .005), 12)
    try:
        asyncio.run(check())
        assert station.robot.executions == 1
        assert [int(row[0][-5:]) for row in station.archive.rows(verdict="NG")] == [18, 13, 10, 5]
        assert len(station.archive.rows(verdict="ERROR")) == 2
        first = json.loads(station.archive.rows()[0][9])[0]
        assert first["case"] == "引导" and first["feedback"] == ["ACK", "DONE"]
        assert len(first["base_target_mm"]) == 4
        assert sum("模拟分拣" in line for line in logs) == 20
    finally:
        station.close()

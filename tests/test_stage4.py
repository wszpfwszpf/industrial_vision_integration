import asyncio
import csv
import json
from pathlib import Path
from queue import Queue
from threading import Event

import pytest

from communication.links import JsonLink
from communication.session import run
from controller.trace_station import TraceStation
from storage.history import History, validate

DEFAULT = json.loads((Path(__file__).resolve().parents[1]/"recipes/standard.json").read_text())


def test_versions(tmp_path):
    history = History(tmp_path)
    try:
        history.register(DEFAULT)
        with pytest.raises(ValueError, match="版本"):
            history.register(dict(DEFAULT, tolerance_mm=.8))
        for bad in [dict(roi=[1, 0]), dict(cameras=[]), dict(save="bad"),
                    dict(mm_per_px=float("nan")), dict(version=-1)]:
            with pytest.raises(ValueError, match="E401"):
                validate(dict(DEFAULT, **bad))
    finally:
        history.db.close()


def test_trace(tmp_path):
    commands, stop = Queue(), Event()
    logs = []
    faults = ["missing", "overflow", "camera", "timeout", "database", "algorithm", "duplicate"]
    actions = iter([10, *[v for f in faults for v in (f, "reset")],
                    dict(DEFAULT, version=2, save="NONE"), 1,
                    dict(DEFAULT, version=3, save="ALL"), 1, "finish"])
    action = next(actions)

    def report(kind, data):
        nonlocal action
        if kind == "log":
            logs.append(data)
        if kind != "status":
            return
        online, phase, number, count, ng, beat, left = data
        if action == "reset":
            if phase != "待复位":
                return
        elif phase != "就绪" or left:
            return
        if action == "finish":
            assert (number, count, ng) == (19, 12, 5)
            stop.set()
            return
        commands.put(action)
        action = next(actions)

    station = TraceStation(tmp_path, DEFAULT, report)

    async def check():
        await asyncio.wait_for(run(JsonLink(), 0, commands, stop, report,
                                   period=.006, station=station), 12)
    try:
        asyncio.run(check())
    finally:
        station.close()
    assert len([line for line in logs if "模拟分拣" in line]) == 12
    db = History(tmp_path)
    try:
        rows = db.rows("R12")
        assert len(rows) == 19
        assert len(db.rows(verdict="ERROR")) == 7
        assert {r[8].split()[0] for r in db.rows(verdict="ERROR")} == {
            "E101", "E102", "E103", "E104", "E204", "E301", "E501"}
        assert len(db.rows(verdict="OK")) == 7
        assert len(list(tmp_path.glob("images/*/*.png"))) == 20
        assert [r[3] for r in rows[:3]] == [3, 2, 1]
        assert json.loads(rows[1][-1])["save"] == "NONE"
        assert not any(v["image"] for v in json.loads(rows[1][-2]))
        assert all((tmp_path/v["image"]).is_file() for v in json.loads(rows[0][-2]))
        with db.export(db.rows(verdict="NG")).open(encoding="utf-8-sig") as stream:
            assert len(list(csv.reader(stream))) == 6
    finally:
        db.db.close()


def test_sqlite_rejection_blocks_dispatch(tmp_path):
    commands, stop = Queue(), Event()
    logs = []

    def report(kind, data):
        if kind == "log":
            logs.append(data)
        elif kind == "status":
            if data[1] == "就绪" and not data[2]:
                commands.put(1)
            if data[1] == "待复位":
                assert data[3] == 0
                stop.set()

    station = TraceStation(tmp_path, DEFAULT, report)
    station.archive.db.execute("""
        CREATE TRIGGER deny_pass BEFORE INSERT ON history WHEN NEW.verdict='OK'
        BEGIN SELECT RAISE(ABORT, 'test failure'); END
    """)

    async def check():
        await asyncio.wait_for(run(JsonLink(), 0, commands, stop, report,
                                   period=.008, station=station), 3)
    try:
        asyncio.run(check())
        assert not any("模拟分拣" in line for line in logs)
        assert station.archive.rows()[0][4] == "ERROR"
        assert "E501" in station.archive.rows()[0][8]
    finally:
        station.close()

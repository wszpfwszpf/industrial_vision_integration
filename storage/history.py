import csv
import json
import math
import re
import sqlite3
from datetime import datetime
from uuid import uuid4


def validate(p):
    def numeric(x, lo, hi):
        return type(x) in (int, float) and lo <= x <= hi and math.isfinite(x)

    try:
        if not (re.fullmatch(r"[\w-]{1,40}", p["product"]) and
                type(p["version"]) is int and 1 <= p["version"] <= 999999 and
                p["save"] in ("NG", "ALL", "NONE") and
                numeric(p["mm_per_px"], .000001, 100) and
                numeric(p["nominal_mm"], .001, 100000) and
                numeric(p["tolerance_mm"], 0, p["nominal_mm"]) and
                type(p["dark_limit"]) is int and 1 <= p["dark_limit"] <= 120000 and
                isinstance(p["roi"], list) and len(p["roi"]) == 2 and
                all(numeric(v, 0, 1) for v in p["roi"]) and p["roi"][0] < p["roi"][1] and
                isinstance(p["cameras"], list) and len(p["cameras"]) == 4 and
                all(numeric(e, 10, 100000) and numeric(g, 0, 24) for e, g in p["cameras"]) and
                p["model"] is None and p["calibration"] is None):
            raise ValueError
        return json.dumps(p, sort_keys=True, ensure_ascii=False, allow_nan=False)
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ValueError("E401 配方参数错误，请核对模板和范围") from None


COLUMNS = ["工件编号", "时间", "产品", "版本", "判定", "总耗时ms", "采集ms", "检测ms",
           "故障", "各相机结果及图像路径", "配方快照"]


class History:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(root/"history.sqlite3", timeout=.4)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS recipes(
                product TEXT, version INTEGER, snapshot TEXT, PRIMARY KEY(product,version));
            CREATE TABLE IF NOT EXISTS history(
                part TEXT PRIMARY KEY, stamp TEXT, product TEXT, version INTEGER,
                verdict TEXT, total REAL, capture REAL, process REAL, fault TEXT,
                views TEXT, snapshot TEXT);
        """)

    def register(self, p):
        raw = validate(p)
        key = p["product"], p["version"]
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO recipes VALUES(?,?,?)", (*key, raw))
            old = self.db.execute("SELECT snapshot FROM recipes WHERE product=? AND version=?", key).fetchone()
            if old[0] != raw:
                raise ValueError("E401 同产品同版本已有不同参数，请增加版本号")
        return raw

    def save(self, part, recipe, elapsed, result=None, error="", simulate=False):
        views, acq, proc = result or ([], None, None)
        if not error and (len(views) != 4 or len({v.camera for v in views}) != 4):
            raise ValueError("E103 四路结果不完整")
        verdict = "ERROR" if error else ("OK" if all(v.ok for v in views) else "NG")
        details = []
        paths = []
        try:
            if simulate:
                raise sqlite3.OperationalError("模拟数据库写入失败")
            for v in views:
                path = None
                if recipe["save"] in ("ALL", verdict):
                    target = self.root/"images"/part/(v.camera+".png")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    paths.append(target)
                    v.image.save(target)
                    path = target.relative_to(self.root).as_posix()
                details.append(dict(camera=v.camera, diameter_mm=round(v.diameter, 4),
                                    dark_px=v.dark, ok=v.ok, image=path, **(v.metadata or {})))
            with self.db:
                self.db.execute("INSERT INTO history VALUES(?,?,?,?,?,?,?,?,?,?,?)", (
                    part, datetime.now().astimezone().isoformat(timespec="milliseconds"),
                    recipe["product"], recipe["version"], verdict, round(elapsed, 2),
                    acq, proc, error, json.dumps(details, ensure_ascii=False), validate(recipe)))
        except (sqlite3.Error, OSError) as exc:
            for path in paths:
                path.unlink(missing_ok=True)
            raise ValueError(f"E501 存储失败 {exc}") from exc

    def rows(self, term="", verdict=""):
        return self.db.execute("""SELECT * FROM history
            WHERE instr(part||' '||stamp||' '||product||' '||fault||' '||views, ?)>0
            AND (?='' OR verdict=?) ORDER BY rowid DESC""", (term, verdict, verdict)).fetchall()

    def export(self, rows):
        file = self.root/f"history_{uuid4().hex[:10]}.csv"
        with file.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(COLUMNS)
            writer.writerows(rows)
        return file

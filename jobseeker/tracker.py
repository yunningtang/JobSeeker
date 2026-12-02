"""投递记录：一张 CSV，能直接用 Excel 打开。"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

FIELDS = ["id", "date", "company", "title", "score", "verdict", "status", "dir"]
STATUSES = ("ready", "applied", "interview", "offer", "rejected", "dropped")


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _write(path: Path, rows: list[dict]) -> None:
    # utf-8-sig：Excel 打开中文不乱码。
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def add(path: Path, *, company: str, title: str, score: int, verdict: str, out_dir: str) -> int:
    rows = read(path)
    new_id = max((int(r["id"]) for r in rows), default=0) + 1
    rows.append({"id": new_id, "date": date.today().isoformat(), "company": company,
                 "title": title, "score": score, "verdict": verdict,
                 "status": "ready", "dir": out_dir})
    _write(path, rows)
    return new_id


def set_status(path: Path, record_id: int, status: str) -> dict:
    if status not in STATUSES:
        raise ValueError(f"状态只能是：{', '.join(STATUSES)}")
    rows = read(path)
    for row in rows:
        if int(row["id"]) == record_id:
            row["status"] = status
            _write(path, rows)
            return row
    raise KeyError(f"没有编号为 {record_id} 的记录")

"""One run of the pipeline for one day: extract, check, load, rebuild the marts, write the run log.

    python -m pipeline_monitor run --date 2026-12-22 --sample     # make the sample files, then run
    python -m pipeline_monitor backfill --start 2026-11-01 --end 2026-12-22 --sample
"""
from __future__ import annotations

import json
import time as clock
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .checks import LEVEL, PASS, is_weekend, validate
from .extract import SOURCES, extract
from .sources import write_day
from . import warehouse

SCHEDULED = time(6, 15)  # the daily run starts after the 6:00 AM cut-off


def run_day(day: date, landing: str | Path, db: str | Path, runs: str | Path, sample: bool = False) -> dict:
    if sample:
        write_day(day, landing)
    started = clock.perf_counter()
    con = warehouse.connect(db)
    sources = []
    try:
        for src in SOURCES:
            ex = extract(src, day, landing)
            history = warehouse.recent_counts(con, src.name, day, is_weekend(day - timedelta(days=src.lag)), src.lag)
            res = validate(ex, history)
            loaded = warehouse.load(con, src.name, day, res.good) if res.status != "fail" else 0
            sources.append({
                "name": src.name, "title": src.title, "system": src.system, "format": src.fmt, "file": ex.file,
                "arrived_at": ex.arrived_at.isoformat(timespec="minutes") if ex.arrived_at else None,
                "due": src.due.isoformat(timespec="minutes"),
                "columns": list(ex.columns) if ex.found and not ex.error else None,
                "status": res.status, "rows_in": len(ex.rows), "rows_loaded": loaded,
                "rows_rejected": len(res.rejected),
                "checks": [{"name": c.name, "status": c.status, "detail": c.detail} for c in res.checks],
                "rejected": [{"reason": why, "row": row} for row, why in res.rejected],
            })
        marts = warehouse.build_marts(con)
        status = max((s["status"] for s in sources), key=LEVEL.get, default=PASS)
        took = int((clock.perf_counter() - started) * 1000)
        scheduled = datetime.combine(day, SCHEDULED)
        warehouse.record(con, day, status, scheduled, took, sources)
    finally:
        con.close()
    log = {"run_date": day.isoformat(), "scheduled_for": scheduled.isoformat(timespec="minutes"),
           "status": status, "duration_ms": took, "sources": sources, "marts": marts}
    out = Path(runs)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{day.isoformat()}.json").write_text(json.dumps(log, indent=1))
    return log


def backfill(start: date, end: date, **kw) -> list[dict]:
    return [run_day(start + timedelta(n), **kw) for n in range((end - start).days + 1)]

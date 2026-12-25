"""Build the health page: the files in docs/ plus the data it reads, into one folder for GitHub Pages.

    python -m pipeline_monitor site --out _site

data/health.json   every run in one file (status, rows and the first problem per source), freshness,
                   what the marts hold, and the lineage from source files to marts
runs/<date>.json   the full log of each run, for the page about that run
"""
from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

from .checks import LEVEL, PASS
from .extract import SOURCES
from .warehouse import MARTS

DOCS = Path(__file__).resolve().parents[2] / "docs"
KEEP_REJECTED = 40  # rows shown per source on a run's page; the warehouse keeps them all

LINEAGE = {
    "nodes": [
        *[{"id": f"file:{s.name}", "layer": "source", "label": f"{s.system}", "detail": s.pattern.replace("{day}", "<date>")}
          for s in SOURCES],
        *[{"id": f"staging.{s.name}", "layer": "staging", "label": f"staging.{s.name}"} for s in SOURCES],
        {"id": "staging.products", "layer": "staging", "label": "staging.products", "detail": "product list"},
        *[{"id": f"marts.{m}", "layer": "mart", "label": f"marts.{m}"} for m in MARTS],
    ],
    "edges": [
        *[[f"file:{s.name}", f"staging.{s.name}"] for s in SOURCES],
        ["staging.orders", "marts.daily_sales"], ["staging.products", "marts.daily_sales"],
        ["staging.inventory", "marts.stock_cover"], ["staging.orders", "marts.stock_cover"],
        ["staging.products", "marts.stock_cover"],
        ["staging.shipments", "marts.deliveries"],
    ],
}


def first_problem(src: dict) -> str | None:
    """The check that decided the source's status, in words."""
    if src["status"] == PASS:
        return None
    return next((c["detail"] for c in src["checks"] if c["status"] == src["status"]), None)


def summarize(log: dict) -> dict:
    return {
        "date": log["run_date"],
        "status": log["status"],
        "duration_ms": log["duration_ms"],
        "problems": sum(c["status"] != PASS for s in log["sources"] for c in s["checks"]),
        "sources": {s["name"]: {
            "status": s["status"], "rows_in": s["rows_in"], "rows_loaded": s["rows_loaded"],
            "rows_rejected": s["rows_rejected"], "arrived_at": s["arrived_at"], "issue": first_problem(s),
        } for s in log["sources"]},
    }


def freshness(logs: list[dict]) -> dict:
    """Per source: the newest day that loaded, and how many runs in a row it has missed since."""
    out = {}
    for src in SOURCES:
        loaded = [l["run_date"] for l in logs if any(s["name"] == src.name and s["rows_loaded"] > 0 for s in l["sources"])]
        last = loaded[-1] if loaded else None
        behind = sum(1 for l in logs if last is None or l["run_date"] > last)
        covers = (date.fromisoformat(last) - timedelta(days=src.lag)).isoformat() if last else None
        out[src.name] = {"last_loaded_run": last, "data_through": covers, "runs_behind": behind}
    return out


def marts(db: Path) -> dict:
    con = duckdb.connect(str(db), read_only=True)
    try:
        q = lambda sql: con.execute(sql).fetchall()
        sales = q("""select order_date, sum(orders), sum(units), sum(revenue) from marts.daily_sales
                     group by 1 order by 1""")
        cover = q("""select warehouse, sku, name, available, sold_per_day, days_of_cover from marts.stock_cover
                     where days_of_cover is not null order by days_of_cover limit 8""")
        snap = q("select max(snapshot_date) from marts.stock_cover")[0][0]
        deliv = q("""select carrier, sum(shipments), sum(on_time), sum(late),
                            round(sum(on_time) / nullif(sum(on_time) + sum(late), 0), 4)
                     from marts.deliveries group by 1 order by 1""")
        counts = {m: q(f"select count(*) from marts.{m}")[0][0] for m in MARTS}
    finally:
        con.close()
    return {
        "rows": counts,
        "daily_sales": [{"date": d.isoformat(), "orders": int(o), "units": int(u), "revenue": float(r)} for d, o, u, r in sales],
        "stock_cover": {"snapshot": snap.isoformat() if snap else None,
                        "lowest": [{"warehouse": w, "sku": s, "name": n, "available": int(a), "sold_per_day": float(p),
                                    "days_of_cover": float(c)} for w, s, n, a, p, c in cover]},
        "deliveries": [{"carrier": c, "shipments": int(n), "on_time": int(o), "late": int(l),
                        "on_time_rate": float(r) if r is not None else None} for c, n, o, l, r in deliv],
    }


def build(runs: str | Path, db: str | Path, out: str | Path, now: datetime | None = None) -> dict:
    runs, db, out = Path(runs), Path(db), Path(out)
    logs = [json.loads(p.read_text()) for p in sorted(runs.glob("*.json"))]
    if not logs:
        raise SystemExit(f"no run logs in {runs}: run the pipeline first")
    if out.exists():
        shutil.rmtree(out)
    if DOCS.exists():
        shutil.copytree(DOCS, out, ignore=shutil.ignore_patterns("screenshot*.png"))
    (out / "runs").mkdir(parents=True)
    for log in logs:
        trimmed = {**log, "sources": [{**s, "rejected": s["rejected"][:KEEP_REJECTED]} for s in log["sources"]]}
        (out / "runs" / f"{log['run_date']}.json").write_text(json.dumps(trimmed, separators=(",", ":")))
    worst = {k: sum(l["status"] == k for l in logs) for k in LEVEL}
    health = {
        "company": "Halden Supply Co. (sample data)",
        "built_at": (now or datetime.now()).isoformat(timespec="minutes"),
        "sources": [{"name": s.name, "title": s.title, "system": s.system, "format": s.fmt,
                     "due": s.due.strftime("%H:%M"), "lag_days": s.lag} for s in SOURCES],
        "counts": worst,
        "runs": [summarize(l) for l in logs],
        "freshness": freshness(logs),
        "marts": marts(db),
        "lineage": LINEAGE,
    }
    (out / "data").mkdir(exist_ok=True)
    (out / "data" / "health.json").write_text(json.dumps(health, separators=(",", ":")))
    return health

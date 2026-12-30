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


def next_steps(src: dict, run_date: str) -> list[str]:
    """What the person on call does about each check that didn't pass, in the order the checks ran."""
    team = f"the {src['system'].lower()} team" if src["system"] != "Carrier" else "the carrier"
    rerun = f"python -m pipeline_monitor run --date {run_date}"
    steps = {
        "arrived": f"Ask {team} whether the export ran. Once the file is in the drop folder, run the day again: `{rerun}`.",
        "on time": "Loaded, only late: the 6:15 AM reports used it. If it is late again this week, ask for the export to run earlier.",
        "schema": f"A column was renamed or dropped. Ask {team} to put it back, or map the new name in `extract.py`, then `{rerun}`.",
        "fresh": f"The file holds an older snapshot, so yesterday's stock stays in the reports. Ask {team} for a fresh export, then `{rerun}`.",
        "row count": f"Unusual number of rows: check with {team} that the export wasn't cut short or sent twice.",
        "no blanks": "Rows with a blank field were set aside (ops.rejected_rows). Fix them at the source if they matter; the rest loaded.",
        "no duplicates": "Repeated rows were set aside; nothing to do unless it keeps happening.",
        "valid values": "Rows with a bad value were set aside (ops.rejected_rows). Pass the list to the source team to correct.",
        "rejected share": f"Too many bad rows to trust the file, so none were loaded. Send the rows set aside to {team}, then `{rerun}` with a fixed file.",
    }
    out = []
    for c in src["checks"]:
        if c["status"] != PASS and c["name"] in steps and steps[c["name"]] not in out:
            out.append(steps[c["name"]])
    return out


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
        # a closed day (file came in empty and passed) isn't a missed load, so it doesn't count as behind
        closed = lambda l: any(s["name"] == src.name and s["status"] == PASS and not s["rows_in"] for s in l["sources"])
        behind = sum(1 for l in logs if (last is None or l["run_date"] > last) and not closed(l))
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


RANK = {"pass": 0, "warn": 1, "fail": 2}


def lineage(latest: dict, db: Path) -> dict:
    """The lineage graph with what each box looks like after the latest run.

    A source file and its staging table take the file's status. A mart is only as good as what it was
    built from: when an input didn't load today, the mart was still rebuilt, but from that input's
    older days, so it is marked as a warning with the reason.
    """
    by_source = {s["name"]: s for s in latest["sources"]}
    con = duckdb.connect(str(db), read_only=True)
    try:
        tables = {n["id"]: con.execute(f"select count(*) from {n['id']}").fetchone()[0]
                  for n in LINEAGE["nodes"] if n["layer"] != "source"}
    finally:
        con.close()
    status, note, rows = {}, {}, {}
    for n in LINEAGE["nodes"]:
        nid = n["id"]
        if n["layer"] == "source":
            src = by_source[nid.split(":", 1)[1]]
            status[nid], rows[nid] = src["status"], src["rows_in"]
            note[nid] = first_problem(src) or ("closed day, nothing expected" if not src["rows_in"]
                                               else f"{src['rows_in']:,} rows, all checks passed")
        elif n["layer"] == "staging":
            src = by_source.get(nid.split(".", 1)[1])
            status[nid] = src["status"] if src else "pass"
            note[nid] = ("today's file not loaded; holds earlier days" if src and src["status"] == "fail"
                         else "closed day, no new rows" if src and not src["rows_in"]
                         else f"{src['rows_loaded']:,} rows added today" if src else "loaded with the pipeline")
            rows[nid] = tables[nid]
    for n in LINEAGE["nodes"]:
        nid = n["id"]
        if n["layer"] != "mart":
            continue
        inputs = [a for a, b in LINEAGE["edges"] if b == nid]
        missing = [a.split(".", 1)[1] for a in inputs if status[a] == "fail"]
        worst = max((status[a] for a in inputs), key=RANK.get)
        status[nid] = "warn" if missing else worst
        note[nid] = (f"rebuilt without today's {' and '.join(missing)}" if missing
                     else "rebuilt from inputs with warnings" if worst == "warn" else "rebuilt from today's data")
        rows[nid] = tables[nid]
    return {
        "run": latest["run_date"],
        "nodes": [{**n, "status": status[n["id"]], "note": note[n["id"]], "rows": rows[n["id"]]} for n in LINEAGE["nodes"]],
        "edges": LINEAGE["edges"],
    }


def column_changes(logs: list[dict]) -> list[dict]:
    """Per source: the columns the pipeline expects, how many files had exactly those, and every day they didn't.

    A file with one column missing and one new column is most likely a rename upstream, so it is shown as one.
    """
    out = []
    for src in SOURCES:
        expected = list(src.columns)
        seen, changes = 0, []
        for log in logs:
            s = next((x for x in log["sources"] if x["name"] == src.name), None)
            if not s or s.get("columns") is None or (not s["columns"] and not s["rows_in"]):
                continue  # file never came, couldn't be read, or came in empty: nothing to compare
            seen += 1
            missing = [c for c in expected if c not in s["columns"]]
            extra = [c for c in s["columns"] if c not in expected]
            if missing or extra:
                changes.append({
                    "date": log["run_date"], "status": s["status"], "missing": missing, "extra": extra,
                    "renamed": [missing[0], extra[0]] if len(missing) == 1 and len(extra) == 1 else None,
                })
        out.append({"name": src.name, "expected": expected, "files": seen, "matched": seen - len(changes),
                    "changes": changes})
    return out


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
        trimmed = {**log, "sources": [{**s, "rejected": s["rejected"][:KEEP_REJECTED],
                                         "next_steps": next_steps(s, log["run_date"])} for s in log["sources"]]}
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
        "lineage": lineage(logs[-1], db),
        "columns": column_changes(logs),
    }
    (out / "data").mkdir(exist_ok=True)
    (out / "data" / "health.json").write_text(json.dumps(health, separators=(",", ":")))
    return health

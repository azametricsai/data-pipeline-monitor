from __future__ import annotations

import argparse
from datetime import date

from .pipeline import backfill, run_day

ICON = {"pass": "ok  ", "warn": "WARN", "fail": "FAIL"}


def show(log: dict) -> None:
    parts = []
    for s in log["sources"]:
        note = next((c["detail"] for c in s["checks"] if c["status"] == s["status"] != "pass"), "")
        parts.append(f"{s['name']} {s['rows_loaded']:>5}" + (f" ({note})" if note else ""))
    print(f"{log['run_date']}  {ICON[log['status']]}  " + " | ".join(parts))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pipeline_monitor", description="Run the daily pipeline.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    one = sub.add_parser("run", help="run one day")
    one.add_argument("--date", type=date.fromisoformat, default=date.today())
    many = sub.add_parser("backfill", help="run every day from --start to --end, in order")
    many.add_argument("--start", type=date.fromisoformat, required=True)
    many.add_argument("--end", type=date.fromisoformat, default=date.today())
    for p in (one, many):
        p.add_argument("--landing", default="landing", help="folder the source files land in")
        p.add_argument("--db", default="warehouse/halden.duckdb")
        p.add_argument("--runs", default="warehouse/runs", help="folder for the run logs (one JSON per run)")
        p.add_argument("--sample", action="store_true", help="write the sample source files for each day first")
    site = sub.add_parser("site", help="build the health page from the run logs and the warehouse")
    site.add_argument("--runs", default="warehouse/runs")
    site.add_argument("--db", default="warehouse/halden.duckdb")
    site.add_argument("--out", default="_site")
    args = ap.parse_args(argv)
    if args.cmd == "site":
        from .site import build
        health = build(args.runs, args.db, args.out)
        c = health["counts"]
        print(f"{len(health['runs'])} runs ({c['pass']} ok, {c['warn']} warn, {c['fail']} failed) -> {args.out}/")
        return 0
    kw = dict(landing=args.landing, db=args.db, runs=args.runs, sample=args.sample)
    logs = [run_day(args.date, **kw)] if args.cmd == "run" else backfill(args.start, args.end, **kw)
    for log in logs:
        show(log)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

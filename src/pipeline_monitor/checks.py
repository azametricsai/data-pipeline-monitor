"""Checks on each extracted file, before anything is loaded.

Every check gives pass, warn or fail with a reason a person can act on.
A failed source is not loaded that day (the marts keep yesterday's data for
it); a warning loads the good rows and sets the bad ones aside.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median

from .extract import Extract
from .sources import PRODUCTS

PASS, WARN, FAIL = "pass", "warn", "fail"
LEVEL = {PASS: 0, WARN: 1, FAIL: 2}
CLOSED = {(12, 25), (12, 26), (1, 1)}  # no orders expected
KNOWN_SKUS = {p[0] for p in PRODUCTS}
MAX_REJECTED = 0.05  # more bad rows than this and the file isn't trusted at all
COUNT_RANGE = (0.6, 1.5)  # rows vs the usual for that kind of day


@dataclass
class Check:
    name: str
    status: str
    detail: str


@dataclass
class Result:
    checks: list[Check] = field(default_factory=list)
    good: list[dict] = field(default_factory=list)
    rejected: list[tuple[dict, str]] = field(default_factory=list)

    @property
    def status(self) -> str:
        return max((c.status for c in self.checks), key=LEVEL.get, default=PASS)

    def add(self, name: str, status: str, detail: str) -> None:
        self.checks.append(Check(name, status, detail))


def _usual(history: list[int]) -> int | None:
    return int(median(history)) if len(history) >= 3 else None


def validate(ex: Extract, history: list[int] | None = None) -> Result:
    """history: row counts from earlier runs of the same kind of day (weekday or weekend)."""
    src, res = ex.source, Result()
    if not ex.found:
        res.add("arrived", FAIL, f"{ex.file} did not arrive")
        return res
    if ex.error:
        res.add("arrived", FAIL, ex.error)
        return res
    when = f"{ex.arrived_at:%-I:%M %p}" if ex.arrived_at else "unknown time"
    res.add("arrived", PASS, f"landed at {when}")

    due = ex.day.isoformat() + "T" + src.due.isoformat(timespec="minutes")
    if ex.arrived_at and ex.arrived_at.isoformat(timespec="minutes") > due:
        res.add("on time", WARN, f"landed at {when}, due by {src.due:%-I:%M %p}")
    else:
        res.add("on time", PASS, f"due by {src.due:%-I:%M %p}")

    missing = [c for c in src.columns if c not in ex.columns]
    extra = [c for c in ex.columns if c not in src.columns]
    if missing:
        hint = f"; new column {', '.join(repr(c) for c in extra)}" if extra else ""
        res.add("schema", FAIL, f"missing column {', '.join(repr(c) for c in missing)}{hint}")
        return res  # can't trust any row of a file with the wrong shape
    res.add("schema", WARN if extra else PASS,
            f"extra column {', '.join(repr(c) for c in extra)} ignored" if extra else f"{len(src.columns)} columns as expected")

    if src.name == "inventory":
        if ex.as_of is None or ex.as_of.date() != ex.day:
            taken = f"{ex.as_of:%b %-d}" if ex.as_of else "an unknown day"
            res.add("fresh", FAIL, f"snapshot is from {taken}, not {ex.day:%b %-d}")
            return res
        res.add("fresh", PASS, f"snapshot taken {ex.as_of:%b %-d, %-I:%M %p}")

    n = len(ex.rows)
    covers = ex.day - timedelta(days=src.lag)
    closed = src.name in ("orders", "shipments") and (covers.month, covers.day) in CLOSED
    usual = _usual(history or [])
    if closed:
        res.add("row count", PASS if n == 0 else WARN, f"closed {covers:%b %-d}, no {'orders' if src.lag == 0 else 'shipments'} expected" + (f" but got {n}" if n else ""))
    elif n == 0:
        res.add("row count", FAIL, "file is empty")
        return res
    elif usual and not (COUNT_RANGE[0] * usual <= n <= COUNT_RANGE[1] * usual):
        res.add("row count", WARN, f"{n:,} rows, usually about {usual:,}")
    else:
        res.add("row count", PASS, f"{n:,} rows" + (f" (usually about {usual:,})" if usual else ""))

    seen: set[tuple] = set()
    blanks = dupes = bad_values = 0
    for row in ex.rows:
        empty = [c for c in src.required if not row.get(c)]
        key = tuple(row.get(c) for c in src.key)
        reason = None
        if empty:
            reason, blanks = f"blank {', '.join(empty)}", blanks + 1
        elif key in seen:
            reason, dupes = "duplicate of an earlier row", dupes + 1
        else:
            reason = _bad_value(src.name, row)
            bad_values += bool(reason)
        if reason:
            res.rejected.append((row, reason))
        else:
            seen.add(key)
            res.good.append(row)

    for name, count, what in [("no blanks", blanks, "with a blank required field"),
                              ("no duplicates", dupes, "repeated"),
                              ("valid values", bad_values, "with a bad value")]:
        res.add(name, WARN if count else PASS, f"{count} row{'s' * (count != 1)} {what}, set aside" if count else "none found")
    share = len(res.rejected) / n if n else 0
    if share > MAX_REJECTED:
        res.add("rejected share", FAIL, f"{share:.0%} of rows are bad (limit {MAX_REJECTED:.0%}), file not loaded")
        res.good = []
    return res


def _bad_value(source: str, row: dict) -> str | None:
    if "sku" in row and row["sku"] not in KNOWN_SKUS:
        return f"unknown SKU {row['sku']!r}"
    try:
        if source == "orders":
            if int(row["qty"]) <= 0:
                return f"quantity {row['qty']}"
            if float(row["unit_price"]) <= 0:
                return f"price {row['unit_price']}"
        elif source == "inventory" and int(row["on_hand"]) < 0:
            return f"on hand {row['on_hand']}"
    except ValueError:
        return "not a number"
    return None


def is_weekend(day: date) -> bool:
    """Weekdays and weekends have very different volumes, so row counts compare like with like."""
    return day.weekday() >= 5

"""Read one day's file for each source into plain rows, without fixing anything yet.

What's in the file is kept as it came (strings, blanks and all) so the checks
can say exactly what was wrong with it.
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from openpyxl import load_workbook


@dataclass(frozen=True)
class Source:
    name: str
    title: str
    system: str
    fmt: str
    pattern: str  # file name, {day} is the run date
    columns: tuple[str, ...]
    key: tuple[str, ...]  # what makes a row unique
    required: tuple[str, ...]  # can't be blank
    due: time = time(6, 0)
    lag: int = 0  # the file covers this many days before the run date (shipments: yesterday's orders)


SOURCES = [
    Source("orders", "Orders", "Order system", "CSV", "orders_{day}.csv",
           ("order_id", "order_date", "customer_id", "sku", "qty", "unit_price", "warehouse"),
           key=("order_id", "sku"), required=("order_id", "customer_id", "sku", "qty", "unit_price", "warehouse")),
    Source("inventory", "Stock levels", "Warehouse system", "JSON", "inventory_{day}.json",
           ("warehouse", "sku", "on_hand", "reserved"),
           key=("warehouse", "sku"), required=("warehouse", "sku", "on_hand")),
    Source("shipments", "Shipments", "Carrier", "Excel", "shipments_{day}.xlsx",
           ("shipment_id", "order_id", "carrier", "shipped_at", "delivered_at", "status"),
           key=("shipment_id",), required=("shipment_id", "order_id", "carrier", "shipped_at", "status"), lag=1),
]
BY_NAME = {s.name: s for s in SOURCES}


@dataclass
class Extract:
    source: Source
    day: date
    file: str
    found: bool = False
    arrived_at: datetime | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    as_of: datetime | None = None  # for snapshots: when the system took it
    error: str | None = None


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.isoformat(timespec="minutes")
    return str(v).strip()


def extract(source: Source, day: date, landing: str | Path) -> Extract:
    landing = Path(landing)
    name = source.pattern.format(day=day.isoformat())
    out = Extract(source, day, name)
    path = landing / name
    if not path.exists():
        return out
    out.found = True
    manifest = landing / "_arrivals.json"
    arrivals = json.loads(manifest.read_text()) if manifest.exists() else {}
    if name in arrivals:
        out.arrived_at = datetime.fromisoformat(arrivals[name])
    else:
        # A real drop folder has no manifest: the time the file was last written
        # is the closest thing to when it landed.
        out.arrived_at = datetime.fromtimestamp(path.stat().st_mtime).replace(second=0, microsecond=0)
    try:
        if source.fmt == "CSV":
            with path.open(newline="") as f:
                reader = csv.DictReader(f)
                out.columns = list(reader.fieldnames or [])
                out.rows = [{k: _text(v) for k, v in r.items()} for r in reader]
        elif source.fmt == "JSON":
            doc = json.loads(path.read_text())
            out.rows = [{k: _text(v) for k, v in r.items()} for r in doc.get("records", [])]
            out.columns = list(out.rows[0]) if out.rows else list(source.columns)
            if doc.get("as_of"):
                out.as_of = datetime.fromisoformat(doc["as_of"])
        else:
            sheet = load_workbook(path, read_only=True).active
            values = list(sheet.iter_rows(values_only=True))
            out.columns = [_text(c) for c in values[0]] if values else []
            out.rows = [dict(zip(out.columns, map(_text, r))) for r in values[1:] if any(c is not None for c in r)]
    except Exception as e:  # a broken file is a failed source, not a crashed run
        out.error = f"could not read {name}: {type(e).__name__}"
        out.rows, out.columns = [], []
    return out

"""Sample source systems for Halden Supply Co., a made-up wholesale distributor.

Every morning three systems drop a file in the landing folder:

- the order system exports yesterday's orders as CSV          (orders_<date>.csv)
- the warehouse system's "API" gives a stock snapshot as JSON  (inventory_<date>.json)
- the carrier emails a shipments sheet as Excel                (shipments_<date>.xlsx)

Real feeds are messy, so some days go wrong on purpose: a file lands late, a
column gets renamed, a few rows are bad, the snapshot is stale or the carrier
sends nothing. Each day is seeded from its date, so the history never changes
and any day can be rebuilt. All names and numbers are made up (sample data).
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from openpyxl import Workbook

WAREHOUSES = ["Mississauga DC", "Hamilton DC"]
CARRIERS = ["Lakeline Freight", "QuickRoute", "Northway Courier"]
DUE_BY = time(6, 0)  # files are due in the landing folder by 6:00 AM

# sku, name, category, unit price
PRODUCTS = [
    ("BEV-101", "Sparkling water 12x355ml", "Beverages", 6.20),
    ("BEV-102", "Orange juice 12x1L", "Beverages", 21.40),
    ("BEV-103", "Cold brew coffee 12x300ml", "Beverages", 28.80),
    ("BEV-104", "Iced tea 24x500ml", "Beverages", 18.90),
    ("BEV-105", "Cola 24x355ml", "Beverages", 14.60),
    ("SNK-201", "Kettle chips 24x45g", "Snacks", 19.20),
    ("SNK-202", "Granola bars 6x12", "Snacks", 22.50),
    ("SNK-203", "Trail mix 12x200g", "Snacks", 31.00),
    ("SNK-204", "Rice crackers 12x100g", "Snacks", 17.80),
    ("SNK-205", "Dark chocolate 24x100g", "Snacks", 38.40),
    ("DRY-301", "Basmati rice 4x5kg", "Dry goods", 42.00),
    ("DRY-302", "Penne pasta 12x900g", "Dry goods", 20.40),
    ("DRY-303", "Rolled oats 6x1kg", "Dry goods", 15.30),
    ("DRY-304", "Canned tomatoes 12x796ml", "Dry goods", 16.80),
    ("DRY-305", "Chickpeas 12x540ml", "Dry goods", 13.20),
    ("DRY-306", "Olive oil 6x1L", "Dry goods", 57.00),
    ("DAI-401", "Oat milk 12x946ml", "Dairy & chilled", 30.60),
    ("DAI-402", "Greek yogurt 12x650g", "Dairy & chilled", 46.80),
    ("DAI-403", "Cheddar block 12x400g", "Dairy & chilled", 69.60),
    ("DAI-404", "Butter 20x454g", "Dairy & chilled", 98.00),
    ("HOU-501", "Paper towels 12 rolls", "Household", 24.90),
    ("HOU-502", "Dish soap 12x740ml", "Household", 27.60),
    ("HOU-503", "Laundry pods 4x60", "Household", 61.20),
    ("HOU-504", "Garbage bags 10x40", "Household", 33.00),
]

ORDER_COLUMNS = ["order_id", "order_date", "customer_id", "sku", "qty", "unit_price", "warehouse"]
SHIPMENT_COLUMNS = ["shipment_id", "order_id", "carrier", "shipped_at", "delivered_at", "status"]
FIRST_DAY = date(2026, 9, 1)  # order ids count up from here


@dataclass
class Day:
    """What went wrong (on purpose) on one day. Empty means a clean day."""

    late: dict[str, time] = field(default_factory=dict)  # source -> arrival time after 6:00
    missing: set[str] = field(default_factory=set)
    renamed: dict[str, tuple[str, str]] = field(default_factory=dict)  # source -> (old, new) column
    bad_rows: dict[str, int] = field(default_factory=dict)
    stale_inventory: bool = False


def _rng(day: date, salt: str = "") -> random.Random:
    seed = hashlib.sha256(f"halden-{day.isoformat()}-{salt}".encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def incidents(day: date) -> Day:
    """Roughly one day in four has something wrong, like a real set of feeds."""
    r = _rng(day, "incidents")
    d = Day()
    if r.random() < 0.08:
        d.late["orders"] = time(6, r.randint(20, 59)) if r.random() < 0.6 else time(r.randint(7, 9), r.randint(0, 59))
    if r.random() < 0.05:
        d.late["shipments"] = time(r.randint(6, 8), r.randint(5, 55))
    if r.random() < 0.04:
        d.missing.add("shipments")
    if r.random() < 0.04:
        d.renamed["orders"] = r.choice([("qty", "quantity"), ("customer_id", "cust_id"), ("unit_price", "price")])
    if r.random() < 0.10:
        d.bad_rows["orders"] = r.randint(2, 9)
    if r.random() < 0.04 and "shipments" not in d.missing:
        d.bad_rows["shipments"] = r.randint(1, 4)
    if r.random() < 0.05:
        d.stale_inventory = True
    return d


def _orders(day: date) -> list[dict]:
    r = _rng(day, "orders")
    weekday = day.weekday()
    base = 150 if weekday < 5 else 45  # stores order mostly on weekdays
    if day.month == 12 and day.day < 24:
        base = int(base * 1.25)  # holiday stock-up
    if day.month == 12 and day.day in (25, 26) or (day.month, day.day) == (1, 1):
        base = 0  # closed
    n_orders = max(0, int(r.gauss(base, base * 0.08))) if base else 0
    first_id = 100000 + (day - FIRST_DAY).days * 400
    rows = []
    for i in range(n_orders):
        order_id = f"SO-{first_id + i}"
        customer = f"C{r.randint(1001, 1180)}"
        warehouse = WAREHOUSES[0] if r.random() < 0.62 else WAREHOUSES[1]
        for sku, _name, _cat, price in r.sample(PRODUCTS, r.randint(1, 5)):
            rows.append({"order_id": order_id, "order_date": day.isoformat(), "customer_id": customer, "sku": sku,
                         "qty": r.randint(1, 12) * (2 if r.random() < 0.15 else 1), "unit_price": f"{price:.2f}",
                         "warehouse": warehouse})
    return rows


def _spoil(rows: list[dict], n: int, r: random.Random, kinds: list[str]) -> None:
    """Break n rows the way real exports break."""
    for _ in range(min(n, len(rows))):
        kind = r.choice(kinds)
        i = r.randrange(len(rows))
        if kind == "duplicate":
            rows.insert(i, dict(rows[i]))
        elif kind == "negative":
            rows[i]["qty"] = -abs(int(rows[i]["qty"]))
        elif kind == "unknown_sku":
            rows[i]["sku"] = r.choice(["BEV-1O1", "SNK-299", "XXX-000"])
        else:
            rows[i][kind] = ""


def _running_short(day: date) -> dict[tuple[str, str], float]:
    """Each week a supplier is behind on two or three items at one warehouse. They start the week with
    about four days of stock and slip a little each day until the next week's delivery, so the
    "lowest stock cover" table always has something real to flag."""
    monday = day - timedelta(days=day.weekday())
    r = _rng(monday, "short")
    picks = r.sample([(wh, sku) for wh in WAREHOUSES for sku, *_ in PRODUCTS], r.choice([2, 2, 3]))
    return {key: max(0.6, r.uniform(3.4, 5.2) - 0.55 * (day - monday).days) for key in picks}


def _inventory(day: date, stale: bool) -> dict:
    """Stock is kept at about nine days of the usual demand: the average of the last seven days,
    so a quiet Sunday or a closed holiday doesn't empty the shelves on paper. A few items run
    short each week (see _running_short)."""
    r = _rng(day, "inventory")
    short = _running_short(day)
    sold: dict[tuple[str, str], int] = {}
    for back in range(7):
        for o in _orders(day - timedelta(days=back)):
            key = (o["warehouse"], o["sku"])
            sold[key] = sold.get(key, 0) + int(o["qty"])
    records = []
    for wh in WAREHOUSES:
        for sku, *_ in PRODUCTS:
            daily = sold.get((wh, sku), 0) / 7
            reserved = int(daily * r.uniform(0.1, 0.4))
            if (wh, sku) in short:
                on_hand = int(daily * short[(wh, sku)]) + reserved
            else:
                on_hand = max(0, int(r.gauss(daily * 9 + 40, 30)))
            records.append({"warehouse": wh, "sku": sku, "on_hand": on_hand, "reserved": reserved})
    as_of = day - timedelta(days=1) if stale else day
    return {"source": "halden-wms", "as_of": f"{as_of.isoformat()}T05:30:00-05:00", "records": records}


def _shipments(day: date, r: random.Random) -> list[dict]:
    """Orders from the day before get shipped today; most arrive the same afternoon."""
    rows = []
    prev = day - timedelta(days=1)
    order_ids = sorted({o["order_id"] for o in _orders(prev)})
    for n, order_id in enumerate(order_ids):
        carrier = r.choices(CARRIERS, weights=[5, 3, 2])[0]
        shipped = datetime.combine(day, time(r.randint(7, 11), r.randint(0, 59)))
        late = r.random() < {"Lakeline Freight": 0.05, "QuickRoute": 0.09, "Northway Courier": 0.16}[carrier]
        if r.random() < 0.03:
            status, delivered = "in transit", None
        else:
            status = "delivered late" if late else "delivered"
            hours = r.uniform(20, 40) if late else r.uniform(2, 9)
            delivered = shipped + timedelta(hours=hours)
        rows.append({"shipment_id": f"SH-{day:%y%m%d}-{n + 1:04d}", "order_id": order_id, "carrier": carrier,
                     "shipped_at": shipped.isoformat(timespec="minutes"),
                     "delivered_at": delivered.isoformat(timespec="minutes") if delivered else "",
                     "status": status})
    return rows


def _rename(rows: list[dict], columns: list[str], old: str, new: str) -> list[str]:
    for row in rows:
        row[new] = row.pop(old)
    return [new if c == old else c for c in columns]


def write_day(day: date, landing: str | Path) -> dict:
    """Drop one day's files in the landing folder; return the arrival manifest."""
    landing = Path(landing)
    landing.mkdir(parents=True, exist_ok=True)
    d = incidents(day)
    r = _rng(day, "spoil")
    arrivals = {}

    def arrived(source: str, normal: time) -> str:
        return datetime.combine(day, d.late.get(source, normal)).isoformat(timespec="minutes")

    orders = _orders(day)
    if "orders" in d.bad_rows:
        _spoil(orders, d.bad_rows["orders"], r, ["duplicate", "negative", "unknown_sku", "customer_id"])
    columns = list(ORDER_COLUMNS)
    if "orders" in d.renamed:
        columns = _rename(orders, columns, *d.renamed["orders"])
    path = landing / f"orders_{day}.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(orders)
    arrivals[path.name] = arrived("orders", time(5, r.randint(2, 25)))

    path = landing / f"inventory_{day}.json"
    path.write_text(json.dumps(_inventory(day, d.stale_inventory), indent=1))
    arrivals[path.name] = arrived("inventory", time(5, r.randint(30, 40)))

    if "shipments" not in d.missing:
        rows = _shipments(day, _rng(day, "shipments"))
        if "shipments" in d.bad_rows:
            _spoil(rows, d.bad_rows["shipments"], r, ["duplicate", "order_id", "carrier"])
        wb = Workbook()
        ws = wb.active
        ws.title = "Shipments"
        ws.append(SHIPMENT_COLUMNS)
        for row in rows:
            ws.append([row[c] for c in SHIPMENT_COLUMNS])
        path = landing / f"shipments_{day}.xlsx"
        wb.save(path)
        arrivals[path.name] = arrived("shipments", time(5, r.randint(40, 58)))

    manifest = landing / "_arrivals.json"
    known = json.loads(manifest.read_text()) if manifest.exists() else {}
    known.update(arrivals)
    manifest.write_text(json.dumps(dict(sorted(known.items())), indent=1))
    return arrivals

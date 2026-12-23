"""The DuckDB warehouse: staging tables per source, marts built from them, and ops tables for the run log.

staging.*  one table per source, keyed by the day it was loaded; a re-run of a day replaces that day
marts.*    rebuilt after every run from staging, so they always match what's loaded
ops.*      every run, every check and every rejected row, for the health page
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import duckdb

from .sources import PRODUCTS

SCHEMA = """
create schema if not exists staging;
create schema if not exists marts;
create schema if not exists ops;

create table if not exists staging.products (
  sku varchar primary key, name varchar, category varchar, list_price decimal(10, 2));
create table if not exists staging.orders (
  load_date date, order_id varchar, order_date date, customer_id varchar, sku varchar,
  qty integer, unit_price decimal(10, 2), warehouse varchar);
create table if not exists staging.inventory (
  load_date date, warehouse varchar, sku varchar, on_hand integer, reserved integer);
create table if not exists staging.shipments (
  load_date date, shipment_id varchar, order_id varchar, carrier varchar,
  shipped_at timestamp, delivered_at timestamp, status varchar);

create table if not exists ops.runs (
  run_date date primary key, status varchar, started_at timestamp, duration_ms integer);
create table if not exists ops.source_loads (
  run_date date, source varchar, file varchar, arrived_at timestamp, status varchar,
  rows_in integer, rows_loaded integer, rows_rejected integer);
create table if not exists ops.checks (
  run_date date, source varchar, check_name varchar, status varchar, detail varchar);
create table if not exists ops.rejected_rows (
  run_date date, source varchar, reason varchar, row_json varchar);
"""

MARTS = {
    "daily_sales": """
        select o.order_date, o.warehouse, p.category,
               count(distinct o.order_id) as orders, sum(o.qty) as units,
               round(sum(o.qty * o.unit_price), 2) as revenue
        from staging.orders o join staging.products p using (sku)
        group by all order by all""",
    "stock_cover": """
        with latest as (select max(load_date) as d from staging.inventory),
        sold as (
          select warehouse, sku, sum(qty) / 14.0 as per_day
          from staging.orders, latest
          where order_date > latest.d - interval 14 day and order_date <= latest.d
          group by all)
        select i.load_date as snapshot_date, i.warehouse, i.sku, p.name, p.category,
               i.on_hand, i.reserved, i.on_hand - i.reserved as available,
               round(coalesce(s.per_day, 0), 1) as sold_per_day,
               case when coalesce(s.per_day, 0) = 0 then null
                    else round((i.on_hand - i.reserved) / s.per_day, 1) end as days_of_cover
        from staging.inventory i join latest on i.load_date = latest.d
        join staging.products p using (sku)
        left join sold s using (warehouse, sku)
        order by days_of_cover nulls last""",
    "deliveries": """
        select cast(shipped_at as date) as ship_date, carrier,
               count(*) as shipments,
               count(*) filter (status = 'delivered') as on_time,
               count(*) filter (status = 'delivered late') as late,
               count(*) filter (status = 'in transit') as in_transit,
               round(count(*) filter (status = 'delivered')
                     / nullif(count(*) filter (status like 'delivered%'), 0), 4) as on_time_rate
        from staging.shipments group by all order by all""",
}


def connect(path: str | Path) -> duckdb.DuckDBPyConnection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(SCHEMA)
    if not con.execute("select count(*) from staging.products").fetchone()[0]:
        con.executemany("insert into staging.products values (?, ?, ?, ?)", PRODUCTS)
    return con


def load(con: duckdb.DuckDBPyConnection, source: str, day: date, rows: list[dict]) -> int:
    """Replace this day's rows for one source. Returns rows loaded."""
    con.execute(f"delete from staging.{source} where load_date = ?", [day])
    if not rows:
        return 0
    if source == "orders":
        data = [(day, r["order_id"], r["order_date"], r["customer_id"], r["sku"], int(r["qty"]),
                 r["unit_price"], r["warehouse"]) for r in rows]
    elif source == "inventory":
        data = [(day, r["warehouse"], r["sku"], int(r["on_hand"]), int(r.get("reserved") or 0)) for r in rows]
    else:
        data = [(day, r["shipment_id"], r["order_id"], r["carrier"], r["shipped_at"], r["delivered_at"] or None,
                 r["status"]) for r in rows]
    marks = ", ".join("?" * len(data[0]))
    con.executemany(f"insert into staging.{source} values ({marks})", data)
    return len(data)


def build_marts(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    out = {}
    for name, sql in MARTS.items():
        con.execute(f"create or replace table marts.{name} as {sql}")
        out[name] = con.execute(f"select count(*) from marts.{name}").fetchone()[0]
    return out


def record(con, day: date, status: str, started_at, duration_ms: int, sources: list[dict]) -> None:
    for table in ("runs", "source_loads", "checks", "rejected_rows"):
        con.execute(f"delete from ops.{table} where run_date = ?", [day])
    con.execute("insert into ops.runs values (?, ?, ?, ?)", [day, status, started_at, duration_ms])
    for s in sources:
        con.execute("insert into ops.source_loads values (?, ?, ?, ?, ?, ?, ?, ?)",
                    [day, s["name"], s["file"], s["arrived_at"], s["status"], s["rows_in"], s["rows_loaded"],
                     s["rows_rejected"]])
        con.executemany("insert into ops.checks values (?, ?, ?, ?, ?)",
                        [(day, s["name"], c["name"], c["status"], c["detail"]) for c in s["checks"]])
        if s["rejected"]:
            con.executemany("insert into ops.rejected_rows values (?, ?, ?, ?)",
                            [(day, s["name"], r["reason"], json.dumps(r["row"])) for r in s["rejected"]])


def recent_counts(con, source: str, before: date, weekend: bool, lag: int = 0, n: int = 8) -> list[int]:
    """Rows in from the last n good runs covering the same kind of day (weekday or weekend)."""
    return [r[0] for r in con.execute(
        """select rows_in from ops.source_loads
           where source = ? and run_date < ? and status != 'fail' and rows_in > 0
             and (dayofweek(run_date - ?::integer) in (0, 6)) = ?
           order by run_date desc limit ?""", [source, before, lag, weekend, n]).fetchall()]

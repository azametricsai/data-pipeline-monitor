# Data pipeline monitor

[![tests](https://github.com/azametricsai/data-pipeline-monitor/actions/workflows/tests.yml/badge.svg)](https://github.com/azametricsai/data-pipeline-monitor/actions/workflows/tests.yml)

A small daily data pipeline with the parts that usually get skipped: checks on every
file, a log of every run, and a health page that shows what loaded, what didn't and why.

The data is **sample data** for Halden Supply Co., a made-up wholesale distributor with two
warehouses (Mississauga and Hamilton) that sells groceries and household goods to small stores.
No real company, customer or order is in this repo.

## The sources

Each morning three systems drop a file in `landing/`, due by 6:00 AM:

| Source | Format | What's in it |
|---|---|---|
| Order system | CSV (`orders_<date>.csv`) | order lines: order, customer, SKU, quantity, price, warehouse |
| Warehouse system | JSON "API" snapshot (`inventory_<date>.json`) | stock on hand and reserved, per SKU and warehouse |
| Carrier | Excel (`shipments_<date>.xlsx`) | shipments of the previous day's orders, delivered on time or late |

Like real feeds, they don't always behave. On some days a file lands late, a column is renamed,
a handful of rows are broken (duplicates, negative quantities, unknown SKUs, blank customer IDs),
the stock snapshot is a day old, or the carrier sends nothing. Each day is seeded from its date,
so the same day always comes out the same and any day can be rebuilt.

## What a run does

1. **Extract** each day's file as it came (CSV, JSON or Excel), with the time it landed.
2. **Check** it before anything is loaded: did it arrive, was it on time, are the columns right,
   is the stock snapshot from today, is the row count normal for that kind of day (weekday or
   weekend), and are there blank required fields, duplicate rows or bad values (unknown SKU,
   zero or negative quantity). Each check is pass, warn or fail with a reason.
3. **Load** into DuckDB (`warehouse/halden.duckdb`): the good rows go to `staging.<source>`,
   bad rows go to `ops.rejected_rows` with the reason. A failed source is not loaded that day.
   Re-running a day replaces that day, so runs can be repeated safely.
4. **Rebuild the marts** from staging: `marts.daily_sales` (orders, units and revenue by day,
   warehouse and category), `marts.stock_cover` (days of stock left per SKU at the current
   selling rate) and `marts.deliveries` (on-time rate by carrier and day).
5. **Log the run**: `ops.runs`, `ops.source_loads` and `ops.checks`, plus one JSON per run in
   `warehouse/runs/`, which is what the health page reads.

```bash
pip install -e ".[dev]"
python -m pipeline_monitor backfill --start 2026-11-01 --end 2026-12-22 --sample
python -m pipeline_monitor run --date 2026-12-23 --sample
pytest
```

`--sample` writes that day's sample files to `landing/` first. Without it the pipeline reads
whatever is already there. A few lines of the backfill:

```
2026-11-22  ok    orders   140 | inventory    48 | shipments    47
2026-11-23  FAIL  orders     0 (missing column 'unit_price'; new column 'price') | inventory    48 | shipments    46
2026-11-24  WARN  orders   447 (1 row with a blank required field, set aside) | inventory    48 | shipments   148
2026-11-25  FAIL  orders   406 | inventory    48 | shipments     0 (shipments_2026-11-25.xlsx did not arrive)
2026-11-26  WARN  orders   500 (landed at 6:39 AM, due by 6:00 AM) | inventory    48 | shipments   135
```

Work in progress: the health page and the daily schedule are next.

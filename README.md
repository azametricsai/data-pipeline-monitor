# Data pipeline monitor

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

```bash
pip install -e ".[dev]"
python -c "from datetime import date; from pipeline_monitor.sources import write_day; print(write_day(date(2026, 12, 22), 'landing'))"
pytest
```

Work in progress: extract and checks, the DuckDB warehouse, the run log and the health page are next.

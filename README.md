# Data pipeline monitor

[![tests](https://github.com/azametricsai/data-pipeline-monitor/actions/workflows/tests.yml/badge.svg)](https://github.com/azametricsai/data-pipeline-monitor/actions/workflows/tests.yml)

A small daily data pipeline with the parts that usually get skipped: checks on every
file, a log of every run, and a health page that shows what loaded, what didn't and why.

The data is **sample data** for Halden Supply Co., a made-up wholesale distributor with two
warehouses (Mississauga and Hamilton) that sells groceries and household goods to small stores.
No real company, customer or order is in this repo.

**Live page:** https://azametricsai.github.io/data-pipeline-monitor/ (rebuilt every morning)

![The health page: latest run, a card per source, lineage from files to report tables, run history](docs/screenshot.png)

## The sources

Each morning three systems drop a file in `landing/`, due by 6:00 AM:

| Source | Format | What's in it |
|---|---|---|
| Order system | CSV (`orders_<date>.csv`) | order lines: order, customer, SKU, quantity, price, warehouse |
| Warehouse system | JSON "API" snapshot (`inventory_<date>.json`) | stock on hand and reserved, per SKU and warehouse |
| Carrier | Excel (`shipments_<date>.xlsx`) | shipments of the previous day's orders, delivered on time or late |

Like real feeds, they don't always behave. On some days a file lands late, a column is renamed,
a handful of rows are broken (duplicates, negative quantities, unknown SKUs, blank customer IDs),
the stock snapshot is a day old, or the carrier sends nothing. Stock sits around nine days of
demand, except for two or three items a week where a supplier is behind: they start the week
with about four days left and slip each day. Each day is seeded from its date,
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

## The health page

`python -m pipeline_monitor site` turns the run logs and the marts into a static page in `_site/`
(`python -m http.server -d _site` to look at it locally):

- **Latest run** in one line (all clean, loaded with warnings, or which source didn't load and why),
  with the share of clean runs, files on time, rows loaded and bad rows set aside.
- **A card per source**: when the file arrived against its 6:00 AM deadline, rows loaded against the usual
  for that kind of day, how current the data is, the problem on the latest file if any, and the last 14 runs as lights.
- **Where the data goes**: a lineage diagram from the three source files through staging to the report tables,
  coloured by the latest run; hover or tap a box to light up everything it comes from and feeds.
- **What the report tables hold**: sales per day, on-time rate by carrier and the lowest stock cover.
- **Run history**: a grid of every day and source, coloured passed / warning / not loaded, with the reason on hover or tap.
- **Rows loaded per day** for each source on its own scale, with the days that failed marked in red and closed days (Dec 25/26, Jan 1) left as a grey gap instead of a drop to zero.
- **When the files arrive**: arrival time of each file per day against the 6:00 AM cut-off, how many came on time, the usual time and the latest, and the days a file never came.
- **File columns**: the columns expected in each file, how many files matched, and every day one didn't, with a missing column and a new one shown as a likely rename (`unit_price` came in as `price`).
- **Checks that didn't pass**: every warning and failure, newest first, with the check's own reason; **CSV** downloads
  the rows shown (run date, source, result, reason, arrival, rows in / loaded / set aside) for a ticket or a spreadsheet.
- **A page per run** (`#run/2026-12-19`, or `#run/2026-12-19/orders` to jump to one source): every check of every
  file with its result, the rows set aside with the reason and the bad value marked, grouped counts per kind of problem,
  and the size of each report table after that run. Open it from any square in the run history, a light on a source
  card or a day in the problems table; ← and → step to the day before or after, Esc goes back. A file with a check
  that didn't pass gets a short **What to do** note (who to ask, and the command that runs the day again once the file
  is fixed); the notes are written by `site.next_steps` into each `runs/<date>.json`.

Light and dark themes, works on phones. Charts use [Apache ECharts](https://echarts.apache.org) (a copy is in `docs/vendor/`).
The page only reads `data/health.json` and `runs/<date>.json`; it never touches the warehouse.

## Using it on your own files

Leave out `--sample` and the pipeline reads whatever is in the landing folder:

```bash
python -m pipeline_monitor run --date 2027-01-04 --landing /mnt/drop --db warehouse/ops.duckdb
python -m pipeline_monitor site --db warehouse/ops.duckdb
```

- **File names and columns** are set per source in `SOURCES` in `src/pipeline_monitor/extract.py`:
  the name pattern (`{day}` is the run date), the columns expected, which columns make a row unique,
  which can't be blank, the deadline (`due`) and how many days back the file covers (`lag`).
- **Arrival time** comes from `_arrivals.json` in the landing folder if there is one (the sample writes it);
  otherwise it is the time the file was last written, which is what a shared drive or SFTP drop gives you.
- **Row counts** are compared with the same kind of day in the earlier runs, so the first week or two only
  build up the usual; nothing needs to be set by hand.
- **Closed days** (no orders expected) are in `CLOSED` in `checks.py`.
- The checks on SKUs use the product list in `sources.py`; with real data that would be read from the
  product master instead.

In production the `run` command goes on a scheduler (cron, Windows Task Scheduler or a GitHub Actions
workflow like `daily run`) a little after the files are due.

**Daily schedule:** the `daily run` workflow runs every morning at 6:20 AM Toronto time (and on every push):
it runs the pipeline on the sample sources up to that day, rebuilds the page and publishes it to GitHub Pages.

![The page of one run: every check per file and the rows set aside, with the bad value marked](docs/screenshot-run.png)

A run's page shows the first 40 rows set aside per file; the warehouse keeps all of them in `ops.rejected_rows`.

# Changelog

## Unreleased (planned as 1.0.0)

### Pipeline
- Sample source systems for **Halden Supply Co.** (made up, labelled sample): orders CSV, warehouse stock JSON
  snapshot and carrier shipments Excel, each day seeded from its date. About one day in three has trouble: a late
  file, a renamed column, bad rows, a stale stock snapshot or a missing carrier file. Closed days (Dec 25, Dec 26,
  Jan 1) come in empty.
- Checks before loading: arrived, on time (6:00 AM), columns, stock snapshot date, row count against the usual
  for weekdays or weekends, blanks, duplicates and bad values; more than 5% bad rows and the file is not loaded.
- DuckDB warehouse: staging per source (a re-run replaces the day), report tables `daily_sales`, `stock_cover`
  and `deliveries`, and `ops` tables for runs, loads, checks and rows set aside. One JSON log per run.
- `python -m pipeline_monitor run / backfill [--sample]`.
- Without an `_arrivals.json`, a file's arrival time is when it was last written, so a real drop folder works as is.

### Health page
- Latest-run verdict and tiles, a card per source (arrival, rows against usual, how current, last 14 runs),
  run history grid, rows loaded per day per source, and a table of checks that didn't pass (with a CSV download
  of the rows shown).
- Lineage diagram from the source files through staging to the report tables, coloured by the latest run.
- What the report tables hold: sales per day, on-time rate by carrier, lowest stock cover.
- When the files arrive: arrival time of each file per day against the 6:00 AM cut-off.
- File columns: expected columns per source and every day a file came in different.
- A page per run: every check per file with its reason, rows set aside with the bad value marked, report table
  sizes, and a short "What to do" note for each file with a problem.
- Closed days are shown as closed, not as late or missing.
- Light and dark themes, works on phones, keyboard friendly.

### Project
- GitHub Actions: tests on every push; the daily run (6:20 AM Toronto) rebuilds the sample history, the page,
  and publishes it to GitHub Pages.

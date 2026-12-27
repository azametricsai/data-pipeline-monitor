import csv
import json
from datetime import date, timedelta

from openpyxl import load_workbook

from pipeline_monitor.sources import ORDER_COLUMNS, incidents, write_day


def test_same_day_gives_the_same_files(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    write_day(date(2026, 12, 9), a)
    write_day(date(2026, 12, 9), b)
    for name in ["orders_2026-12-09.csv", "inventory_2026-12-09.json"]:
        assert (a / name).read_text() == (b / name).read_text()


def test_clean_day_has_all_three_files_on_time(tmp_path):
    day = date(2026, 12, 22)
    assert not any(vars(incidents(day)).values())
    arrivals = write_day(day, tmp_path)
    assert sorted(arrivals) == ["inventory_2026-12-22.json", "orders_2026-12-22.csv", "shipments_2026-12-22.xlsx"]
    assert all(t < "2026-12-22T06:00" for t in arrivals.values())
    with (tmp_path / "orders_2026-12-22.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == ORDER_COLUMNS and len(rows) > 300
    snapshot = json.loads((tmp_path / "inventory_2026-12-22.json").read_text())
    assert snapshot["as_of"].startswith("2026-12-22") and len(snapshot["records"]) == 48
    sheet = load_workbook(tmp_path / "shipments_2026-12-22.xlsx").active
    assert next(sheet.iter_rows(values_only=True))[0] == "shipment_id"


def test_bad_days_happen_but_not_too_often():
    days = [date(2026, 9, 1) + timedelta(n) for n in range(120)]
    bad = [d for d in days if any(vars(incidents(d)).values())]
    assert 15 < len(bad) < 50


def test_renamed_column_and_missing_file(tmp_path):
    write_day(date(2026, 11, 23), tmp_path)  # orders: unit_price came as "price"
    header = (tmp_path / "orders_2026-11-23.csv").read_text().splitlines()[0]
    assert "price" in header.split(",") and "unit_price" not in header
    arrivals = write_day(date(2026, 11, 25), tmp_path)  # carrier sent nothing
    assert "shipments_2026-11-25.xlsx" not in arrivals


def test_closed_on_christmas(tmp_path):
    write_day(date(2026, 12, 25), tmp_path)
    assert (tmp_path / "orders_2026-12-25.csv").read_text().strip() == ",".join(ORDER_COLUMNS)
    # The warehouse doesn't empty because the order desk is closed: stock follows the week's demand.
    stock = lambda d: sum(r["on_hand"] for r in json.loads((tmp_path / f"inventory_{d}.json").read_text())["records"])
    write_day(date(2026, 12, 23), tmp_path)
    assert stock("2026-12-25") > 0.6 * stock("2026-12-23")


def test_a_few_items_run_short_each_week(tmp_path):
    # Two or three items are low all week (a late supplier), the rest sit around nine days of demand.
    from pipeline_monitor.sources import _running_short
    for d in [date(2026, 12, 14), date(2026, 12, 17), date(2026, 12, 20)]:
        short = _running_short(d)
        assert 2 <= len(short) <= 3 and all(0.6 <= c < 5.3 for c in short.values())
    assert _running_short(date(2026, 12, 14)).keys() == _running_short(date(2026, 12, 20)).keys()
    assert _running_short(date(2026, 12, 14)).keys() != _running_short(date(2026, 12, 21)).keys()
    write_day(date(2026, 12, 17), tmp_path)
    records = json.loads((tmp_path / "inventory_2026-12-17.json").read_text())["records"]
    low = [r for r in records if (r["warehouse"], r["sku"]) in _running_short(date(2026, 12, 17))]
    assert all(r["on_hand"] >= r["reserved"] for r in low)

from datetime import date

import pytest

from pipeline_monitor.checks import FAIL, PASS, WARN, validate
from pipeline_monitor.extract import BY_NAME, extract
from pipeline_monitor.sources import write_day


def run(tmp_path, day: date, source: str, history=None):
    write_day(day, tmp_path)
    return validate(extract(BY_NAME[source], day, tmp_path), history)


def by_name(res):
    return {c.name: c for c in res.checks}


@pytest.mark.parametrize("source", ["orders", "inventory", "shipments"])
def test_clean_day_passes_everything(tmp_path, source):
    res = run(tmp_path, date(2026, 12, 22), source)
    assert res.status == PASS, [(c.name, c.detail) for c in res.checks if c.status != PASS]
    assert res.good and not res.rejected


def test_late_file_is_a_warning_and_still_loads(tmp_path):
    res = run(tmp_path, date(2026, 11, 26), "orders")  # landed 6:39 AM
    assert by_name(res)["on time"].status == WARN
    assert "6:39 AM" in by_name(res)["on time"].detail
    assert res.good


def test_renamed_column_fails_and_says_which(tmp_path):
    res = run(tmp_path, date(2026, 11, 23), "orders")
    check = by_name(res)["schema"]
    assert check.status == FAIL
    assert check.detail == "missing column 'unit_price'; new column 'price'"
    assert not res.good


def test_missing_file_fails(tmp_path):
    res = run(tmp_path, date(2026, 11, 25), "shipments")
    assert res.status == FAIL and "did not arrive" in res.checks[0].detail


def test_stale_snapshot_fails(tmp_path):
    res = run(tmp_path, date(2026, 12, 1), "inventory")
    assert by_name(res)["fresh"].detail == "snapshot is from Nov 30, not Dec 1"


def test_bad_rows_are_set_aside_with_a_reason(tmp_path):
    res = run(tmp_path, date(2026, 12, 3), "orders")  # 8 rows broken on purpose
    assert res.status == WARN
    assert 1 <= len(res.rejected) <= 8
    reasons = {r for _, r in res.rejected}
    assert all(r.startswith(("blank", "duplicate", "unknown SKU", "quantity")) for r in reasons)


def test_row_count_against_the_usual(tmp_path):
    res = run(tmp_path, date(2026, 12, 22), "orders", history=[2000, 2100, 1900])
    assert by_name(res)["row count"].status == WARN
    assert "usually about 2,000" in by_name(res)["row count"].detail


def test_closed_day_with_no_orders_is_fine(tmp_path):
    res = run(tmp_path, date(2026, 12, 25), "orders")
    assert by_name(res)["row count"].detail == "closed Dec 25, no orders expected"
    assert res.status == PASS


def test_too_many_bad_rows_stops_the_file(tmp_path):
    write_day(date(2026, 12, 22), tmp_path)
    ex = extract(BY_NAME["orders"], date(2026, 12, 22), tmp_path)
    for row in ex.rows[:100]:
        row["customer_id"] = ""
    res = validate(ex)
    assert by_name(res)["rejected share"].status == FAIL and not res.good


def test_without_a_manifest_the_file_time_is_the_arrival(tmp_path):
    import os
    from datetime import datetime

    day = date(2026, 12, 22)
    write_day(day, tmp_path)
    (tmp_path / "_arrivals.json").unlink()
    path = tmp_path / f"orders_{day.isoformat()}.csv"
    landed = datetime(2026, 12, 22, 6, 48)
    os.utime(path, (landed.timestamp(), landed.timestamp()))
    ex = extract(BY_NAME["orders"], day, tmp_path)
    assert ex.arrived_at == landed
    check = by_name(validate(ex))["on time"]
    assert check.status == WARN and "6:48 AM" in check.detail

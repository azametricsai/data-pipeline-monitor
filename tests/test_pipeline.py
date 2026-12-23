import json
from datetime import date

import duckdb
import pytest

from pipeline_monitor.__main__ import main
from pipeline_monitor.pipeline import backfill, run_day


@pytest.fixture(scope="module")
def two_weeks(tmp_path_factory):
    root = tmp_path_factory.mktemp("run")
    kw = dict(landing=root / "landing", db=root / "wh.duckdb", runs=root / "runs", sample=True)
    logs = backfill(date(2026, 11, 16), date(2026, 11, 29), **kw)
    return root, kw, {log["run_date"]: log for log in logs}


def sources(log):
    return {s["name"]: s for s in log["sources"]}


def test_every_day_gets_a_run_log(two_weeks):
    root, _, logs = two_weeks
    assert len(logs) == 14
    assert sorted(p.stem for p in (root / "runs").glob("*.json")) == sorted(logs)
    saved = json.loads((root / "runs" / "2026-11-20.json").read_text())
    assert saved["status"] == "pass" and saved["scheduled_for"] == "2026-11-20T06:15"


def test_failed_source_is_not_loaded_but_the_others_are(two_weeks):
    _, _, logs = two_weeks
    day = sources(logs["2026-11-23"])  # orders came with a renamed column
    assert day["orders"]["status"] == "fail" and day["orders"]["rows_loaded"] == 0
    assert day["inventory"]["rows_loaded"] == 48
    assert logs["2026-11-23"]["status"] == "fail"


def test_warehouse_matches_the_logs(two_weeks):
    root, _, logs = two_weeks
    con = duckdb.connect(str(root / "wh.duckdb"), read_only=True)
    loaded = sum(sources(log)["orders"]["rows_loaded"] for log in logs.values())
    assert con.execute("select count(*) from staging.orders").fetchone()[0] == loaded
    rejected = sum(sources(log)["orders"]["rows_rejected"] for log in logs.values() if sources(log)["orders"]["status"] != "fail")
    assert con.execute("select count(*) from ops.rejected_rows where source = 'orders'").fetchone()[0] >= rejected
    assert con.execute("select count(*) from ops.runs").fetchone()[0] == 14
    revenue = con.execute("select sum(revenue) from marts.daily_sales").fetchone()[0]
    lines = con.execute("select sum(qty * unit_price) from staging.orders").fetchone()[0]
    assert round(float(revenue), 2) == round(float(lines), 2)
    assert 0.8 < con.execute("select sum(on_time) / sum(on_time + late) from marts.deliveries").fetchone()[0] < 1


def test_running_a_day_again_replaces_it(two_weeks):
    root, kw, logs = two_weeks
    con = duckdb.connect(str(kw["db"]))
    before = con.execute("select count(*) from staging.orders").fetchone()[0]
    con.close()
    run_day(date(2026, 11, 24), **kw)
    con = duckdb.connect(str(kw["db"]), read_only=True)
    assert con.execute("select count(*) from staging.orders").fetchone()[0] == before
    assert con.execute("select count(*) from ops.runs where run_date = '2026-11-24'").fetchone()[0] == 1


def test_command_line(tmp_path, capsys):
    assert main(["run", "--date", "2026-11-25", "--sample", "--landing", str(tmp_path / "l"),
                 "--db", str(tmp_path / "w.duckdb"), "--runs", str(tmp_path / "r")]) == 0
    out = capsys.readouterr().out
    assert out.startswith("2026-11-25  FAIL") and "shipments_2026-11-25.xlsx did not arrive" in out

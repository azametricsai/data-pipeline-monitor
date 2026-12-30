import json
from datetime import date, datetime

import pytest

from pipeline_monitor.pipeline import backfill
from pipeline_monitor.site import build


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    root = tmp_path_factory.mktemp("site")
    kw = dict(landing=root / "landing", db=root / "wh.duckdb", runs=root / "runs", sample=True)
    logs = backfill(date(2026, 11, 20), date(2026, 11, 27), **kw)
    health = build(kw["runs"], kw["db"], root / "out", now=datetime(2026, 11, 27, 6, 20))
    return root / "out", health, {l["run_date"]: l for l in logs}


def test_one_summary_per_run_in_date_order(site):
    out, health, logs = site
    assert [r["date"] for r in health["runs"]] == sorted(logs)
    assert sum(health["counts"].values()) == len(logs)
    assert json.loads((out / "data" / "health.json").read_text()) == health
    assert sorted(p.stem for p in (out / "runs").glob("*.json")) == sorted(logs)
    for page in ("index.html", "app.js", "style.css", "vendor/echarts.min.js"):
        assert (out / page).exists(), page


def test_summary_names_the_problem(site):
    _, health, _ = site
    day = next(r for r in health["runs"] if r["date"] == "2026-11-23")
    assert day["status"] == "fail"
    assert day["sources"]["orders"]["issue"] == "missing column 'unit_price'; new column 'price'"
    assert day["sources"]["inventory"]["issue"] is None


def test_freshness_counts_runs_since_the_last_load(site):
    _, health, logs = site
    for name, f in health["freshness"].items():
        assert f["last_loaded_run"] <= max(logs)
        assert f["runs_behind"] == sum(d > f["last_loaded_run"] for d in logs)
    assert health["freshness"]["shipments"]["data_through"] < health["freshness"]["shipments"]["last_loaded_run"]


def test_marts_and_lineage_match(site):
    _, health, _ = site
    m = health["marts"]
    assert set(m["rows"]) == {"daily_sales", "stock_cover", "deliveries"}
    assert m["daily_sales"] and all(d["revenue"] > 0 for d in m["daily_sales"])
    rates = [d["on_time_rate"] for d in m["deliveries"]]
    assert all(0 < r <= 1 for r in rates)
    ids = {n["id"] for n in health["lineage"]["nodes"]}
    assert all(a in ids and b in ids for a, b in health["lineage"]["edges"])
    assert {n["layer"] for n in health["lineage"]["nodes"]} == {"source", "staging", "mart"}


def test_lineage_shows_the_latest_run(site):
    _, health, logs = site
    lin = health["lineage"]
    latest = logs[max(logs)]
    assert lin["run"] == latest["run_date"]
    node = {n["id"]: n for n in lin["nodes"]}
    for s in latest["sources"]:
        assert node[f"file:{s['name']}"]["status"] == s["status"]
        assert node[f"staging.{s['name']}"]["status"] == s["status"]
    for n in lin["nodes"]:
        assert n["status"] in ("pass", "warn", "fail") and n["note"]
        if n["layer"] == "mart":
            inputs = [a for a, b in lin["edges"] if b == n["id"]]
            if any(node[a]["status"] == "fail" for a in inputs):
                assert n["status"] == "warn" and "without today's" in n["note"]
            else:
                assert n["status"] != "fail"
            assert n["rows"] == health["marts"]["rows"][n["id"].split(".", 1)[1]]


def test_a_failed_input_marks_the_mart(site):
    _, health, logs = site
    from pipeline_monitor.site import lineage
    day = logs["2026-11-23"]  # orders file arrived with a renamed column
    assert day["status"] == "fail"
    # Any earlier warehouse state will do for the counts; only the statuses are under test here.
    db = site[0].parent / "wh.duckdb"
    node = {n["id"]: n for n in lineage(day, db)["nodes"]}
    assert node["staging.orders"]["status"] == "fail"
    assert node["marts.daily_sales"]["status"] == "warn"
    assert node["marts.daily_sales"]["note"] == "rebuilt without today's orders"


def test_no_runs_is_a_clear_error(tmp_path):
    with pytest.raises(SystemExit, match="no run logs"):
        build(tmp_path, tmp_path / "x.duckdb", tmp_path / "out")


def test_closed_days_are_not_missed_loads(tmp_path):
    # Dec 25 and 26: the order system and carrier send empty files. Not a missed load, so 0 runs behind.
    kw = dict(landing=tmp_path / "landing", db=tmp_path / "wh.duckdb", runs=tmp_path / "runs", sample=True)
    backfill(date(2026, 12, 21), date(2026, 12, 26), **kw)
    health = build(kw["runs"], kw["db"], tmp_path / "out", now=datetime(2026, 12, 26, 6, 20))
    last = health["runs"][-1]["sources"]
    assert last["orders"]["rows_in"] == 0 and last["orders"]["status"] == "pass"
    assert health["freshness"]["orders"]["runs_behind"] == 0
    assert health["freshness"]["orders"]["last_loaded_run"] == "2026-12-24"


def test_column_changes_list_the_renamed_column(site):
    _, health, logs = site
    cols = {c["name"]: c for c in health["columns"]}
    assert [c["name"] for c in health["columns"]] == ["orders", "inventory", "shipments"]
    orders = cols["orders"]
    assert orders["files"] == len(logs)
    assert orders["matched"] == orders["files"] - len(orders["changes"])
    nov23 = next(c for c in orders["changes"] if c["date"] == "2026-11-23")
    assert nov23 == {"date": "2026-11-23", "status": "fail", "missing": ["unit_price"], "extra": ["price"],
                     "renamed": ["unit_price", "price"]}
    # a file that never came isn't counted as a file with the expected columns
    missed = sum(1 for l in logs.values() for s in l["sources"] if s["name"] == "shipments" and s["columns"] is None)
    assert cols["shipments"]["files"] == len(logs) - missed


def test_next_steps_follow_the_checks_that_did_not_pass():
    from pipeline_monitor.site import next_steps

    src = {"system": "Warehouse system", "checks": [
        {"name": "arrived", "status": "pass", "detail": ""},
        {"name": "fresh", "status": "fail", "detail": "snapshot is from Dec 29, not Dec 30"},
    ]}
    steps = next_steps(src, "2026-12-30")
    assert len(steps) == 1
    assert "warehouse system team" in steps[0]
    assert "`python -m pipeline_monitor run --date 2026-12-30`" in steps[0]
    ok = {"system": "Carrier", "checks": [{"name": "arrived", "status": "pass", "detail": ""}]}
    assert next_steps(ok, "2026-12-30") == []
    late = {"system": "Carrier", "checks": [{"name": "arrived", "status": "pass", "detail": ""},
                                            {"name": "on time", "status": "warn", "detail": ""}]}
    assert next_steps(late, "2026-12-28")[0].startswith("Loaded, only late")

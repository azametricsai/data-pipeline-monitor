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


def test_no_runs_is_a_clear_error(tmp_path):
    with pytest.raises(SystemExit, match="no run logs"):
        build(tmp_path, tmp_path / "x.duckdb", tmp_path / "out")

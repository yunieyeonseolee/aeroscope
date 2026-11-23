"""Loader against PostgreSQL (skipped unless TEST_DATABASE_URL is reachable).
WARNING: drops and recreates the `public` schema of the test database."""

from __future__ import annotations

import os
from datetime import date

import pytest
from dotenv import load_dotenv
from sqlalchemy import text

from aeroscope.download import register_local
from aeroscope.load import Loader

from ..conftest import ROOT, make_zip, row

load_dotenv(ROOT / ".env")
URL = os.getenv("TEST_DATABASE_URL")
SEP = date(2026, 9, 1)
pytestmark = pytest.mark.postgres


@pytest.fixture(scope="module")
def eng():
    if not URL or "test" not in URL.rsplit("/", 1)[-1]:
        pytest.skip("TEST_DATABASE_URL not set to a *test* database")
    from sqlalchemy.exc import OperationalError

    from aeroscope import db

    e = db.engine(URL)
    try:
        with e.begin() as cx:
            cx.exec_driver_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    except OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable: {exc.orig}")
    db.upgrade(URL)
    db.apply_views(e)
    return e


def q(eng, sql, **p):
    with eng.connect() as cx:
        return cx.execute(text(sql), p).all()


def info_for(tmp_path, name, rows):
    return register_local(make_zip(rows, tmp_path / name), "https://example.test/" + name)


def test_load_skip_revise_and_fail(eng, cfg, tmp_path, good_rows):
    from aeroscope import db

    loader = Loader(eng, cfg)
    run = loader.start_run("test")

    first = loader.load_month(run, SEP, info_for(tmp_path, "v1.zip", good_rows + [row(Origin="ZZZZ", Flight_Number_Reporting_Airline="9")]))
    assert first.status == "loaded" and first.rows_loaded == 4 and first.rows_rejected == 1
    assert q(eng, "SELECT count(*) FROM flights")[0][0] == 4
    assert q(eng, "SELECT error_code FROM quarantine WHERE severity = 'error'")[0][0] == "BAD_AIRPORT_CODE"
    assert q(eng, "SELECT tail_number FROM flights WHERE carrier = 'G4'")[0][0] == "N327NV"

    # Same bytes again -> skipped, nothing written.
    again = loader.load_month(run, SEP, info_for(tmp_path, "v1.zip", good_rows + [row(Origin="ZZZZ", Flight_Number_Reporting_Airline="9")]))
    assert again.status == "skipped" and q(eng, "SELECT count(*) FROM source_files")[0][0] == 1

    # BTS publishes a revised file -> month replaced atomically, old file superseded, quarantine replaced.
    revised = loader.load_month(run, SEP, info_for(tmp_path, "v2.zip", good_rows[:2]))
    assert revised.status == "loaded" and revised.file_id != first.file_id
    assert q(eng, "SELECT count(*) FROM flights")[0][0] == 2
    assert {r.status for r in q(eng, "SELECT status FROM source_files")} == {"loaded", "superseded"}
    assert q(eng, "SELECT count(*) FROM quarantine q JOIN source_files f USING (file_id) WHERE f.status = 'loaded' AND q.severity = 'error'")[0][0] == 0

    # A corrupt download never touches the loaded month.
    bad = tmp_path / "bad.zip"
    bad.write_text("<html>503</html>")
    failed = loader.load_month(run, SEP, register_local(bad, "https://example.test/bad.zip"))
    assert failed.status == "failed" and q(eng, "SELECT count(*) FROM flights")[0][0] == 2
    assert q(eng, "SELECT status, message FROM source_files WHERE status = 'failed'")[0].message.startswith(str(bad))

    assert loader.finish_run(run, [first, again, revised, failed]) == "partial"
    db.refresh_views(eng)


def test_views_compute_dot_definitions(eng, cfg, tmp_path, good_rows):
    from aeroscope import db

    loader = Loader(eng, cfg)
    run = loader.start_run("test-views")
    loader.load_month(run, SEP, info_for(tmp_path, "v3.zip", good_rows), force=True)
    db.refresh_views(eng)
    m = q(eng, "SELECT scheduled, completed, arr_on_time, cancelled, otp, cancel_rate FROM v_monthly_trend")[0]
    # 4 scheduled: 1 cancelled, 3 completed, of which 1 arrived 15+ late -> OTP 2/3
    assert (m.scheduled, m.completed, m.arr_on_time, m.cancelled) == (4, 3, 2, 1)
    assert float(m.otp) == round(2 / 3, 4) and float(m.cancel_rate) == 0.25
    causes = q(eng, "SELECT nas_min, total_delay_min FROM v_delay_causes_carrier WHERE carrier = 'DL'")[0]
    assert (causes.nas_min, causes.total_delay_min) == (20, 20)
    assert q(eng, "SELECT city FROM airports WHERE airport = 'MCO'")[0][0] == "Orlando, FL"
    assert q(eng, "SELECT name FROM carriers WHERE carrier = 'G4'")[0][0] == "Allegiant Air"


def test_export_csvs_and_workbook(eng, cfg, tmp_path):
    from openpyxl import load_workbook

    from aeroscope.export import build_workbook, export_csvs

    cfg = cfg.model_copy(update={"reporting": cfg.reporting.model_copy(update={"min_flights_for_ranking": 1})})
    frames = export_csvs(eng, tmp_path / "exports", cfg)
    assert (tmp_path / "exports" / "carrier_summary.csv").exists()
    wb = load_workbook(build_workbook(frames, tmp_path / "wb.xlsx", cfg))
    assert wb.sheetnames == ["README", "Monthly_Trend", "Carrier_Scorecard", "Airports", "Time_Patterns", "Delay_Causes",
                             "Distance", "Routes", "Data_Quality", "Carrier_Month_Data", "Lookups"]
    cs = wb["Carrier_Scorecard"]
    header = [c.value for c in cs[1]]
    first = {h: cs.cell(2, i + 1).value for i, h in enumerate(header)}
    assert first["completed_sumifs"].startswith("=SUMIFS(Carrier_Month_Data!")
    assert first["rank"].startswith("=RANK(") and first["reconciled"].startswith("=AND(")
    assert wb["Airports"]["B2"].value.startswith("=_xlfn.XLOOKUP(")
    assert "public domain" in wb["README"]["A2"].value

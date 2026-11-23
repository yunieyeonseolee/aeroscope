from datetime import date

import pytest

from aeroscope.bts import normalize_tail, read_month
from aeroscope.errors import BadFileError
from aeroscope.validate import validate

from ..conftest import BASE, DELAYED, make_zip, row

SEP = date(2026, 9, 1)


def load(tmp_path, rows):
    return read_month(make_zip(rows, tmp_path / "m.zip"))


def test_parse_types_and_derived_fields(tmp_path, good_rows):
    df = load(tmp_path, good_rows)
    assert len(df) == 4
    r = df.iloc[1]
    assert r.flight_date == date(2026, 9, 10) and r.arr_delay == 20 and bool(r.arr_del15) is True
    assert r.dep_hour == 16 and r.nas_delay == 20
    import pandas as pd

    assert df.iloc[2].cancelled and df.iloc[2].cancellation_code == "B" and pd.isna(df.iloc[2].dep_time)
    assert df.iloc[3].tail_number == "N327NV"  # Allegiant tails are stored without the N prefix
    assert list(df["row_number"]) == [2, 3, 4, 5]


def test_normalize_tail():
    import pandas as pd

    s = normalize_tail(pd.Series(["327NV", "N699DL", "", None, " n12ab "]))
    assert s.tolist()[:2] == ["N327NV", "N699DL"] and s.isna().tolist()[2:4] == [True, True]
    assert s.tolist()[4] == "N12AB"


def test_real_shaped_file_is_all_valid(tmp_path, cfg, good_rows):
    r = validate(load(tmp_path, good_rows), SEP, cfg.validation)
    assert len(r.valid) == 4 and r.error_counts == {}
    assert r.warning_counts == {"MISSING_TAIL": 1}  # the cancelled WN row has no tail


@pytest.mark.parametrize("changes, code", [
    ({"Origin": "AT1L"}, "BAD_AIRPORT_CODE"),
    ({"Dest": "ATL"}, "SAME_ORIGIN_DEST"),
    ({"FlightDate": "2026-10-01"}, "DATE_OUTSIDE_FILE"),
    ({"FlightDate": "not-a-date"}, "DATE_OUTSIDE_FILE"),
    ({"CRSDepTime": "1275"}, "BAD_SCHEDULED_TIME"),
    ({"CRSArrTime": "2500"}, "BAD_SCHEDULED_TIME"),
    ({"Distance": "0"}, "BAD_DISTANCE"),
    ({"Distance": "9999"}, "BAD_DISTANCE"),
    ({"Cancelled": "1.00", "CancellationCode": ""}, "BAD_CANCEL_CODE"),
    ({"CancellationCode": "B"}, "BAD_CANCEL_CODE"),
    ({"ArrDelay": "", "ArrDel15": ""}, "MISSING_ARRIVAL"),
    ({"ArrDelay": "30.00", "ArrDel15": "0.00"}, "INCONSISTENT_DEL15"),
    ({"ArrDel15": ""}, "INCONSISTENT_DEL15"),
    ({"Reporting_Airline": ""}, "MISSING_KEY_FIELD"),
])
def test_error_rules_quarantine_the_row(tmp_path, cfg, changes, code):
    r = validate(load(tmp_path, [row(), row(Flight_Number_Reporting_Airline="999", **changes)]), SEP, cfg.validation)
    assert len(r.valid) == 1
    assert r.error_counts == {code: 1}
    q = r.quarantine[r.quarantine.severity == "error"].iloc[0]
    assert q.error_code == code and q.row_number == 3 and q.details["flight_number"] in ("999", "")


def test_duplicate_key_keeps_first(tmp_path, cfg):
    r = validate(load(tmp_path, [row(), row(TaxiOut="20.00")]), SEP, cfg.validation)
    assert len(r.valid) == 1 and r.error_counts == {"DUPLICATE_KEY": 1}
    assert r.valid.iloc[0].taxi_out == 14


def test_cause_sum_mismatch_is_a_warning(tmp_path, cfg):
    r = validate(load(tmp_path, [row(**{**DELAYED, "NASDelay": "5.00"})]), SEP, cfg.validation)
    assert len(r.valid) == 1 and r.warning_counts == {"CAUSE_SUM_MISMATCH": 1}


def test_diverted_flight_without_arrival_is_valid(tmp_path, cfg):
    r = validate(load(tmp_path, [row(Diverted="1.00", ArrDelay="", ArrDel15="", ArrTime="")]), SEP, cfg.validation)
    assert len(r.valid) == 1


def test_bad_zip_and_wrong_columns(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_text("<html>Service Unavailable</html>")
    with pytest.raises(BadFileError, match="not a valid zip"):
        read_month(bad)
    import zipfile

    with zipfile.ZipFile(tmp_path / "cols.zip", "w") as zf:
        zf.writestr("x.csv", "a,b\n1,2\n")
    with pytest.raises(BadFileError, match="expected columns"):
        read_month(tmp_path / "cols.zip")

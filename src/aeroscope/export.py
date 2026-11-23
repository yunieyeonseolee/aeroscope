"""Reporting CSVs (Power BI / Power Query contract) and the analyst workbook.

Excel holds at most 1,048,576 rows, so the workbook carries the aggregate
tables (not raw flights). Count columns are kept next to every rate so
Excel formulas can recompute the rates and reconcile them with SQL.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from sqlalchemy import Engine

from aeroscope.config import AeroConfig


def queries(cfg: AeroConfig) -> dict[str, str]:
    m = cfg.reporting.min_flights_for_ranking
    return {
        "window": "SELECT * FROM v_window",
        "monthly_trend": "SELECT * FROM v_monthly_trend ORDER BY month",
        "carrier_month": "SELECT * FROM v_carrier_scorecard ORDER BY month, carrier",
        "carrier_summary": """
            SELECT carrier, carrier_name, carrier_type, sum(scheduled) AS scheduled, sum(completed) AS completed,
                   sum(arr_on_time) AS arr_on_time, sum(cancelled) AS cancelled,
                   round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
                   round(sum(cancelled)::numeric / sum(scheduled), 4) AS cancel_rate
            FROM v_carrier_scorecard GROUP BY carrier, carrier_name, carrier_type ORDER BY otp DESC""",
        "airport_departures": f"SELECT * FROM v_airport_departures WHERE scheduled >= {m} ORDER BY dep_delay_rate DESC",
        "airport_arrivals": f"SELECT * FROM v_airport_arrivals WHERE scheduled >= {m} ORDER BY arr_otp",
        "hour_of_day": "SELECT * FROM v_hour_of_day ORDER BY dep_hour",
        "weekday": "SELECT * FROM v_weekday ORDER BY day_of_week",
        "delay_causes_carrier": "SELECT * FROM v_delay_causes_carrier ORDER BY total_delay_min DESC",
        "delay_causes_airport": f"SELECT * FROM v_delay_causes_airport WHERE scheduled >= {m} ORDER BY total_delay_min DESC",
        "distance_bands": """SELECT * FROM v_distance_bands
            ORDER BY array_position(ARRAY['0-499','500-999','1000-1499','1500-1999','2000+'], distance_band)""",
        "route_ranking": f"SELECT * FROM v_route_ranking WHERE scheduled >= {m} ORDER BY otp",
        "file_health": "SELECT period, file_id, status, rows_read, rows_loaded, rows_rejected, reject_rate, "
                       "error_counts::text AS error_counts, warning_counts::text AS warning_counts, bytes, sha256, "
                       "last_modified, loaded_at FROM v_file_health",
        "quarantine_summary": "SELECT * FROM v_quarantine_summary ORDER BY period, severity, rows_n DESC",
        "airports": "SELECT airport, city, state, state_name, bts_airport_id FROM airports ORDER BY airport",
        "carriers": "SELECT * FROM carriers ORDER BY carrier",
    }


def export_csvs(eng: Engine, out_dir: str | Path, cfg: AeroConfig) -> dict[str, pd.DataFrame]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    frames = {}
    with eng.connect() as cx:
        for name, sql in queries(cfg).items():
            df = pd.read_sql_query(sql, cx)
            df.to_csv(out / f"{name}.csv", index=False)
            frames[name] = df
    return frames


HEADER_FILL, HEADER_FONT = PatternFill("solid", fgColor="16324F"), Font(bold=True, color="FFFFFF")
RED, GREEN = PatternFill("solid", fgColor="F8D7DA"), PatternFill("solid", fgColor="D4EDDA")
PCT, NUM, MIN = "0.0%", "#,##0", "0.0"


def _safe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in df.columns:
        if isinstance(df[c].dtype, pd.DatetimeTZDtype):
            df[c] = df[c].dt.tz_convert("UTC").dt.tz_localize(None)
    return df.astype(object).where(df.notna(), None)


def _table(ws, df: pd.DataFrame, name: str, top: int = 1, left: int = 1, formats: dict[str, str] | None = None) -> tuple[int, int]:
    df = _safe(df)
    for j, col in enumerate(df.columns, left):
        c = ws.cell(top, j, col)
        c.fill, c.font = HEADER_FILL, HEADER_FONT
        ws.column_dimensions[get_column_letter(j)].width = max(11, min(32, len(str(col)) + 3))
    for i, r in enumerate(df.itertuples(index=False), top + 1):
        for j, v in enumerate(r, left):
            cell = ws.cell(i, j, float(v) if hasattr(v, "is_finite") else v)  # Decimal -> float for Excel
            fmt = (formats or {}).get(df.columns[j - left])
            if fmt:
                cell.number_format = fmt
    last = top + max(len(df), 1)
    t = Table(displayName=name, ref=f"{get_column_letter(left)}{top}:{get_column_letter(left + len(df.columns) - 1)}{last}")
    t.tableStyleInfo = TableStyleInfo(name="TableStyleMedium9", showRowStripes=True)
    ws.add_table(t)
    return top + 1, last


def _col(df: pd.DataFrame, name: str, left: int = 1) -> str:
    return get_column_letter(list(df.columns).index(name) + left)


def build_workbook(frames: dict[str, pd.DataFrame], path: str | Path, cfg: AeroConfig) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    win = frames["window"].iloc[0]
    rate_fmt = {"otp": PCT, "cancel_rate": PCT, "dep_delay_rate": PCT, "arr_otp": PCT, "reject_rate": "0.000%",
                "scheduled": NUM, "completed": NUM, "arr_on_time": NUM, "cancelled": NUM}

    # README --------------------------------------------------------------
    ws = wb.active
    ws.title = "README"
    lines = [
        ("AeroScope: US domestic flight operations", Font(bold=True, size=16)),
        (f"Source: US DOT Bureau of Transportation Statistics, Airline On-Time Performance (public domain). "
         f"Flights {win.first_date} to {win.last_date}: {int(win.scheduled):,} scheduled flights by reporting carriers.", None),
        (f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC from PostgreSQL materialised views.", None),
        ("", None),
        ("Definitions (DOT)", Font(bold=True)),
        ("OTP = completed flights arriving less than 15 min late / completed flights (cancelled and diverted excluded).", None),
        ("Cancellation rate = cancelled / scheduled. Delay minutes by cause cover flights that arrived 15+ min late.", None),
        (f"Rankings exclude airports and routes with fewer than {cfg.reporting.min_flights_for_ranking} scheduled flights in the window.", None),
        ("Carriers are reporting (operating) carriers. Regional carriers (MQ, OH, OO, YX, 9E) fly for mainline brands.", None),
        ("", None),
        ("Sheets", Font(bold=True)),
        ("Monthly_Trend: OTP and cancellations by month; Excel recomputes OTP from counts (reconciled column).", None),
        ("Carrier_Scorecard: window totals per carrier with SUMIFS/RANK/XLOOKUP, plus a month x carrier OTP matrix.", None),
        ("Airports: worst departure-delay airports (min volume), with city via XLOOKUP.", None),
        ("Time_Patterns: hour of day and weekday. Delay_Causes: minutes by cause per carrier and airport.", None),
        ("Distance: distance bands. Routes: least and most punctual routes. Data_Quality: file provenance and quarantine.", None),
        ("", None),
        ("Refresh: python -m aeroscope ingest && python -m aeroscope export (CSV contract in reports/exports/).", None),
    ]
    for i, (t, f) in enumerate(lines, 1):
        c = ws.cell(i, 1, t)
        if f:
            c.font = f
    ws.column_dimensions["A"].width = 130

    # Monthly_Trend --------------------------------------------------------
    ws = wb.create_sheet("Monthly_Trend")
    mt = frames["monthly_trend"].copy()
    mt["month"] = pd.to_datetime(mt["month"]).dt.strftime("%Y-%m")
    mt["otp_excel"] = None
    mt["reconciled"] = None
    r0, r1 = _table(ws, mt, "tblMonthly", formats=rate_fmt | {"otp_excel": PCT})
    C = lambda n: _col(mt, n)  # noqa: E731
    for r in range(r0, r1 + 1):
        ws[f"{C('otp_excel')}{r}"] = f"={C('arr_on_time')}{r}/{C('completed')}{r}"
        ws[f"{C('otp_excel')}{r}"].number_format = PCT
        ws[f"{C('reconciled')}{r}"] = f"=ABS({C('otp_excel')}{r}-{C('otp')}{r})<0.00006"
    tot = r1 + 2
    ws.cell(tot, 1, "Window total").font = Font(bold=True)
    for n in ("scheduled", "completed", "arr_on_time", "cancelled"):
        ws[f"{C(n)}{tot}"] = f"=SUM({C(n)}{r0}:{C(n)}{r1})"
        ws[f"{C(n)}{tot}"].number_format = NUM
    ws[f"{C('otp_excel')}{tot}"] = f"={C('arr_on_time')}{tot}/{C('completed')}{tot}"
    ws[f"{C('otp_excel')}{tot}"].number_format = PCT
    ws.conditional_formatting.add(f"{C('reconciled')}{r0}:{C('reconciled')}{r1}", CellIsRule(operator="equal", formula=["FALSE"], fill=RED))
    ws.conditional_formatting.add(f"{C('reconciled')}{r0}:{C('reconciled')}{r1}", CellIsRule(operator="equal", formula=["TRUE"], fill=GREEN))
    ch = LineChart()
    ch.title, ch.y_axis.title, ch.height, ch.width = "On-time performance by month", "OTP", 8, 18
    ch.add_data(Reference(ws, min_col=list(mt.columns).index("otp") + 1, min_row=r0 - 1, max_row=r1), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=1, min_row=r0, max_row=r1))
    ws.add_chart(ch, f"A{tot + 3}")

    # Carrier_Scorecard ---------------------------------------------------
    ws = wb.create_sheet("Carrier_Scorecard")
    cm = frames["carrier_month"].copy()
    cm["month"] = pd.to_datetime(cm["month"]).dt.strftime("%Y-%m")
    data_ws = wb.create_sheet("Carrier_Month_Data")
    d0, d1 = _table(data_ws, cm[["month", "carrier", "scheduled", "completed", "arr_on_time", "cancelled", "otp"]], "tblCarrierMonth",
                    formats=rate_fmt)
    rng = lambda n: f"Carrier_Month_Data!${_col(cm[['month','carrier','scheduled','completed','arr_on_time','cancelled','otp']], n)}${d0}:${_col(cm[['month','carrier','scheduled','completed','arr_on_time','cancelled','otp']], n)}${d1}"  # noqa: E731
    cs = frames["carrier_summary"][["carrier", "carrier_name", "carrier_type", "scheduled", "completed", "arr_on_time", "cancelled", "otp", "cancel_rate"]].copy()
    cs["completed_sumifs"] = None
    cs["otp_excel"] = None
    cs["rank"] = None
    cs["reconciled"] = None
    s0, s1 = _table(ws, cs, "tblCarrierSummary", formats=rate_fmt | {"otp_excel": PCT, "completed_sumifs": NUM})
    K = lambda n: _col(cs, n)  # noqa: E731
    for r in range(s0, s1 + 1):
        ws[f"{K('completed_sumifs')}{r}"] = f"=SUMIFS({rng('completed')},{rng('carrier')},{K('carrier')}{r})"
        ws[f"{K('otp_excel')}{r}"] = f"=SUMIFS({rng('arr_on_time')},{rng('carrier')},{K('carrier')}{r})/{K('completed_sumifs')}{r}"
        ws[f"{K('otp_excel')}{r}"].number_format = PCT
        ws[f"{K('rank')}{r}"] = f"=RANK({K('otp_excel')}{r},${K('otp_excel')}${s0}:${K('otp_excel')}${s1})"
        ws[f"{K('reconciled')}{r}"] = f"=AND({K('completed_sumifs')}{r}={K('completed')}{r},ABS({K('otp_excel')}{r}-{K('otp')}{r})<0.00006)"
    ws.conditional_formatting.add(f"{K('otp')}{s0}:{K('otp')}{s1}", ColorScaleRule(start_type="min", start_color="F8D7DA", end_type="max", end_color="D4EDDA"))
    ws.conditional_formatting.add(f"{K('reconciled')}{s0}:{K('reconciled')}{s1}", CellIsRule(operator="equal", formula=["FALSE"], fill=RED))
    # Month x carrier OTP matrix (SUMIFS from the long table).
    months = sorted(cm["month"].unique())
    top = s1 + 3
    ws.cell(top, 1, "OTP by month (SUMIFS over Carrier_Month_Data)").font = Font(bold=True)
    for j, m in enumerate(months, 2):
        ws.cell(top + 1, j, m).font = Font(bold=True)
    for i, carrier in enumerate(cs["carrier"], top + 2):
        ws.cell(i, 1, carrier)
        for j, m in enumerate(months, 2):
            c = ws.cell(i, j, f'=IFERROR(SUMIFS({rng("arr_on_time")},{rng("carrier")},$A{i},{rng("month")},"{m}")'
                              f'/SUMIFS({rng("completed")},{rng("carrier")},$A{i},{rng("month")},"{m}"),"")')
            c.number_format = PCT
    last_row = top + 1 + len(cs)
    ws.conditional_formatting.add(f"B{top + 2}:{get_column_letter(len(months) + 1)}{last_row}",
                                  ColorScaleRule(start_type="min", start_color="F8D7DA", mid_type="percentile", mid_value=50,
                                                 mid_color="FFF3CD", end_type="max", end_color="D4EDDA"))

    # Airports ------------------------------------------------------------
    ws = wb.create_sheet("Airports")
    ap = frames["airport_departures"].head(cfg.reporting.top_n)[["airport", "scheduled", "cancelled", "cancel_rate",
                                                                 "dep_delay_rate", "otp", "avg_dep_delay_min", "avg_taxi_out_min"]].copy()
    ap.insert(1, "city", None)
    a0, a1 = _table(ws, ap, "tblAirportDepartures", formats=rate_fmt | {"avg_dep_delay_min": MIN, "avg_taxi_out_min": MIN})
    lk = wb.create_sheet("Lookups")
    l0, l1 = _table(lk, frames["airports"], "tblAirports")
    _table(lk, frames["carriers"], "tblCarriers", left=len(frames["airports"].columns) + 2)
    for r in range(a0, a1 + 1):
        ws[f"B{r}"] = f'=_xlfn.XLOOKUP(A{r},Lookups!$A${l0}:$A${l1},Lookups!$B${l0}:$B${l1},"unknown")'
    ws.conditional_formatting.add(f"{_col(ap, 'dep_delay_rate')}{a0}:{_col(ap, 'dep_delay_rate')}{a1}",
                                  ColorScaleRule(start_type="min", start_color="FFF3CD", end_type="max", end_color="F8D7DA"))
    ws.cell(a1 + 2, 1, f"Top {cfg.reporting.top_n} airports by share of departures delayed 15+ min "
                       f"(min {cfg.reporting.min_flights_for_ranking} scheduled flights).")

    # Time_Patterns -------------------------------------------------------
    ws = wb.create_sheet("Time_Patterns")
    h0, h1 = _table(ws, frames["hour_of_day"], "tblHour", formats=rate_fmt | {"avg_arr_delay_min": MIN})
    bc = BarChart()
    bc.title, bc.height, bc.width = "OTP by scheduled departure hour", 8, 18
    bc.add_data(Reference(ws, min_col=list(frames["hour_of_day"].columns).index("otp") + 1, min_row=h0 - 1, max_row=h1), titles_from_data=True)
    bc.set_categories(Reference(ws, min_col=1, min_row=h0, max_row=h1))
    ws.add_chart(bc, "I2")
    wk = frames["weekday"].copy()
    wk.insert(1, "weekday", wk["day_of_week"].map({1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}))
    _table(ws, wk, "tblWeekday", top=h1 + 3, formats=rate_fmt)

    # Delay_Causes --------------------------------------------------------
    ws = wb.create_sheet("Delay_Causes")
    dc = frames["delay_causes_carrier"].copy()
    for c in ("carrier_min", "weather_min", "nas_min", "security_min", "late_aircraft_min"):
        dc[c.replace("_min", "_share")] = None
    c0, c1 = _table(ws, dc, "tblCausesCarrier")
    D = lambda n: _col(dc, n)  # noqa: E731
    for r in range(c0, c1 + 1):
        for c in ("carrier", "weather", "nas", "security", "late_aircraft"):
            ws[f"{D(c + '_share')}{r}"] = f"=IFERROR({D(c + '_min')}{r}/{D('total_delay_min')}{r},0)"
            ws[f"{D(c + '_share')}{r}"].number_format = PCT
    _table(ws, frames["delay_causes_airport"].head(cfg.reporting.top_n), "tblCausesAirport", top=c1 + 3)

    # Distance / Routes / Data_Quality ------------------------------------
    ws = wb.create_sheet("Distance")
    _table(ws, frames["distance_bands"], "tblDistance", formats=rate_fmt | {"avg_dep_delay_min": MIN, "avg_arr_delay_min": MIN,
                                                                            "avg_arr_minus_dep_delay_min": MIN})
    ws.cell(len(frames["distance_bands"]) + 3, 1, "avg_arr_minus_dep_delay_min < 0 means flights recover time in the air (schedule padding).")
    ws = wb.create_sheet("Routes")
    rr = frames["route_ranking"]
    w0, w1 = _table(ws, rr.head(cfg.reporting.top_n), "tblRoutesWorst", formats=rate_fmt | {"avg_arr_delay_min": MIN})
    _table(ws, rr.tail(cfg.reporting.top_n).iloc[::-1], "tblRoutesBest", top=w1 + 3, formats=rate_fmt | {"avg_arr_delay_min": MIN})
    ws = wb.create_sheet("Data_Quality")
    f0, f1 = _table(ws, frames["file_health"], "tblFileHealth", formats=rate_fmt)
    _table(ws, frames["quarantine_summary"], "tblQuarantine", top=f1 + 3)

    wb.move_sheet("Carrier_Month_Data", offset=len(wb.sheetnames))
    wb.move_sheet("Lookups", offset=len(wb.sheetnames))
    wb.save(path)
    return path

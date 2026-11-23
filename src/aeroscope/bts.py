"""Parse a BTS On-Time Performance monthly zip into a typed DataFrame.

Only the columns AeroScope uses are read (about 40 of 109), which keeps a
~258 MB monthly CSV to a few hundred MB in memory.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pandas as pd

from aeroscope.errors import BadFileError

# BTS column -> AeroScope column
FLIGHT_COLUMNS = {
    "FlightDate": "flight_date",
    "DayOfWeek": "day_of_week",
    "Reporting_Airline": "carrier",
    "Flight_Number_Reporting_Airline": "flight_number",
    "Tail_Number": "tail_number",
    "Origin": "origin",
    "Dest": "dest",
    "CRSDepTime": "crs_dep_time",
    "DepTime": "dep_time",
    "DepDelay": "dep_delay",
    "DepDel15": "dep_del15",
    "TaxiOut": "taxi_out",
    "TaxiIn": "taxi_in",
    "CRSArrTime": "crs_arr_time",
    "ArrTime": "arr_time",
    "ArrDelay": "arr_delay",
    "ArrDel15": "arr_del15",
    "Cancelled": "cancelled",
    "CancellationCode": "cancellation_code",
    "Diverted": "diverted",
    "CRSElapsedTime": "crs_elapsed_min",
    "ActualElapsedTime": "actual_elapsed_min",
    "AirTime": "air_time_min",
    "Distance": "distance_mi",
    "CarrierDelay": "carrier_delay",
    "WeatherDelay": "weather_delay",
    "NASDelay": "nas_delay",
    "SecurityDelay": "security_delay",
    "LateAircraftDelay": "late_aircraft_delay",
}
AIRPORT_COLUMNS = {
    "OriginAirportID": "origin_airport_id", "OriginCityName": "origin_city", "OriginState": "origin_state",
    "OriginStateName": "origin_state_name", "DestAirportID": "dest_airport_id", "DestCityName": "dest_city",
    "DestState": "dest_state", "DestStateName": "dest_state_name",
}
USECOLS = list(FLIGHT_COLUMNS) + list(AIRPORT_COLUMNS)

INT_COLS = ["day_of_week", "flight_number", "crs_dep_time", "dep_time", "dep_delay", "taxi_out", "taxi_in",
            "crs_arr_time", "arr_time", "arr_delay", "crs_elapsed_min", "actual_elapsed_min", "air_time_min",
            "distance_mi", "carrier_delay", "weather_delay", "nas_delay", "security_delay", "late_aircraft_delay",
            "origin_airport_id", "dest_airport_id"]
BOOL_COLS = ["dep_del15", "arr_del15", "cancelled", "diverted"]
CAUSE_COLS = ["carrier_delay", "weather_delay", "nas_delay", "security_delay", "late_aircraft_delay"]
KEY = ["flight_date", "carrier", "flight_number", "origin", "dest", "crs_dep_time"]


def _to_int(s: pd.Series) -> pd.Series:
    """Numeric column -> nullable Int32; non-integral or unparseable values become <NA> (validated later)."""
    num = pd.to_numeric(s, errors="coerce")
    return num.where(num.isna() | (num == num.round())).astype("Int32")


def _to_bool(s: pd.Series) -> pd.Series:
    num = pd.to_numeric(s, errors="coerce")
    return num.map({0.0: False, 1.0: True}).astype("boolean")


def normalize_tail(s: pd.Series) -> pd.Series:
    """BTS stores some tails without the 'N' prefix (e.g. '327NV' for N327NV)."""
    t = s.astype("string").str.strip().str.upper()
    t = t.where(t != "", pd.NA)
    return t.where(t.isna() | t.str.startswith("N"), "N" + t)


def read_csv_bytes(data: bytes | io.IOBase) -> pd.DataFrame:
    try:
        df = pd.read_csv(data if not isinstance(data, bytes) else io.BytesIO(data), usecols=USECOLS, dtype="string",
                         keep_default_na=True)
    except ValueError as exc:  # missing expected columns
        raise BadFileError(f"BTS CSV does not have the expected columns: {exc}") from exc
    df = df.rename(columns={**FLIGHT_COLUMNS, **AIRPORT_COLUMNS})
    df["flight_date_raw"] = df["flight_date"]
    df["flight_date"] = pd.to_datetime(df["flight_date"], format="%Y-%m-%d", errors="coerce").dt.date
    for c in INT_COLS:
        df[c] = _to_int(df[c])
    for c in BOOL_COLS:
        df[c] = _to_bool(df[c])
    for c in ("carrier", "origin", "dest", "cancellation_code"):
        df[c] = df[c].str.strip()
    df["tail_number"] = normalize_tail(df["tail_number"])
    df["dep_hour"] = (df["crs_dep_time"] // 100 % 24).astype("Int16")
    df["row_number"] = range(2, len(df) + 2)  # line number in the source CSV (header = line 1)
    return df


def read_month(zip_path: str | Path) -> pd.DataFrame:
    try:
        with zipfile.ZipFile(zip_path) as zf:
            members = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if len(members) != 1:
                raise BadFileError(f"{zip_path}: expected one CSV in the zip, found {members}")
            with zf.open(members[0]) as fh:
                return read_csv_bytes(fh)
    except zipfile.BadZipFile as exc:
        raise BadFileError(f"{zip_path} is not a valid zip (download truncated or an HTML error page?)") from exc

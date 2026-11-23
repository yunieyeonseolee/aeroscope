"""FAA Releasable Aircraft Database -> ``aircraft`` (aircraft attributes only).

MASTER.txt also carries registrant names and street addresses (individuals, for
privately owned aircraft). AeroScope never reads those columns: ``usecols`` below
is an explicit allow-list, so they are not even loaded into memory.

The FAA site refuses automated downloads (HTTP 403); the zip is downloaded in a
browser and registered with its SHA-256 (``aeroscope load-faa --file ...``).
"""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine, text

from aeroscope.download import FileInfo
from aeroscope.errors import BadFileError

SOURCE = "faa_registry"
MASTER_COLS = ["N-NUMBER", "SERIAL NUMBER", "MFR MDL CODE", "YEAR MFR", "TYPE AIRCRAFT", "TYPE ENGINE",
               "STATUS CODE", "MODE S CODE HEX", "AIR WORTH DATE"]  # allow-list: no NAME / STREET / CITY / ZIP
ACFTREF_COLS = ["CODE", "MFR", "MODEL", "NO-ENG", "NO-SEATS", "AC-WEIGHT"]
AIRCRAFT_TYPE = {"1": "Glider", "2": "Balloon", "3": "Blimp/Dirigible", "4": "Fixed wing single engine",
                 "5": "Fixed wing multi engine", "6": "Rotorcraft", "7": "Weight-shift-control", "8": "Powered parachute",
                 "9": "Gyroplane", "H": "Hybrid lift", "O": "Other"}
ENGINE_TYPE = {"0": "None", "1": "Reciprocating", "2": "Turbo-prop", "3": "Turbo-shaft", "4": "Turbo-jet",
               "5": "Turbo-fan", "6": "Ramjet", "7": "2 Cycle", "8": "4 Cycle", "9": "Unknown", "10": "Electric",
               "11": "Rotary"}
DB_COLS = ["tail_number", "serial_number", "mfr_mdl_code", "manufacturer", "model", "year_mfr", "aircraft_type",
           "engine_type", "num_engines", "num_seats", "weight_class", "mode_s_hex", "airworthiness_date", "status_code"]


def _read(zf: zipfile.ZipFile, name: str, cols: list[str]) -> pd.DataFrame:
    try:
        with zf.open(name) as fh:
            df = pd.read_csv(fh, usecols=cols, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    except KeyError as exc:
        raise BadFileError(f"FAA zip has no {name}") from exc
    except ValueError as exc:
        raise BadFileError(f"FAA {name} lacks expected columns: {exc}") from exc
    return df.apply(lambda s: s.str.strip()).replace("", pd.NA)


def registry_date(zip_path: str | Path) -> date:
    with zipfile.ZipFile(zip_path) as zf:
        return max(date(*i.date_time[:3]) for i in zf.infolist() if i.filename.upper() == "MASTER.TXT")


def read_registry(zip_path: str | Path) -> pd.DataFrame:
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise BadFileError(f"{zip_path} is not a valid zip") from exc
    with zf:
        m = _read(zf, "MASTER.txt", MASTER_COLS)
        r = _read(zf, "ACFTREF.txt", ACFTREF_COLS)
    df = m.merge(r, left_on="MFR MDL CODE", right_on="CODE", how="left")
    year = pd.to_numeric(df["YEAR MFR"], errors="coerce")
    out = pd.DataFrame({
        "tail_number": "N" + df["N-NUMBER"].str.upper(),
        "serial_number": df["SERIAL NUMBER"],
        "mfr_mdl_code": df["MFR MDL CODE"],
        "manufacturer": df["MFR"],
        "model": df["MODEL"],
        "year_mfr": year.where(year.between(1900, datetime.now(UTC).year + 1)).astype("Int16"),
        "aircraft_type": df["TYPE AIRCRAFT"].map(AIRCRAFT_TYPE),
        "engine_type": df["TYPE ENGINE"].map(ENGINE_TYPE),
        "num_engines": pd.to_numeric(df["NO-ENG"], errors="coerce").astype("Int16"),
        "num_seats": pd.to_numeric(df["NO-SEATS"], errors="coerce").astype("Int16"),
        "weight_class": df["AC-WEIGHT"],
        "mode_s_hex": df["MODE S CODE HEX"],
        "airworthiness_date": pd.to_datetime(df["AIR WORTH DATE"], format="%Y%m%d", errors="coerce").dt.date,
        "status_code": df["STATUS CODE"],
    })
    return out.dropna(subset=["tail_number"]).drop_duplicates("tail_number")


def load_registry(eng: Engine, run_id, info: FileInfo) -> tuple[int, int]:
    """Replace the aircraft table with this registry snapshot. Returns (file_id, rows)."""
    df = read_registry(info.path)
    as_of = registry_date(info.path)
    with eng.begin() as cx:
        current = cx.execute(text("SELECT file_id, sha256 FROM source_files WHERE source = :s AND status = 'loaded'"),
                             {"s": SOURCE}).first()
        if current and current.sha256 == info.sha256:
            return current.file_id, 0
        if current:
            cx.execute(text("UPDATE source_files SET status = 'superseded' WHERE file_id = :f"), {"f": current.file_id})
        file_id = cx.execute(text(
            "INSERT INTO source_files (source, period, url, sha256, bytes, downloaded_at, run_id, status, rows_read, rows_loaded, rows_rejected, loaded_at) "
            "VALUES (:s, :p, :u, :h, :b, :d, :r, 'loaded', :n, :n, 0, :t) "
            "ON CONFLICT (source, period, sha256) DO UPDATE SET status = 'loaded', run_id = EXCLUDED.run_id, loaded_at = EXCLUDED.loaded_at "
            "RETURNING file_id"),
            {"s": SOURCE, "p": as_of, "u": info.url, "h": info.sha256, "b": info.bytes, "d": info.downloaded_at,
             "r": run_id, "n": len(df), "t": datetime.now(UTC)}).scalar_one()
        cx.exec_driver_sql("TRUNCATE aircraft")
        raw = cx.connection.driver_connection
        buf = io.StringIO()
        df.assign(file_id=file_id)[DB_COLS + ["file_id"]].to_csv(buf, index=False, header=False)
        with raw.cursor() as cur, cur.copy(f"COPY aircraft ({', '.join(DB_COLS + ['file_id'])}) FROM STDIN WITH (FORMAT csv)") as cp:
            cp.write(buf.getvalue())
    return file_id, len(df)

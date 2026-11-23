"""Idempotent monthly loads into the partitioned ``flights`` table.

For each monthly file:
  unchanged SHA-256 already loaded  -> skipped (nothing written)
  new or revised file               -> one transaction: supersede the old file row, empty the
                                       month partition, COPY valid rows, store quarantine rows
  unreadable file                   -> failed source_files row; the month's existing data is untouched
"""

from __future__ import annotations

import io
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pandas as pd
from sqlalchemy import Engine, text

from aeroscope.bts import read_month
from aeroscope.config import AeroConfig
from aeroscope.download import FileInfo
from aeroscope.errors import ProviderError
from aeroscope.logs import LOGGER_NAME, event
from aeroscope.validate import validate

SOURCE = "bts_ontime"
FLIGHT_DB_COLS = [
    "flight_date", "carrier", "flight_number", "tail_number", "origin", "dest", "day_of_week", "crs_dep_time",
    "dep_hour", "dep_time", "dep_delay", "dep_del15", "taxi_out", "taxi_in", "crs_arr_time", "arr_time", "arr_delay",
    "arr_del15", "cancelled", "cancellation_code", "diverted", "crs_elapsed_min", "actual_elapsed_min",
    "air_time_min", "distance_mi", "carrier_delay", "weather_delay", "nas_delay", "security_delay",
    "late_aircraft_delay", "file_id",
]
COPY_CHUNK = 100_000


@dataclass
class FileOutcome:
    period: date
    status: str  # loaded | skipped | failed
    file_id: int | None = None
    rows_read: int = 0
    rows_loaded: int = 0
    rows_rejected: int = 0
    errors: dict[str, int] = field(default_factory=dict)
    warnings: dict[str, int] = field(default_factory=dict)
    message: str | None = None


def partition_name(month: date) -> str:
    return f"flights_y{month:%Y}m{month:%m}"


def _next_month(month: date) -> date:
    return date(month.year + 1, 1, 1) if month.month == 12 else date(month.year, month.month + 1, 1)


def _copy_df(cx, table: str, cols: list[str], df: pd.DataFrame) -> None:
    raw = cx.connection.driver_connection
    with raw.cursor() as cur, cur.copy(f"COPY {table} ({', '.join(cols)}) FROM STDIN WITH (FORMAT csv)") as cp:
        for start in range(0, len(df), COPY_CHUNK):
            buf = io.StringIO()
            df.iloc[start:start + COPY_CHUNK][cols].to_csv(buf, index=False, header=False)
            cp.write(buf.getvalue())


class Loader:
    def __init__(self, eng: Engine, cfg: AeroConfig, logger: logging.Logger | None = None):
        self.eng, self.cfg = eng, cfg
        self.log = logger or logging.getLogger(LOGGER_NAME)

    # -- runs ---------------------------------------------------------------
    def start_run(self, command: str) -> UUID:
        run_id = uuid4()
        with self.eng.begin() as cx:
            cx.execute(text("INSERT INTO load_runs (run_id, command, started_at, status) VALUES (:r, :c, :t, 'running')"),
                       {"r": run_id, "c": command, "t": datetime.now(UTC)})
            for code, c in self.cfg.carriers.items():
                cx.execute(text("INSERT INTO carriers (carrier, name, carrier_type) VALUES (:c, :n, :t) "
                                "ON CONFLICT (carrier) DO UPDATE SET name = EXCLUDED.name, carrier_type = EXCLUDED.carrier_type"),
                           {"c": code, "n": c.name, "t": c.type})
        return run_id

    def finish_run(self, run_id: UUID, outcomes: list[FileOutcome], notes: str | None = None) -> str:
        loaded = sum(o.status == "loaded" for o in outcomes)
        skipped = sum(o.status == "skipped" for o in outcomes)
        failed = sum(o.status == "failed" for o in outcomes)
        status = "failed" if failed == len(outcomes) and outcomes else ("partial" if failed else "success")
        with self.eng.begin() as cx:
            cx.execute(text(
                "UPDATE load_runs SET finished_at = :t, status = :s, files_total = :n, files_loaded = :l, "
                "files_skipped = :k, files_failed = :f, rows_loaded = :rows, notes = :notes WHERE run_id = :r"),
                {"t": datetime.now(UTC), "s": status, "n": len(outcomes), "l": loaded, "k": skipped, "f": failed,
                 "rows": sum(o.rows_loaded for o in outcomes), "notes": notes, "r": run_id})
        return status

    # -- files ----------------------------------------------------------------
    def _current(self, cx, period: date):
        return cx.execute(text("SELECT file_id, sha256 FROM source_files WHERE source = :s AND period = :p AND status = 'loaded'"),
                          {"s": SOURCE, "p": period}).first()

    def _record_failure(self, run_id: UUID, period: date, info: FileInfo, message: str) -> None:
        with self.eng.begin() as cx:
            cx.execute(text(
                "INSERT INTO source_files (source, period, url, sha256, bytes, last_modified, downloaded_at, run_id, status, message) "
                "VALUES (:s, :p, :u, :h, :b, :lm, :d, :r, 'failed', :m) "
                "ON CONFLICT (source, period, sha256) DO UPDATE SET run_id = EXCLUDED.run_id, message = EXCLUDED.message"),
                {"s": SOURCE, "p": period, "u": info.url, "h": info.sha256, "b": info.bytes, "lm": info.last_modified,
                 "d": info.downloaded_at, "r": run_id, "m": message[:1000]})

    def load_month(self, run_id: UUID, period: date, info: FileInfo, *, force: bool = False) -> FileOutcome:
        with self.eng.connect() as cx:
            current = self._current(cx, period)
        if current and current.sha256 == info.sha256 and not force:
            event(self.log, "file.skipped", run_id=str(run_id), period=period.isoformat(), reason="unchanged sha256")
            return FileOutcome(period, "skipped", file_id=current.file_id)

        try:
            df = read_month(info.path)
        except ProviderError as exc:
            self._record_failure(run_id, period, info, str(exc))
            event(self.log, "file.failed", logging.ERROR, run_id=str(run_id), period=period.isoformat(), error=str(exc))
            return FileOutcome(period, "failed", message=str(exc))

        result = validate(df, period, self.cfg.validation)
        rejected = int((result.quarantine["severity"] == "error").sum()) if len(result.quarantine) else 0
        part = partition_name(period)
        with self.eng.begin() as cx:
            cx.exec_driver_sql(
                f"CREATE TABLE IF NOT EXISTS {part} PARTITION OF flights "
                f"FOR VALUES FROM ('{period.isoformat()}') TO ('{_next_month(period).isoformat()}')")
            if current:
                cx.execute(text("UPDATE source_files SET status = 'superseded' WHERE file_id = :f"), {"f": current.file_id})
            file_id = cx.execute(text(
                "INSERT INTO source_files (source, period, url, sha256, bytes, last_modified, downloaded_at, run_id, status, "
                "rows_read, rows_loaded, rows_rejected, error_counts, warning_counts, loaded_at) VALUES "
                "(:s, :p, :u, :h, :b, :lm, :d, :r, 'loaded', :rr, :rl, :rj, CAST(:ec AS jsonb), CAST(:wc AS jsonb), :t) "
                "ON CONFLICT (source, period, sha256) DO UPDATE SET status = 'loaded', run_id = EXCLUDED.run_id, "
                "rows_read = EXCLUDED.rows_read, rows_loaded = EXCLUDED.rows_loaded, rows_rejected = EXCLUDED.rows_rejected, "
                "error_counts = EXCLUDED.error_counts, warning_counts = EXCLUDED.warning_counts, loaded_at = EXCLUDED.loaded_at, "
                "message = NULL RETURNING file_id"),
                {"s": SOURCE, "p": period, "u": info.url, "h": info.sha256, "b": info.bytes, "lm": info.last_modified,
                 "d": info.downloaded_at, "r": run_id, "rr": len(df), "rl": len(result.valid), "rj": rejected,
                 "ec": json.dumps(result.error_counts), "wc": json.dumps(result.warning_counts),
                 "t": datetime.now(UTC)}).scalar_one()
            cx.exec_driver_sql(f"TRUNCATE {part}")
            cx.execute(text("DELETE FROM quarantine WHERE file_id = :f"), {"f": file_id})

            valid = result.valid.assign(file_id=file_id)
            _copy_df(cx, "flights", FLIGHT_DB_COLS, valid)
            if len(result.quarantine):
                q = result.quarantine.assign(file_id=file_id, details=result.quarantine["details"].map(json.dumps))
                _copy_df(cx, "quarantine", ["file_id", "row_number", "error_code", "severity", "details"], q)
            self._upsert_airports(cx, valid, period)

        out = FileOutcome(period, "loaded", file_id, len(df), len(result.valid), rejected,
                          result.error_counts, result.warning_counts)
        event(self.log, "file.loaded", run_id=str(run_id), period=period.isoformat(), file_id=file_id,
              rows_read=out.rows_read, rows_loaded=out.rows_loaded, rows_rejected=rejected,
              errors=result.error_counts, warnings=result.warning_counts, replaced_file_id=current.file_id if current else None)
        return out

    @staticmethod
    def _upsert_airports(cx, df: pd.DataFrame, period: date) -> None:
        cols = ["airport", "bts_airport_id", "city", "state", "state_name"]
        o = df[["origin", "origin_airport_id", "origin_city", "origin_state", "origin_state_name"]].set_axis(cols, axis=1)
        d = df[["dest", "dest_airport_id", "dest_city", "dest_state", "dest_state_name"]].set_axis(cols, axis=1)
        ap = pd.concat([o, d]).drop_duplicates("airport", keep="last")
        rows = [{k: (None if pd.isna(v) else (int(v) if k == "bts_airport_id" else v)) for k, v in r.items()} | {"p": period}
                for r in ap.to_dict("records")]
        cx.execute(text(
            "INSERT INTO airports (airport, bts_airport_id, city, state, state_name, last_seen_period) "
            "VALUES (:airport, :bts_airport_id, :city, :state, :state_name, :p) ON CONFLICT (airport) DO UPDATE SET "
            "bts_airport_id = EXCLUDED.bts_airport_id, city = EXCLUDED.city, state = EXCLUDED.state, "
            "state_name = EXCLUDED.state_name, last_seen_period = GREATEST(airports.last_seen_period, EXCLUDED.last_seen_period)"),
            rows)

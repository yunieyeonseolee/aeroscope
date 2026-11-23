"""Vectorised row-level validation (docs/SPEC.md section 7).

Each row gets at most one *error* code (the first rule it fails, in RULE order);
errored rows are quarantined and never loaded. *Warnings* are recorded but the row is kept.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from aeroscope.bts import CAUSE_COLS, KEY
from aeroscope.config import Validation

IATA = r"^[A-Z0-9]{3}$"


def _valid_hhmm(s: pd.Series) -> pd.Series:
    v = s.astype("Float64")
    return v.notna() & (v >= 0) & (v <= 2400) & ((v % 100) < 60)


@dataclass
class ValidationResult:
    valid: pd.DataFrame
    quarantine: pd.DataFrame  # row_number, error_code, severity, details
    error_counts: dict[str, int]
    warning_counts: dict[str, int]


def validate(df: pd.DataFrame, month: date, rules: Validation) -> ValidationResult:
    completed = (~df["cancelled"].fillna(False)) & (~df["diverted"].fillna(False))
    in_month = df["flight_date"].map(lambda d: isinstance(d, date) and d.year == month.year and d.month == month.month)
    cancelled = df["cancelled"].fillna(False)
    code_ok = df["cancellation_code"].isin(["A", "B", "C", "D"])

    rules_in_order = [
        ("MISSING_KEY_FIELD", df[["carrier", "origin", "dest"]].isna().any(axis=1) | df["flight_number"].isna()
         | df["cancelled"].isna() | df["diverted"].isna()),
        ("DATE_OUTSIDE_FILE", ~in_month.astype(bool)),
        ("BAD_AIRPORT_CODE", ~df["origin"].fillna("").str.match(IATA) | ~df["dest"].fillna("").str.match(IATA)),
        ("SAME_ORIGIN_DEST", df["origin"] == df["dest"]),
        ("BAD_SCHEDULED_TIME", ~_valid_hhmm(df["crs_dep_time"]) | ~_valid_hhmm(df["crs_arr_time"])),
        ("BAD_DISTANCE", df["distance_mi"].isna() | (df["distance_mi"] <= 0) | (df["distance_mi"] > rules.max_distance_mi)),
        ("BAD_CANCEL_CODE", (cancelled & ~code_ok) | (~cancelled & df["cancellation_code"].notna())),
        ("MISSING_ARRIVAL", completed & df["arr_delay"].isna()),
        ("INCONSISTENT_DEL15", completed & df["arr_delay"].notna()
         & (df["arr_del15"].isna() | (df["arr_del15"].fillna(False) != (df["arr_delay"] >= 15)))),
    ]
    masks = [m.fillna(True).to_numpy(dtype=bool) for _, m in rules_in_order]
    codes = np.select(masks, [c for c, _ in rules_in_order], default="")
    # Duplicates: among rows that pass every other rule, keep the first occurrence.
    passing = codes == ""
    dup = np.zeros(len(df), dtype=bool)
    dup[passing] = df.loc[passing, KEY].duplicated(keep="first").to_numpy()
    codes = np.where(dup, "DUPLICATE_KEY", codes)

    err_mask = codes != ""
    valid = df.loc[~err_mask].copy()

    # Warnings on kept rows.
    has_causes = valid[CAUSE_COLS].notna().all(axis=1)
    cause_sum = valid[CAUSE_COLS].sum(axis=1, min_count=1)
    w_cause = has_causes & ((cause_sum - valid["arr_delay"]).abs() > rules.cause_sum_tolerance_min)
    w_tail = valid["tail_number"].isna()

    detail_cols = ["flight_date_raw", "carrier", "flight_number", "origin", "dest", "crs_dep_time"]

    def frame(rows: pd.DataFrame, code, severity: str) -> pd.DataFrame:
        if rows.empty:
            return pd.DataFrame(columns=["row_number", "error_code", "severity", "details"])
        details = rows[detail_cols].astype("string").fillna("").to_dict("records")
        return pd.DataFrame({"row_number": rows["row_number"].to_numpy(), "error_code": code,
                             "severity": severity, "details": details})

    q = pd.concat([
        frame(df.loc[err_mask], codes[err_mask], "error"),
        frame(valid.loc[w_cause.fillna(False).to_numpy(bool)], "CAUSE_SUM_MISMATCH", "warning"),
        frame(valid.loc[w_tail.to_numpy(bool)], "MISSING_TAIL", "warning"),
    ], ignore_index=True)
    errors = pd.Series(codes[err_mask]).value_counts().to_dict()
    warnings = {"CAUSE_SUM_MISMATCH": int(w_cause.fillna(False).sum()), "MISSING_TAIL": int(w_tail.sum())}
    return ValidationResult(valid, q, {k: int(v) for k, v in errors.items()}, {k: v for k, v in warnings.items() if v})

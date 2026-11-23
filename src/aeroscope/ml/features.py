"""Leakage-safe features for predicting actual gate-to-gate flight duration (research question 4).

Target: actual_elapsed_min (= taxi_out + air_time + taxi_in) for completed flights.
Every feature is known when the flight is scheduled: route, carrier, schedule times, the
airline's own scheduled block time, and aircraft attributes from the FAA registry.
Nothing measured during the flight is allowed.
"""

from __future__ import annotations

import pandas as pd
from sqlalchemy import Engine, text

TARGET = "actual_elapsed_min"
CATEGORICAL = ["carrier", "origin", "dest", "aircraft_model"]
NUMERIC = ["distance_mi", "crs_elapsed_min", "dep_hour", "arr_hour", "day_of_week", "month",
           "aircraft_age", "route_median_train"]
# Not used: a route x calendar-month median. With a chronological split the test months (Jul-Sep)
# never occur in training, so the feature is always present in training and always missing in test:
# an earlier version did this and test MAE was 48 min vs 8 min in training.
FEATURES = CATEGORICAL + NUMERIC
MAX_LEVELS = 250  # HistGradientBoosting supports <= 255 categories; rarer levels become "OTHER"

# Measured during or after the flight. Never a feature.
FORBIDDEN = {
    "actual_elapsed_min", "air_time_min", "taxi_out", "taxi_in", "dep_time", "arr_time", "dep_delay", "arr_delay",
    "dep_del15", "arr_del15", "cancelled", "cancellation_code", "diverted", "carrier_delay", "weather_delay",
    "nas_delay", "security_delay", "late_aircraft_delay",
}

FEATURE_SQL = """
SELECT f.flight_date, f.carrier, f.origin, f.dest,
       EXTRACT(MONTH FROM f.flight_date)::int AS month, f.day_of_week, f.dep_hour,
       (f.crs_arr_time / 100) % 24 AS arr_hour, f.distance_mi, f.crs_elapsed_min,
       coalesce(a.manufacturer || ' ' || a.model, 'UNKNOWN') AS aircraft_model,
       CASE WHEN a.year_mfr BETWEEN 1980 AND EXTRACT(YEAR FROM f.flight_date)
            THEN EXTRACT(YEAR FROM f.flight_date) - a.year_mfr END AS aircraft_age,
       f.actual_elapsed_min
FROM flights f LEFT JOIN aircraft a ON a.tail_number = f.tail_number
WHERE f.flight_date BETWEEN :d0 AND :d1 AND NOT f.cancelled AND NOT f.diverted
  AND f.crs_elapsed_min IS NOT NULL AND random() < :frac
"""


def load_frame(eng: Engine, d0: str, d1: str, frac: float, seed: float) -> pd.DataFrame:
    with eng.begin() as cx:
        cx.execute(text("SELECT setseed(:s)"), {"s": seed})
        return pd.read_sql_query(text(FEATURE_SQL), cx, params={"d0": d0, "d1": d1, "frac": frac})


def add_train_encodings(train: pd.DataFrame, *others: pd.DataFrame) -> None:
    """Route medians computed on the TRAINING period only, then mapped onto later periods."""
    route = train.groupby(["origin", "dest"])[TARGET].median()
    for df in (train, *others):
        df["route_median_train"] = df.set_index(["origin", "dest"]).index.map(route).to_numpy(float)


def encode_categoricals(train: pd.DataFrame, *others: pd.DataFrame) -> None:
    for c in CATEGORICAL:
        keep = train[c].value_counts().index[:MAX_LEVELS]
        cats = list(keep) + ["OTHER"]
        for df in (train, *others):
            df[c] = pd.Categorical(df[c].where(df[c].isin(keep), "OTHER"), categories=cats)


def check_no_leakage(features: list[str]) -> None:
    bad = FORBIDDEN & set(features)
    if bad:
        raise ValueError(f"leakage: measured-in-flight columns used as features: {sorted(bad)}")

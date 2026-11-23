"""Build the data files for the interactive case-study site (reports/site/data/*.json).

Every dashboard number is computed from these pre-aggregated cubes in the browser, so any
filter combination is exact (no sampling). Cubes are flat integer arrays, row-major, with
the field order recorded in meta.json.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import text

from aeroscope import db
from aeroscope.config import ROOT, load_config

OUT = ROOT / "reports" / "site" / "data"
MIN_ROUTE_COMPLETED = 1000      # route explorer: directional routes with >= 1,000 completed flights
PRED_TOP_ROUTES = 150           # prediction widget: busiest routes
PRED_MIN_PAIR = 300             # ... carriers with >= 300 completed flights on the route
PRED_MIN_HOUR = 30              # ... departure hours with >= 30 flights for that route-carrier


def _j(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def rows(cx, sql, **p):
    return [{k: _j(v) for k, v in r.items()} for r in cx.execute(text(sql), p).mappings().all()]


def write(name: str, obj) -> int:
    path = OUT / f"{name}.json"
    path.write_text(json.dumps(obj, separators=(",", ":")))
    return path.stat().st_size


def build() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = load_config()
    eng = db.engine()
    sizes = {}
    with eng.connect() as cx:
        months = [r["m"] for r in rows(cx, "SELECT DISTINCT to_char(date_trunc('month', flight_date), 'YYYY-MM') AS m FROM flights ORDER BY 1")]
        mi = {m: i for i, m in enumerate(months)}
        airports = rows(cx, """
            SELECT a.airport, a.city, a.state, count(*) AS n FROM flights f JOIN airports a ON a.airport = f.origin
            WHERE NOT f.cancelled GROUP BY a.airport, a.city, a.state ORDER BY n DESC""")
        ai = {a["airport"]: i for i, a in enumerate(airports)}
        carriers = rows(cx, """
            SELECT f.carrier, c.name, c.carrier_type, count(*) AS n FROM flights f LEFT JOIN carriers c USING (carrier)
            WHERE NOT f.cancelled GROUP BY f.carrier, c.name, c.carrier_type ORDER BY n DESC""")
        ci = {c["carrier"]: i for i, c in enumerate(carriers)}

        # --- airport cube (departure side + arrival side), key (airport, carrier, month)
        dep = rows(cx, """
            SELECT origin AS a, carrier AS c, to_char(date_trunc('month', flight_date), 'YYYY-MM') AS m,
                   count(*) AS sched, count(*) FILTER (WHERE cancelled) AS canc,
                   count(*) FILTER (WHERE NOT cancelled AND NOT diverted) AS comp,
                   count(*) FILTER (WHERE NOT cancelled AND NOT diverted AND NOT arr_del15) AS ontime,
                   coalesce(sum(taxi_out), 0) AS to_s, count(taxi_out) AS to_n, coalesce(sum(taxi_out::bigint * taxi_out), 0) AS to_q,
                   coalesce(sum(actual_elapsed_min) FILTER (WHERE NOT cancelled AND NOT diverted), 0) AS el_s
            FROM flights GROUP BY 1, 2, 3""")
        arr = rows(cx, """
            SELECT dest AS a, carrier AS c, to_char(date_trunc('month', flight_date), 'YYYY-MM') AS m,
                   count(*) FILTER (WHERE NOT cancelled) AS arr_op,
                   coalesce(sum(taxi_in), 0) AS ti_s, count(taxi_in) AS ti_n
            FROM flights GROUP BY 1, 2, 3""")
        cube = defaultdict(lambda: [0] * 11)
        for r in dep:
            v = cube[(ai.get(r["a"], -1), ci[r["c"]], mi[r["m"]])]
            v[0:8] = [r["sched"], r["canc"], r["comp"], r["ontime"], r["to_s"], r["to_n"], r["to_q"], r["el_s"]]
        for r in arr:
            v = cube[(ai.get(r["a"], -1), ci[r["c"]], mi[r["m"]])]
            v[8:11] = [r["arr_op"], r["ti_s"], r["ti_n"]]
        airport_fields = ["airport", "carrier", "month", "dep_sched", "dep_cancelled", "completed", "on_time",
                          "taxi_out_sum", "taxi_out_n", "taxi_out_sumsq", "elapsed_sum", "arr_operated", "taxi_in_sum", "taxi_in_n"]
        flat = [x for k, v in cube.items() if k[0] >= 0 for x in (*k, *(int(t) for t in v))]
        sizes["cube_airport"] = write("cube_airport", flat)

        hour = cx.execute(text("""
            SELECT origin, carrier, to_char(date_trunc('month', flight_date), 'YYYY-MM'), dep_hour, count(*)
            FROM flights WHERE NOT cancelled GROUP BY 1, 2, 3, 4""")).all()
        sizes["cube_hour"] = write("cube_hour", [x for o, c, m, h, n in hour if o in ai for x in (ai[o], ci[c], mi[m], h, n)])
        dow = cx.execute(text("""
            SELECT origin, carrier, to_char(date_trunc('month', flight_date), 'YYYY-MM'), day_of_week, count(*)
            FROM flights WHERE NOT cancelled GROUP BY 1, 2, 3, 4""")).all()
        sizes["cube_dow"] = write("cube_dow", [x for o, c, m, d, n in dow if o in ai for x in (ai[o], ci[c], mi[m], d, n)])
        rt = cx.execute(text("""
            SELECT origin, dest, carrier, to_char(date_trunc('month', flight_date), 'YYYY-MM'), count(*)
            FROM flights WHERE NOT cancelled GROUP BY 1, 2, 3, 4""")).all()
        sizes["cube_route_traffic"] = write("cube_route_traffic",
                                            [x for o, d, c, m, n in rt if o in ai and d in ai for x in (ai[o], ai[d], ci[c], mi[m], n)])

        # --- route explorer: mergeable moments by route x month, plus duration histograms
        routes = rows(cx, f"""
            SELECT origin, dest, max(distance_mi) AS distance_mi, count(*) AS completed
            FROM flights WHERE NOT cancelled AND NOT diverted GROUP BY 1, 2 HAVING count(*) >= {MIN_ROUTE_COMPLETED}
            ORDER BY completed DESC""")
        ri = {(r["origin"], r["dest"]): i for i, r in enumerate(routes)}
        stats = cx.execute(text(f"""
            SELECT origin, dest, to_char(date_trunc('month', flight_date), 'YYYY-MM'), count(*),
                   sum(actual_elapsed_min), sum(actual_elapsed_min::bigint * actual_elapsed_min),
                   sum(taxi_out), sum(taxi_out::bigint * taxi_out), sum(air_time_min), sum(air_time_min::bigint * air_time_min),
                   sum(taxi_in), sum(taxi_in::bigint * taxi_in), sum(crs_elapsed_min)
            FROM flights WHERE NOT cancelled AND NOT diverted GROUP BY 1, 2, 3""")).all()
        sizes["cube_route_stats"] = write("cube_route_stats", [int(x) if not isinstance(x, str) else 0 for r in stats
                                          if (r[0], r[1]) in ri for x in (ri[(r[0], r[1])], mi[r[2]], *r[3:])])
        hist_rows = cx.execute(text("""
            SELECT origin, dest, actual_elapsed_min / 5 AS b, count(*) FROM flights
            WHERE NOT cancelled AND NOT diverted GROUP BY 1, 2, 3""")).all()
        hists = defaultdict(dict)
        for o, d, b, n in hist_rows:
            if (o, d) in ri:
                hists[ri[(o, d)]][int(b)] = int(n)
        hist_out = []
        for r in range(len(routes)):
            h = hists[r]
            total = sum(h.values())
            keys = sorted(h)
            # trim the extreme 0.5% on each side so one outlier does not flatten the chart
            lo_cut = hi_cut = 0
            acc = 0
            for k in keys:
                acc += h[k]
                if acc >= total * 0.005:
                    lo_cut = k
                    break
            acc = 0
            for k in reversed(keys):
                acc += h[k]
                if acc >= total * 0.005:
                    hi_cut = k
                    break
            hist_out.append([lo_cut * 5, [h.get(k, 0) for k in range(lo_cut, hi_cut + 1)]])
        sizes["route_hist"] = write("route_hist", hist_out)

        # --- process facts (all from the database)
        files = rows(cx, """
            SELECT to_char(period, 'YYYY-MM') AS month, rows_read, rows_loaded, rows_rejected, bytes, left(sha256, 16) AS sha256,
                   last_modified, warning_counts::text AS warnings FROM source_files
            WHERE source = 'bts_ontime' AND status = 'loaded' ORDER BY period""")
        faa = rows(cx, "SELECT to_char(period, 'YYYY-MM-DD') AS as_of, rows_loaded, left(sha256, 16) AS sha256, bytes FROM source_files WHERE source = 'faa_registry' AND status = 'loaded'")
        quarantine = rows(cx, "SELECT error_code, severity, sum(rows_n) AS n FROM v_quarantine_summary GROUP BY 1, 2")
        runs = rows(cx, "SELECT status, count(*) AS n, sum(files_loaded) AS files_loaded, sum(files_skipped) AS files_skipped FROM load_runs GROUP BY 1")
        parts = rows(cx, """
            SELECT c.relname AS partition, pg_total_relation_size(c.oid) AS bytes FROM pg_inherits i
            JOIN pg_class c ON c.oid = i.inhrelid JOIN pg_class p ON p.oid = i.inhparent WHERE p.relname = 'flights' ORDER BY 1""")
        dbsize = rows(cx, "SELECT pg_database_size(current_database()) AS bytes")[0]["bytes"]
        registry = rows(cx, "SELECT registry_match, scheduled, share FROM v_registry_match")
        window = rows(cx, """SELECT min(flight_date) AS first, max(flight_date) AS last, count(*) AS scheduled,
                             count(*) FILTER (WHERE NOT cancelled) AS operated,
                             count(*) FILTER (WHERE NOT cancelled AND NOT diverted) AS completed FROM flights""")[0]
        showcase = []
        for title, why, sql in SHOWCASE:
            res = rows(cx, sql)
            showcase.append({"title": title, "why": why, "sql": sql.strip(), "columns": list(res[0].keys()) if res else [], "rows": [list(r.values()) for r in res]})

        # --- prediction table from the real model bundle
        pred = build_predictions(cx, ai, ci)

    sizes["predict"] = write("predict", pred)
    tests = count_tests()
    findings_path = ROOT / "reports" / "web" / "report_data.json"
    meta = {
        "generated_at": datetime.now(UTC).isoformat(),
        "window": window, "months": months,
        "airports": [[a["airport"], a["city"], a["state"]] for a in airports],
        "carriers": [[c["carrier"], c["name"], c["carrier_type"]] for c in carriers],
        "routes": [[ai.get(r["origin"], -1), ai.get(r["dest"], -1), r["distance_mi"], r["completed"]] for r in routes],
        "fields": {"cube_airport": airport_fields, "cube_hour": ["airport", "carrier", "month", "hour", "operated"],
                   "cube_dow": ["airport", "carrier", "month", "dow", "operated"],
                   "cube_route_traffic": ["origin", "dest", "carrier", "month", "operated"],
                   "cube_route_stats": ["route", "month", "completed", "el_s", "el_q", "to_s", "to_q", "air_s", "air_q", "ti_s", "ti_q", "crs_s"]},
        "process": {"files": files, "faa": faa, "quarantine": quarantine, "runs": runs, "partitions": parts, "db_bytes": dbsize,
                    "registry": registry, "tests": tests, "showcase": showcase, "rules": RULES,
                    "timings": {"parse_s": 3.5, "validate_s": 0.4, "copy_s": 2.6, "month_total_s": 6.9, "full_ingest_s": 1107,
                                "views_refresh_s": None, "note": "measured 22 Nov 2026 on a MacBook (single month profile; full run incl. downloads)"},
                    "data_bytes": sizes},
        "model": json.loads((ROOT / "reports" / "ml" / "duration_metrics.json").read_text()),
        "findings": json.loads(findings_path.read_text()) if findings_path.exists() else None,
        "config": {"min_route_completed": MIN_ROUTE_COMPLETED, "ranking_min": cfg.reporting.min_flights_for_ranking},
    }
    sizes["meta"] = write("meta", meta)
    return sizes


def build_predictions(cx, ai, ci) -> dict:
    bundle = joblib.load(ROOT / "models" / "duration_hgb.joblib")
    model, cats, rmed = bundle["model"], bundle["categories"], bundle["route_median"]
    top = rows(cx, f"""SELECT origin, dest FROM flights WHERE NOT cancelled AND NOT diverted
                       GROUP BY 1, 2 ORDER BY count(*) DESC LIMIT {PRED_TOP_ROUTES}""")
    keys = {(r["origin"], r["dest"]) for r in top}
    f = pd.DataFrame(cx.execute(text("""
        SELECT f.origin, f.dest, f.carrier, f.dep_hour, EXTRACT(MONTH FROM f.flight_date)::int AS month, f.distance_mi,
               f.crs_elapsed_min, (f.crs_arr_time / 100) % 24 AS arr_hour, f.actual_elapsed_min,
               coalesce(a.manufacturer || ' ' || a.model, 'UNKNOWN') AS aircraft_model,
               CASE WHEN a.year_mfr BETWEEN 1980 AND EXTRACT(YEAR FROM f.flight_date) THEN EXTRACT(YEAR FROM f.flight_date) - a.year_mfr END AS aircraft_age
        FROM flights f LEFT JOIN aircraft a ON a.tail_number = f.tail_number
        JOIN (SELECT origin, dest FROM flights WHERE NOT cancelled AND NOT diverted GROUP BY 1, 2 ORDER BY count(*) DESC LIMIT :n) t
          ON t.origin = f.origin AND t.dest = f.dest
        WHERE NOT f.cancelled AND NOT f.diverted"""), {"n": PRED_TOP_ROUTES}).mappings().all())
    f["aircraft_age"] = pd.to_numeric(f["aircraft_age"], errors="coerce")
    pair_n = f.groupby(["origin", "dest", "carrier"]).size()
    pairs = pair_n[pair_n >= PRED_MIN_PAIR].index
    f = f.set_index(["origin", "dest", "carrier"]).loc[pairs].reset_index()
    out_pairs = []
    grid = []
    for (o, d, c), g in f.groupby(["origin", "dest", "carrier"]):
        hours = g["dep_hour"].value_counts()
        hours = sorted(int(h) for h, n in hours.items() if n >= PRED_MIN_HOUR)
        if not hours:
            continue
        ac_model = g["aircraft_model"].mode().iat[0]
        age = float(g["aircraft_age"].median()) if g["aircraft_age"].notna().any() else np.nan
        by_hour = g.groupby("dep_hour")
        sched = by_hour["crs_elapsed_min"].median()
        arr_h = by_hour["arr_hour"].agg(lambda s: Counter(s).most_common(1)[0][0])
        actual_month = g.groupby("month")["actual_elapsed_min"].median()
        actual_hour = by_hour["actual_elapsed_min"].median()
        idx = len(out_pairs)
        out_pairs.append({"o": ai[o], "d": ai[d], "c": ci[c], "hours": hours, "aircraft": ac_model,
                          "sched": [int(sched[h]) for h in hours], "actual_hour": [int(actual_hour[h]) for h in hours],
                          "actual_month": [int(actual_month.get(m, -1)) if m in actual_month else None for m in range(1, 13)],
                          "n": int(len(g))})
        for h in hours:
            for m in range(1, 13):
                for dow in range(1, 8):
                    grid.append((idx, h, m, dow, o, d, c, ac_model, float(g["distance_mi"].iat[0]), float(sched[h]),
                                 int(arr_h[h]), age))
    X = pd.DataFrame(grid, columns=["pair", "dep_hour", "month", "day_of_week", "origin", "dest", "carrier", "aircraft_model",
                                    "distance_mi", "crs_elapsed_min", "arr_hour", "aircraft_age"])
    X["route_median_train"] = [rmed.get((o, d), np.nan) for o, d in zip(X["origin"], X["dest"])]
    for col, levels in cats.items():
        X[col] = pd.Categorical(X[col].where(X[col].isin(levels), "OTHER"), categories=levels)
    X["pred"] = model.predict(X[bundle["features"]])
    mean = X.groupby(["pair", "dep_hour", "month"])["pred"].mean()  # averaged over the 7 weekdays
    for i, p in enumerate(out_pairs):
        p["pred"] = [[round(float(mean[(i, h, m)]), 1) for m in range(1, 13)] for h in p["hours"]]
    return {"pairs": out_pairs, "padding_min": round(float(bundle["padding_min"]), 2),
            "train_period": bundle["train_period"], "test_period": bundle["test_period"],
            "note": "Predictions computed offline with the trained gradient-boosting model, averaged over weekdays; "
                    "aircraft model = most common on the route-carrier; scheduled time = median for that departure hour."}


def count_tests() -> dict:
    res = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:logging"], cwd=ROOT,
                         capture_output=True, text=True)
    per_file = Counter(line.split("::")[0] for line in res.stdout.splitlines() if "::" in line)
    m = re.search(r"(\d+) tests? collected", res.stdout)
    return {"total": int(m.group(1)) if m else sum(per_file.values()), "files": dict(sorted(per_file.items()))}


RULES = [
    ["MISSING_KEY_FIELD", "error", "Carrier, origin, destination, flight number, cancelled or diverted flag missing"],
    ["DATE_OUTSIDE_FILE", "error", "Flight date not in the month the file covers"],
    ["BAD_AIRPORT_CODE", "error", "Origin or destination is not a 3-character code"],
    ["SAME_ORIGIN_DEST", "error", "Origin equals destination"],
    ["BAD_SCHEDULED_TIME", "error", "Scheduled departure/arrival is not a valid hhmm time"],
    ["BAD_DISTANCE", "error", "Distance missing, ≤ 0 or > 6,000 miles"],
    ["BAD_CANCEL_CODE", "error", "Cancelled without a code A–D, or a code on a flight that operated"],
    ["MISSING_ARRIVAL", "error", "Completed flight without an arrival delay"],
    ["INCONSISTENT_DEL15", "error", "15-minute late flag disagrees with the arrival delay (or is missing)"],
    ["DUPLICATE_KEY", "error", "Same date, carrier, flight number, route and scheduled departure twice"],
    ["CAUSE_SUM_MISMATCH", "warning", "Delay-cause minutes do not add up to the arrival delay (±1 min)"],
    ["MISSING_TAIL", "warning", "No tail number (kept; excluded from aircraft joins)"],
]

SHOWCASE = [
    ("Busiest airports by movements", "Departures and arrivals come from different columns, so they are counted separately and combined.",
     """WITH mv AS (
  SELECT origin AS airport, count(*) AS departures, 0 AS arrivals
  FROM flights WHERE NOT cancelled GROUP BY 1
  UNION ALL
  SELECT dest, 0, count(*) FROM flights WHERE NOT cancelled GROUP BY 1)
SELECT airport, sum(departures) AS departures, sum(arrivals) AS arrivals,
       sum(departures + arrivals) AS movements
FROM mv GROUP BY airport ORDER BY movements DESC LIMIT 5"""),
    ("Traffic concentration (cumulative share)", "The running total must be computed over all airports before filtering to the ranks shown. Filtering first was a real bug (it reported 13% instead of 91%).",
     """WITH d AS (SELECT origin, count(*) AS n FROM flights WHERE NOT cancelled GROUP BY 1),
     r AS (SELECT n, row_number() OVER (ORDER BY n DESC) AS rk, sum(n) OVER () AS total FROM d),
     c AS (SELECT rk, sum(n) OVER (ORDER BY rk) / total AS cumulative_share FROM r)
SELECT rk AS top_n_airports, round(cumulative_share, 3) AS share_of_departures
FROM c WHERE rk IN (1, 10, 20, 50, 100) ORDER BY rk"""),
    ("Most variable routes", "Percentiles show the range a planner must cover; the phase standard deviations show where the variation comes from.",
     """SELECT origin || '-' || dest AS route, count(*) AS flights,
       round((percentile_cont(0.9) WITHIN GROUP (ORDER BY actual_elapsed_min)
            - percentile_cont(0.1) WITHIN GROUP (ORDER BY actual_elapsed_min))::numeric) AS p10_p90_min,
       round(stddev(taxi_out), 1) AS sd_taxi_out, round(stddev(air_time_min), 1) AS sd_airborne
FROM flights WHERE NOT cancelled AND NOT diverted
GROUP BY origin, dest HAVING count(*) >= 1500
ORDER BY p10_p90_min DESC LIMIT 5"""),
    ("The storm in the data", "A dip in operated traffic is checked against cancellation codes before calling it weather (code B).",
     """SELECT flight_date, count(*) AS scheduled,
       count(*) FILTER (WHERE cancelled) AS cancelled,
       count(*) FILTER (WHERE cancellation_code = 'B') AS weather_cancelled
FROM flights WHERE flight_date BETWEEN '2026-01-23' AND '2026-01-27'
GROUP BY flight_date ORDER BY flight_date"""),
    ("Reconciliation: every file fully loaded", "Rows recorded at load time must equal the rows actually in the table, per file.",
     """SELECT to_char(f.period, 'YYYY-MM') AS month, f.rows_loaded,
       (SELECT count(*) FROM flights x WHERE x.file_id = f.file_id) AS rows_in_table
FROM source_files f WHERE f.source = 'bts_ontime' AND f.status = 'loaded'
ORDER BY f.period LIMIT 4"""),
]


if __name__ == "__main__":
    import time

    t = time.time()
    s = build()
    print({k: f"{v / 1024:.0f} KB" for k, v in s.items()}, f"in {time.time() - t:.0f}s")

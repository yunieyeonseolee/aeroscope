"""Compute the numbers behind the research report (questions 1-4) into one JSON file.

  python -m aeroscope.report.data      # -> reports/web/report_data.json

Traffic = operated flights (not cancelled). Durations = completed flights (not cancelled, not diverted).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import text

from aeroscope import db
from aeroscope.config import ROOT

MIN_ROUTE_FLIGHTS = 1500  # directional routes need >= 1,500 completed flights for variability rankings

Q = {
    "window": """
        SELECT min(flight_date) AS first_date, max(flight_date) AS last_date, count(*) AS scheduled,
               count(*) FILTER (WHERE NOT cancelled) AS operated,
               count(*) FILTER (WHERE NOT cancelled AND NOT diverted) AS completed,
               count(DISTINCT origin) AS airports, count(DISTINCT carrier) AS carriers,
               count(DISTINCT (origin, dest)) AS routes, count(DISTINCT flight_date) AS days
        FROM flights""",
    # Q1 -------------------------------------------------------------------
    "airports_top": """
        WITH mv AS (
            SELECT origin AS airport, count(*) AS departures, 0 AS arrivals FROM flights WHERE NOT cancelled GROUP BY 1
            UNION ALL
            SELECT dest, 0, count(*) FROM flights WHERE NOT cancelled GROUP BY 1)
        SELECT m.airport, a.city, a.state, sum(departures) AS departures, sum(arrivals) AS arrivals,
               sum(departures + arrivals) AS movements
        FROM mv m LEFT JOIN airports a USING (airport)
        GROUP BY m.airport, a.city, a.state ORDER BY movements DESC LIMIT 20""",
    "airport_concentration": """
        WITH d AS (SELECT origin, count(*) AS n FROM flights WHERE NOT cancelled GROUP BY 1),
             r AS (SELECT n, row_number() OVER (ORDER BY n DESC) AS rk, sum(n) OVER () AS total FROM d),
             c AS (SELECT rk, sum(n) OVER (ORDER BY rk) / total AS cumulative_share, count(*) OVER () AS airports FROM r)
        -- cumulative total computed over ALL ranks first, then filtered (filtering first was a bug)
        SELECT rk, round(cumulative_share, 4) AS cumulative_share, airports FROM c
        WHERE rk IN (1, 5, 10, 20, 30, 50, 100) ORDER BY rk""",
    "routes_top": """
        SELECT least(origin, dest) || '-' || greatest(origin, dest) AS city_pair,
               count(*) AS flights, max(distance_mi) AS distance_mi, count(DISTINCT carrier) AS carriers
        FROM flights WHERE NOT cancelled
        GROUP BY 1 ORDER BY flights DESC LIMIT 20""",
    "carriers_volume": """
        SELECT f.carrier, c.name, c.carrier_type, count(*) AS flights,
               round(count(*)::numeric / sum(count(*)) OVER (), 4) AS share
        FROM flights f LEFT JOIN carriers c USING (carrier) WHERE NOT f.cancelled
        GROUP BY f.carrier, c.name, c.carrier_type ORDER BY flights DESC""",
    # Q2 -------------------------------------------------------------------
    "hourly": """
        SELECT dep_hour, count(*) AS flights,
               round(count(*)::numeric / (SELECT count(DISTINCT flight_date) FROM flights), 1) AS per_day
        FROM flights WHERE NOT cancelled GROUP BY dep_hour ORDER BY dep_hour""",
    "hourly_hubs": """
        SELECT origin AS airport, dep_hour, count(*) AS flights
        FROM flights WHERE NOT cancelled AND origin IN ('ATL', 'ORD', 'DEN', 'DFW', 'LAS')
        GROUP BY 1, 2 ORDER BY 1, 2""",
    "weekday": """
        WITH d AS (SELECT flight_date, day_of_week, count(*) AS n FROM flights WHERE NOT cancelled GROUP BY 1, 2)
        SELECT day_of_week, round(avg(n)) AS avg_flights_per_day, count(*) AS days FROM d GROUP BY 1 ORDER BY 1""",
    "monthly": """
        SELECT to_char(date_trunc('month', flight_date), 'YYYY-MM') AS month, count(*) AS flights,
               count(DISTINCT flight_date) AS days, round(count(*)::numeric / count(DISTINCT flight_date)) AS per_day
        FROM flights WHERE NOT cancelled GROUP BY 1 ORDER BY 1""",
    "daily_extremes": """
        WITH d AS (SELECT flight_date, count(*) AS n FROM flights WHERE NOT cancelled GROUP BY 1)
        (SELECT 'busiest' AS kind, flight_date, n FROM d ORDER BY n DESC LIMIT 5)
        UNION ALL (SELECT 'quietest', flight_date, n FROM d ORDER BY n LIMIT 5)""",
    "seasonal_airports": """
        WITH m AS (
            SELECT origin AS airport, EXTRACT(MONTH FROM flight_date)::int AS mon, count(*) AS n
            FROM flights WHERE NOT cancelled GROUP BY 1, 2),
        s AS (
            SELECT airport,
                   sum(n) FILTER (WHERE mon IN (6, 7, 8)) / 92.0 AS summer_per_day,
                   sum(n) FILTER (WHERE mon IN (12, 1, 2)) / 90.0 AS winter_per_day,
                   sum(n) AS total
            FROM m GROUP BY airport)
        SELECT s.airport, a.city, round(summer_per_day, 1) AS summer_per_day, round(winter_per_day, 1) AS winter_per_day,
               round(summer_per_day / NULLIF(winter_per_day, 0), 2) AS summer_to_winter
        FROM s LEFT JOIN airports a USING (airport) WHERE total >= 10000
        ORDER BY summer_to_winter DESC""",
    # Q3 -------------------------------------------------------------------
    "route_variability": f"""
        SELECT origin || '-' || dest AS route, origin, dest, max(distance_mi) AS distance_mi, count(*) AS flights,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY actual_elapsed_min) AS median_min,
               percentile_cont(0.9) WITHIN GROUP (ORDER BY actual_elapsed_min)
             - percentile_cont(0.1) WITHIN GROUP (ORDER BY actual_elapsed_min) AS p10_p90_spread,
               stddev(actual_elapsed_min) AS sd, stddev(taxi_out) AS sd_taxi_out, stddev(air_time_min) AS sd_air,
               stddev(taxi_in) AS sd_taxi_in,
               stddev(actual_elapsed_min) / avg(actual_elapsed_min) AS cv,
               avg(actual_elapsed_min - crs_elapsed_min) AS avg_vs_schedule
        FROM flights WHERE NOT cancelled AND NOT diverted
        GROUP BY origin, dest HAVING count(*) >= {MIN_ROUTE_FLIGHTS}""",
    "variance_components": """
        SELECT var_samp(actual_elapsed_min - avg_route) AS var_total,
               var_samp(taxi_out - avg_tout) AS var_taxi_out, var_samp(air_time_min - avg_air) AS var_air,
               var_samp(taxi_in - avg_tin) AS var_taxi_in
        FROM (SELECT f.*, avg(actual_elapsed_min) OVER r AS avg_route, avg(taxi_out) OVER r AS avg_tout,
                     avg(air_time_min) OVER r AS avg_air, avg(taxi_in) OVER r AS avg_tin
              FROM flights f WHERE NOT cancelled AND NOT diverted
              WINDOW r AS (PARTITION BY origin, dest)) x""",
    "registry": "SELECT registry_match, share FROM v_registry_match",
    "taxi_out_airports": """
        SELECT origin AS airport, a.city, count(*) AS flights, round(avg(taxi_out), 1) AS avg_taxi_out,
               round((percentile_cont(0.9) WITHIN GROUP (ORDER BY taxi_out))::numeric, 0) AS p90_taxi_out,
               round(stddev(taxi_out), 1) AS sd_taxi_out
        FROM flights f LEFT JOIN airports a ON a.airport = f.origin
        WHERE NOT cancelled AND NOT diverted GROUP BY origin, a.city HAVING count(*) >= 20000
        ORDER BY sd_taxi_out DESC LIMIT 15""",
    "direction_pairs": """
        WITH r AS (
            SELECT origin, dest, EXTRACT(MONTH FROM flight_date)::int AS mon,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY air_time_min) AS med_air
            FROM flights WHERE NOT cancelled AND NOT diverted
              AND (origin, dest) IN (('JFK','LAX'),('LAX','JFK'),('ATL','SEA'),('SEA','ATL'),('ORD','SFO'),('SFO','ORD'))
            GROUP BY 1, 2, 3)
        SELECT origin || '-' || dest AS route, mon, round(med_air::numeric) AS median_air_min FROM r ORDER BY 1, 2""",
}


def _clean(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def build() -> dict:
    eng = db.engine()
    out: dict = {"generated_at": datetime.now(UTC).isoformat(), "min_route_flights": MIN_ROUTE_FLIGHTS}
    with eng.connect() as cx:
        for name, sql in Q.items():
            rows = cx.execute(text(sql)).mappings().all()
            out[name] = [{k: _clean(v) for k, v in r.items()} for r in rows]
    out["registry_matched_share"] = next((r["share"] for r in out["registry"] if r["registry_match"] == "MATCHED"), None)
    rv = out.pop("route_variability")
    out["routes_ranked_n"] = len(rv)
    out["route_variability_abs"] = sorted(rv, key=lambda r: -r["p10_p90_spread"])[:15]
    out["route_variability_rel"] = sorted(rv, key=lambda r: -r["cv"])[:15]
    out["route_variability_least"] = sorted(rv, key=lambda r: r["cv"])[:10]
    out["route_spread_vs_distance"] = [{k: r[k] for k in ("route", "distance_mi", "p10_p90_spread", "flights")} for r in rv]
    ml = ROOT / "reports" / "ml" / "duration_metrics.json"
    out["ml"] = json.loads(ml.read_text()) if ml.exists() else None
    path = ROOT / "reports" / "web" / "report_data.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    import time

    t = time.time()
    d = build()
    print(f"wrote report_data.json in {time.time() - t:.0f}s ({d['routes_ranked_n']} routes ranked)")

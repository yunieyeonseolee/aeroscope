-- AeroScope reporting layer. Re-applied by `aeroscope db-upgrade`; materialised views are
-- refreshed after each ingest. Definitions: docs/SPEC.md section 8.
-- NOTE: no percent-sign literals in this file (it runs unparameterised through the DB driver).

DROP VIEW IF EXISTS
    v_registry_match, v_aircraft_age, v_aircraft_model,
    v_file_health, v_quarantine_summary, v_route_ranking, v_distance_bands, v_delay_causes_airport,
    v_delay_causes_carrier, v_weekday, v_hour_of_day, v_monthly_trend, v_carrier_scorecard,
    v_airport_arrivals, v_airport_departures, v_window CASCADE;
DROP MATERIALIZED VIEW IF EXISTS mv_aircraft_month, mv_origin_day, mv_dest_day, mv_hour_month, mv_route_month, mv_distance_month CASCADE;

-- ---------------------------------------------------------------------------
-- Materialised aggregates (one scan of flights each)
-- ---------------------------------------------------------------------------

-- Departures perspective: everything scheduled to depart from an airport.
CREATE MATERIALIZED VIEW mv_origin_day AS
SELECT
    flight_date, origin AS airport, carrier, day_of_week,
    count(*)                                                        AS scheduled,
    count(*) FILTER (WHERE cancelled)                               AS cancelled,
    count(*) FILTER (WHERE diverted)                                AS diverted,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted)          AS completed,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted AND NOT arr_del15) AS arr_on_time,
    count(*) FILTER (WHERE dep_delay IS NOT NULL)                   AS departed,
    count(*) FILTER (WHERE dep_del15)                               AS dep_del15,
    sum(dep_delay) FILTER (WHERE dep_delay IS NOT NULL)             AS sum_dep_delay,
    sum(arr_delay) FILTER (WHERE NOT cancelled AND NOT diverted)    AS sum_arr_delay,
    sum(taxi_out)                                                   AS sum_taxi_out,
    count(taxi_out)                                                 AS n_taxi_out,
    count(*) FILTER (WHERE cancellation_code = 'A')                 AS cancel_carrier,
    count(*) FILTER (WHERE cancellation_code = 'B')                 AS cancel_weather,
    count(*) FILTER (WHERE cancellation_code = 'C')                 AS cancel_nas,
    count(*) FILTER (WHERE cancellation_code = 'D')                 AS cancel_security,
    coalesce(sum(carrier_delay), 0)                                 AS min_carrier,
    coalesce(sum(weather_delay), 0)                                 AS min_weather,
    coalesce(sum(nas_delay), 0)                                     AS min_nas,
    coalesce(sum(security_delay), 0)                                AS min_security,
    coalesce(sum(late_aircraft_delay), 0)                           AS min_late_aircraft
FROM flights
GROUP BY flight_date, origin, carrier, day_of_week;
CREATE INDEX ON mv_origin_day (airport);
CREATE INDEX ON mv_origin_day (carrier, flight_date);

-- Arrivals perspective: everything scheduled to arrive at an airport.
CREATE MATERIALIZED VIEW mv_dest_day AS
SELECT
    flight_date, dest AS airport, carrier,
    count(*)                                                        AS scheduled,
    count(*) FILTER (WHERE cancelled)                               AS cancelled,
    count(*) FILTER (WHERE diverted)                                AS diverted,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted)          AS completed,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted AND NOT arr_del15) AS arr_on_time,
    sum(arr_delay) FILTER (WHERE NOT cancelled AND NOT diverted)    AS sum_arr_delay,
    sum(taxi_in)                                                    AS sum_taxi_in,
    count(taxi_in)                                                  AS n_taxi_in
FROM flights
GROUP BY flight_date, dest, carrier;
CREATE INDEX ON mv_dest_day (airport);

CREATE MATERIALIZED VIEW mv_hour_month AS
SELECT
    date_trunc('month', flight_date)::date                          AS month,
    carrier, dep_hour,
    count(*)                                                        AS scheduled,
    count(*) FILTER (WHERE cancelled)                               AS cancelled,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted)          AS completed,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted AND NOT arr_del15) AS arr_on_time,
    sum(arr_delay) FILTER (WHERE NOT cancelled AND NOT diverted)    AS sum_arr_delay
FROM flights
GROUP BY 1, 2, 3;

CREATE MATERIALIZED VIEW mv_route_month AS
SELECT
    date_trunc('month', flight_date)::date                          AS month,
    origin, dest, carrier,
    max(distance_mi)                                                AS distance_mi,
    count(*)                                                        AS scheduled,
    count(*) FILTER (WHERE cancelled)                               AS cancelled,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted)          AS completed,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted AND NOT arr_del15) AS arr_on_time,
    sum(arr_delay) FILTER (WHERE NOT cancelled AND NOT diverted)    AS sum_arr_delay
FROM flights
GROUP BY 1, 2, 3, 4;
CREATE INDEX ON mv_route_month (origin, dest);

CREATE MATERIALIZED VIEW mv_distance_month AS
SELECT
    date_trunc('month', flight_date)::date                          AS month,
    CASE WHEN distance_mi < 500 THEN '0-499'
         WHEN distance_mi < 1000 THEN '500-999'
         WHEN distance_mi < 1500 THEN '1000-1499'
         WHEN distance_mi < 2000 THEN '1500-1999'
         ELSE '2000+' END                                           AS distance_band,
    count(*)                                                        AS scheduled,
    count(*) FILTER (WHERE cancelled)                               AS cancelled,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted)          AS completed,
    count(*) FILTER (WHERE NOT cancelled AND NOT diverted AND NOT arr_del15) AS arr_on_time,
    sum(arr_delay) FILTER (WHERE NOT cancelled AND NOT diverted)    AS sum_arr_delay,
    sum(dep_delay) FILTER (WHERE dep_delay IS NOT NULL)             AS sum_dep_delay,
    count(*) FILTER (WHERE dep_delay IS NOT NULL)                   AS departed,
    sum(arr_delay - dep_delay) FILTER (WHERE NOT cancelled AND NOT diverted AND dep_delay IS NOT NULL) AS sum_time_made_up
FROM flights
GROUP BY 1, 2;

-- ---------------------------------------------------------------------------
-- Reporting views (cheap, on top of the aggregates)
-- ---------------------------------------------------------------------------

CREATE VIEW v_window AS
SELECT min(flight_date) AS first_date, max(flight_date) AS last_date, sum(scheduled) AS scheduled
FROM mv_origin_day;

-- Q1 airports, departures: delay and cancellation rates with volume.
CREATE VIEW v_airport_departures AS
SELECT
    o.airport, a.city, a.state,
    sum(scheduled)                                                  AS scheduled,
    sum(completed)                                                  AS completed,
    sum(cancelled)                                                  AS cancelled,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate,
    round(sum(dep_del15)::numeric / NULLIF(sum(departed), 0), 4)    AS dep_delay_rate,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(sum_dep_delay)::numeric / NULLIF(sum(departed), 0), 1) AS avg_dep_delay_min,
    round(sum(sum_taxi_out)::numeric / NULLIF(sum(n_taxi_out), 0), 1) AS avg_taxi_out_min
FROM mv_origin_day o LEFT JOIN airports a USING (airport)
GROUP BY o.airport, a.city, a.state;

-- Q1 airports, arrivals.
CREATE VIEW v_airport_arrivals AS
SELECT
    d.airport, a.city, a.state,
    sum(scheduled)                                                  AS scheduled,
    sum(completed)                                                  AS completed,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS arr_otp,
    round(sum(sum_arr_delay)::numeric / NULLIF(sum(completed), 0), 1) AS avg_arr_delay_min,
    round(sum(sum_taxi_in)::numeric / NULLIF(sum(n_taxi_in), 0), 1)   AS avg_taxi_in_min
FROM mv_dest_day d LEFT JOIN airports a USING (airport)
GROUP BY d.airport, a.city, a.state;

-- Q3 carriers by month.
CREATE VIEW v_carrier_scorecard AS
SELECT
    date_trunc('month', o.flight_date)::date                        AS month,
    o.carrier, c.name AS carrier_name, c.carrier_type,
    sum(scheduled)                                                  AS scheduled,
    sum(completed)                                                  AS completed,
    sum(arr_on_time)                                                AS arr_on_time,
    sum(cancelled)                                                  AS cancelled,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate,
    round(sum(sum_arr_delay)::numeric / NULLIF(sum(completed), 0), 1) AS avg_arr_delay_min
FROM mv_origin_day o LEFT JOIN carriers c USING (carrier)
GROUP BY 1, 2, 3, 4;

-- Q2 months (national).
CREATE VIEW v_monthly_trend AS
SELECT
    date_trunc('month', flight_date)::date                          AS month,
    sum(scheduled)                                                  AS scheduled,
    sum(completed)                                                  AS completed,
    sum(arr_on_time)                                                AS arr_on_time,
    sum(cancelled)                                                  AS cancelled,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate,
    round(sum(sum_arr_delay)::numeric / NULLIF(sum(completed), 0), 1) AS avg_arr_delay_min
FROM mv_origin_day
GROUP BY 1;

-- Q2 hour of day (scheduled departure hour, local time).
CREATE VIEW v_hour_of_day AS
SELECT
    dep_hour,
    sum(scheduled)                                                  AS scheduled,
    sum(completed)                                                  AS completed,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate,
    round(sum(sum_arr_delay)::numeric / NULLIF(sum(completed), 0), 1) AS avg_arr_delay_min
FROM mv_hour_month
GROUP BY dep_hour;

-- Q2 weekday (1 = Monday ... 7 = Sunday, BTS convention).
CREATE VIEW v_weekday AS
SELECT
    day_of_week,
    sum(scheduled)                                                  AS scheduled,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate
FROM mv_origin_day
GROUP BY day_of_week;

-- Q5 delay causes by carrier and by departure airport (minutes, delayed flights only).
CREATE VIEW v_delay_causes_carrier AS
SELECT
    o.carrier, c.name AS carrier_name,
    sum(min_carrier) AS carrier_min, sum(min_weather) AS weather_min, sum(min_nas) AS nas_min,
    sum(min_security) AS security_min, sum(min_late_aircraft) AS late_aircraft_min,
    sum(min_carrier + min_weather + min_nas + min_security + min_late_aircraft) AS total_delay_min
FROM mv_origin_day o LEFT JOIN carriers c USING (carrier)
GROUP BY o.carrier, c.name;

CREATE VIEW v_delay_causes_airport AS
SELECT
    airport,
    sum(scheduled) AS scheduled,
    sum(min_carrier) AS carrier_min, sum(min_weather) AS weather_min, sum(min_nas) AS nas_min,
    sum(min_security) AS security_min, sum(min_late_aircraft) AS late_aircraft_min,
    sum(min_carrier + min_weather + min_nas + min_security + min_late_aircraft) AS total_delay_min,
    sum(cancel_carrier) AS cancel_carrier, sum(cancel_weather) AS cancel_weather,
    sum(cancel_nas) AS cancel_nas, sum(cancel_security) AS cancel_security
FROM mv_origin_day
GROUP BY airport;

-- Q4 distance.
CREATE VIEW v_distance_bands AS
SELECT
    distance_band,
    sum(scheduled)                                                  AS scheduled,
    sum(completed)                                                  AS completed,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate,
    round(sum(sum_dep_delay)::numeric / NULLIF(sum(departed), 0), 1) AS avg_dep_delay_min,
    round(sum(sum_arr_delay)::numeric / NULLIF(sum(completed), 0), 1) AS avg_arr_delay_min,
    round(sum(sum_time_made_up)::numeric / NULLIF(sum(completed), 0), 1) AS avg_arr_minus_dep_delay_min
FROM mv_distance_month
GROUP BY distance_band;

CREATE VIEW v_route_ranking AS
SELECT
    origin, dest, max(distance_mi) AS distance_mi,
    sum(scheduled)                                                  AS scheduled,
    sum(completed)                                                  AS completed,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate,
    round(sum(sum_arr_delay)::numeric / NULLIF(sum(completed), 0), 1) AS avg_arr_delay_min,
    count(DISTINCT carrier)                                         AS carriers_n
FROM mv_route_month
GROUP BY origin, dest;

-- ---------------------------------------------------------------------------
-- Pipeline health
-- ---------------------------------------------------------------------------
CREATE VIEW v_file_health AS
SELECT
    f.period, f.file_id, f.status, f.rows_read, f.rows_loaded, f.rows_rejected,
    round(f.rows_rejected::numeric / NULLIF(f.rows_read, 0), 6)     AS reject_rate,
    f.error_counts, f.warning_counts, f.bytes, f.sha256, f.last_modified, f.loaded_at, f.run_id, f.message
FROM source_files f
ORDER BY f.period, f.file_id;

CREATE VIEW v_quarantine_summary AS
SELECT f.period, q.error_code, q.severity, count(*) AS rows_n
FROM quarantine q JOIN source_files f USING (file_id)
WHERE f.status = 'loaded'
GROUP BY f.period, q.error_code, q.severity;

-- ---------------------------------------------------------------------------
-- Aircraft (FAA registry join on tail number). The registry is a *current* snapshot:
-- an N-number reassigned since the flight would join to the wrong aircraft, so
-- implausible build years are labelled 'suspect' and excluded from age analysis.
-- ---------------------------------------------------------------------------
CREATE MATERIALIZED VIEW mv_aircraft_month AS
SELECT
    date_trunc('month', f.flight_date)::date                        AS month,
    f.carrier,
    CASE WHEN f.tail_number IS NULL THEN 'NO_TAIL'
         WHEN a.tail_number IS NULL THEN 'NOT_IN_REGISTRY'
         ELSE 'MATCHED' END                                         AS registry_match,
    a.manufacturer, a.model, a.num_seats,
    CASE WHEN a.year_mfr IS NULL THEN 'unknown'
         WHEN a.year_mfr < 1980
           OR EXTRACT(YEAR FROM f.flight_date) - a.year_mfr NOT BETWEEN 0 AND 45 THEN 'suspect'
         WHEN EXTRACT(YEAR FROM f.flight_date) - a.year_mfr < 5  THEN '00-04'
         WHEN EXTRACT(YEAR FROM f.flight_date) - a.year_mfr < 10 THEN '05-09'
         WHEN EXTRACT(YEAR FROM f.flight_date) - a.year_mfr < 15 THEN '10-14'
         WHEN EXTRACT(YEAR FROM f.flight_date) - a.year_mfr < 20 THEN '15-19'
         ELSE '20+' END                                             AS age_band,
    count(*)                                                        AS scheduled,
    count(*) FILTER (WHERE f.cancelled)                             AS cancelled,
    count(*) FILTER (WHERE NOT f.cancelled AND NOT f.diverted)      AS completed,
    count(*) FILTER (WHERE NOT f.cancelled AND NOT f.diverted AND NOT f.arr_del15) AS arr_on_time,
    sum(f.arr_delay) FILTER (WHERE NOT f.cancelled AND NOT f.diverted) AS sum_arr_delay,
    coalesce(sum(f.carrier_delay), 0)                               AS min_carrier
FROM flights f LEFT JOIN aircraft a ON a.tail_number = f.tail_number
GROUP BY 1, 2, 3, 4, 5, 6, 7;

CREATE VIEW v_registry_match AS
SELECT registry_match, sum(scheduled) AS scheduled,
       round(sum(scheduled)::numeric / sum(sum(scheduled)) OVER (), 4) AS share
FROM mv_aircraft_month GROUP BY registry_match;

CREATE VIEW v_aircraft_model AS
SELECT
    manufacturer, model, max(num_seats) AS num_seats,
    sum(scheduled)                                                  AS scheduled,
    count(DISTINCT carrier)                                         AS carriers_n,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate,
    round(sum(sum_arr_delay)::numeric / NULLIF(sum(completed), 0), 1) AS avg_arr_delay_min,
    round(sum(min_carrier)::numeric / sum(scheduled), 2)            AS carrier_delay_min_per_flight
FROM mv_aircraft_month
WHERE registry_match = 'MATCHED'
GROUP BY manufacturer, model;

-- Age vs punctuality, overall and within carrier (carrier mix confounds the overall view).
CREATE VIEW v_aircraft_age AS
SELECT
    carrier, age_band,
    sum(scheduled)                                                  AS scheduled,
    round(sum(arr_on_time)::numeric / NULLIF(sum(completed), 0), 4) AS otp,
    round(sum(cancelled)::numeric / sum(scheduled), 4)              AS cancel_rate,
    round(sum(min_carrier)::numeric / sum(scheduled), 2)            AS carrier_delay_min_per_flight
FROM mv_aircraft_month
WHERE registry_match = 'MATCHED' AND age_band NOT IN ('unknown', 'suspect')
GROUP BY GROUPING SETS ((carrier, age_band), (age_band));

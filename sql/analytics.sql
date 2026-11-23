-- AeroScope analytics: one query per question in docs/SPEC.md section 2.
--   psql aeroscope -f sql/analytics.sql
-- Rankings require >= 500 scheduled flights in the window (reporting.min_flights_for_ranking).

-- Q1a. Airports where departures are most often delayed 15+ min.
SELECT airport, city, scheduled, dep_delay_rate, cancel_rate, avg_dep_delay_min, avg_taxi_out_min
FROM v_airport_departures WHERE scheduled >= 500
ORDER BY dep_delay_rate DESC LIMIT 15;

-- Q1b. Airports with the worst arrival on-time performance.
SELECT airport, city, scheduled, arr_otp, avg_arr_delay_min, avg_taxi_in_min
FROM v_airport_arrivals WHERE scheduled >= 500
ORDER BY arr_otp LIMIT 15;

-- Q1c. Busiest airports and how they perform (volume context for the rankings above).
SELECT airport, city, scheduled, otp, cancel_rate
FROM v_airport_departures ORDER BY scheduled DESC LIMIT 15;

-- Q2a. Months: OTP, cancellations, average arrival delay.
SELECT to_char(month, 'YYYY-MM') AS month, scheduled, otp, cancel_rate, avg_arr_delay_min
FROM v_monthly_trend ORDER BY month;

-- Q2b. Hour of day (scheduled local departure hour): delays build up through the day.
SELECT dep_hour, scheduled, otp, cancel_rate, avg_arr_delay_min FROM v_hour_of_day ORDER BY dep_hour;

-- Q2c. Day of week (1 = Monday).
SELECT day_of_week, scheduled, otp, cancel_rate FROM v_weekday ORDER BY day_of_week;

-- Q3. Carrier on-time performance over the whole window, ranked.
SELECT carrier, carrier_name, carrier_type, sum(scheduled) AS scheduled,
       round(sum(arr_on_time)::numeric / sum(completed), 4) AS otp,
       round(sum(cancelled)::numeric / sum(scheduled), 4) AS cancel_rate,
       rank() OVER (ORDER BY sum(arr_on_time)::numeric / sum(completed) DESC) AS otp_rank
FROM v_carrier_scorecard GROUP BY carrier, carrier_name, carrier_type ORDER BY otp_rank;

-- Q3b. Carrier OTP trend: change between the first and last month of the window.
WITH bounds AS (SELECT min(month) AS m0, max(month) AS m1 FROM v_carrier_scorecard)
SELECT s.carrier, s.carrier_name,
       max(s.otp) FILTER (WHERE s.month = b.m0) AS otp_first_month,
       max(s.otp) FILTER (WHERE s.month = b.m1) AS otp_last_month,
       max(s.otp) FILTER (WHERE s.month = b.m1) - max(s.otp) FILTER (WHERE s.month = b.m0) AS change
FROM v_carrier_scorecard s CROSS JOIN bounds b
GROUP BY s.carrier, s.carrier_name ORDER BY change DESC NULLS LAST;

-- Q4. Distance: are longer flights later? (negative arr-minus-dep = time recovered in the air)
SELECT * FROM v_distance_bands
ORDER BY array_position(ARRAY['0-499','500-999','1000-1499','1500-1999','2000+'], distance_band);

-- Q5a. What causes delay minutes, by carrier (shares).
SELECT carrier, carrier_name, total_delay_min,
       round(carrier_min::numeric / total_delay_min, 3) AS carrier_share,
       round(weather_min::numeric / total_delay_min, 3) AS weather_share,
       round(nas_min::numeric / total_delay_min, 3) AS nas_share,
       round(late_aircraft_min::numeric / total_delay_min, 3) AS late_aircraft_share
FROM v_delay_causes_carrier WHERE total_delay_min > 0 ORDER BY total_delay_min DESC;

-- Q5b. Airports where weather or the air traffic system (NAS) drive the most delay minutes.
SELECT airport, scheduled, total_delay_min,
       round((weather_min + nas_min)::numeric / NULLIF(total_delay_min, 0), 3) AS weather_plus_nas_share,
       round(total_delay_min::numeric / scheduled, 1) AS delay_min_per_scheduled_flight
FROM v_delay_causes_airport WHERE scheduled >= 500
ORDER BY delay_min_per_scheduled_flight DESC LIMIT 15;

-- Q5c. Why flights were cancelled (A carrier, B weather, C NAS, D security), nationally.
SELECT sum(cancel_carrier) AS carrier, sum(cancel_weather) AS weather, sum(cancel_nas) AS nas,
       sum(cancel_security) AS security
FROM v_delay_causes_airport;

-- Q8. Least punctual busy routes.
SELECT origin, dest, distance_mi, scheduled, otp, cancel_rate, avg_arr_delay_min, carriers_n
FROM v_route_ranking WHERE scheduled >= 500 ORDER BY otp LIMIT 15;

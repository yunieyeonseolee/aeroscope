# Data dictionary

## Source → target mapping (BTS On-Time Performance → `flights`)
| BTS column | `flights` column | Notes |
|---|---|---|
| FlightDate | flight_date | Partition key (monthly range partitions `flights_yYYYYmMM`) |
| DayOfWeek | day_of_week | 1 = Monday … 7 = Sunday |
| Reporting_Airline | carrier | Reporting (operating) carrier; names in `carriers` |
| Flight_Number_Reporting_Airline | flight_number | |
| Tail_Number | tail_number | Upper-cased; `N` prefix added when missing (e.g. `327NV` → `N327NV`) |
| Origin / Dest | origin / dest | 3-character codes; city and state go to `airports` |
| CRSDepTime / CRSArrTime | crs_dep_time / crs_arr_time | Scheduled local time, hhmm |
| (derived) | dep_hour | crs_dep_time ÷ 100, 2400 → 0 |
| DepTime, DepDelay, DepDel15 | dep_time, dep_delay, dep_del15 | Minutes; negative = early |
| TaxiOut / TaxiIn | taxi_out / taxi_in | Minutes |
| ArrTime, ArrDelay, ArrDel15 | arr_time, arr_delay, arr_del15 | `arr_del15` is the Phase 2 label |
| Cancelled, CancellationCode | cancelled, cancellation_code | A carrier, B weather, C NAS, D security |
| Diverted | diverted | Diverted flights have no arrival delay |
| CRSElapsedTime, ActualElapsedTime, AirTime | crs_elapsed_min, actual_elapsed_min, air_time_min | |
| Distance | distance_mi | Statute miles |
| CarrierDelay … LateAircraftDelay | carrier_delay, weather_delay, nas_delay, security_delay, late_aircraft_delay | Present only when ArrDel15 = 1; sum to ArrDelay |
| (provenance) | file_id | → `source_files` (URL, SHA-256, size, Last-Modified) |

Not loaded: diversion detail columns (Div1–Div5), first-departure and gate-return fields, and duplicated
geography codes (WAC, FIPS, city market IDs).

## Tables
| Table | Grain | Key points |
|---|---|---|
| load_runs | one command run | status success / partial / failed; file and row counts |
| source_files | one version of one monthly file | `UNIQUE (source, period, sha256)`; exactly one `loaded` row per month (partial unique index); older versions `superseded` |
| flights | one scheduled flight | PK (flight_date, carrier, flight_number, origin, dest, crs_dep_time); CHECKs on day_of_week, dep_hour, distance, cancellation code |
| quarantine | one rejected (error) or flagged (warning) source row | row_number = line in the source CSV; details = identifying fields |
| airports | one airport code | city, state from the latest loaded month |
| carriers | one reporting carrier | name, type (mainline / ultra-low-cost / regional) from config |

## Materialised views (refreshed after each ingest)
| View | Grain |
|---|---|
| mv_origin_day | flight_date × departure airport × carrier |
| mv_dest_day | flight_date × arrival airport × carrier |
| mv_hour_month | month × carrier × scheduled departure hour |
| mv_route_month | month × origin × dest × carrier |
| mv_distance_month | month × distance band |

## Metrics
- **OTP** = completed flights with ArrDel15 = 0 ÷ completed flights (completed = not cancelled, not diverted).
- **Departure delay rate** = DepDel15 = 1 ÷ flights with a departure time.
- **Cancellation rate** = cancelled ÷ scheduled.
- **Delay minutes by cause**: sums of the five cause columns (delayed flights only).

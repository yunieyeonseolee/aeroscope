# AeroScope: US Air Traffic & Operational Efficiency Analysis

**Scope:** every scheduled US domestic flight by reporting carriers, October 2025 – September 2026 (7,057,696 flights)
**Sources:** US Department of Transportation (BTS On-Time Performance) and the FAA Aircraft Registry, both public domain
**Tools:** Python, PostgreSQL, SQL, scikit-learn

---

## Executive summary

US domestic air traffic is concentrated, follows a predictable daily and seasonal rhythm, and is less predictable on the
ground than in the air.

- **Concentration:** 20 of 361 airports handle 52% of departures; 100 handle 91%.
- **Timing:** departures peak at 07:00. Saturday runs 14% below Friday. Seasonal swings at individual airports reach 2.3×.
- **Variability:** taxi-out is the largest source of flight-time variability within a route (45%), ahead of airborne
  time (34%). The least predictable routes are long westbound flights out of the New York airports.
- **Prediction:** a machine-learning model predicts flight duration only 2% better than the airline schedule once
  average schedule padding is removed. The airline schedule already captures most of what is predictable from
  schedule data.

**Main recommendations:** set flight-time buffers by airport, hour and season rather than uniformly; protect
turnaround buffers where aircraft rotate quickly; and add weather and wind data before investing in a predictive model.

---

## 1. Business context and objectives

Airlines publish a scheduled flight time for every flight. If it is too short, flights arrive late and delays carry
over to the aircraft's next flight. If it is too long, aircraft and crews sit idle. Airports face the same trade-off
when planning gates and runway capacity.

This analysis looks at the network from an operations-planning perspective and answers four questions:

| # | Question | Why it matters |
|---|---|---|
| Q1 | Which airports and routes carry the most traffic? | Where capacity and disruption have the widest impact |
| Q2 | How does traffic vary by hour, weekday and season? | When the system is under the most pressure |
| Q3 | Which routes have the least predictable flight time, and why? | Where schedule buffers are most often wrong |
| Q4 | Can a model predict flight duration better than the published schedule? | Whether predictive modelling is worth the investment |

---

## 2. Data and scope

| Item | Detail |
|---|---|
| Primary source | BTS Airline On-Time Performance: one record per scheduled flight, with scheduled and actual times, taxi-out, airborne time, taxi-in, delays and cancellations |
| Enrichment | FAA Aircraft Registry joined on tail number (aircraft model and year of manufacture); 99.4% of flights matched |
| Period | 1 Oct 2025 – 30 Sep 2026 (12 months, 365 days) |
| Volume | 7,057,696 scheduled flights; 6,922,507 operated; 6,901,247 completed (not diverted) |
| Coverage | 361 airports, 7,132 directional routes, 14 reporting airlines |
| Out of scope | International, cargo, charter and private flights; airlines that do not report to the US DOT |

---

## 3. Definitions (KPIs)

| Metric | Definition |
|---|---|
| Operated flight | Scheduled flight that was not cancelled |
| Completed flight | Operated flight that was not diverted |
| Movements | Departures + arrivals at an airport |
| Flight duration | Actual gate-to-gate time = taxi-out + airborne time + taxi-in |
| Variability (spread) | Difference between the 90th and 10th percentile of a route's duration (P90 − P10) |
| Variance share | Share of within-route duration variance from each phase (taxi-out, airborne, taxi-in) |
| On-time performance (OTP) | Completed flights arriving less than 15 minutes late ÷ completed flights (US DOT definition) |
| Schedule padding | Scheduled flight time minus actual flight time |
| MAE / RMSE | Mean absolute error / root-mean-square error of predicted duration, in minutes |

Rankings of airports and routes include only those with enough flights to be reliable (at least 1,500 completed flights
for route variability).

---

## 4. Methodology

1. **Collection and validation.** Downloaded 12 monthly files and checked every row against 12 rules (valid airports
   and dates, consistent cancellation codes, plausible distances, no duplicates and so on). Failing rows are kept in a
   quarantine table rather than silently dropped. Result: **0 of 7,057,696 rows rejected**; 18,623 rows flagged with
   warnings (missing tail numbers, delay causes not adding up).
2. **Storage.** Loaded into a month-partitioned PostgreSQL database, with summary views for each analysis.
3. **Descriptive analysis (Q1–Q2).** Traffic volumes by airport, route, hour, weekday and month in SQL, normalised to
   flights per day so that months of different lengths compare fairly.
4. **Variability analysis (Q3).** Percentile spreads by route; variance decomposition into taxi-out, airborne time and
   taxi-in; month-by-direction comparisons to isolate wind effects.
5. **Predictive modelling (Q4).** Regression models (ridge, gradient boosting) using only information known when a flight
   is scheduled. Trained on Oct 2025 – Jun 2026 and tested on Jul – Sep 2026, months the model never saw. Benchmarked
   against the published schedule, the schedule corrected for average padding, and the route's historical median.
6. **Verification.** Key figures were cross-checked between SQL, Python and the reporting layer. Three errors were caught
   this way and corrected before publishing (see *Data quality and verification*).

---

## 5. Findings

### Q1. Traffic is concentrated in a few hubs

| Airport | Movements (Oct 2025 – Sep 2026) |
|---|---|
| Chicago O'Hare (ORD) | 711,459 |
| Denver (DEN) | 635,031 |
| Atlanta (ATL) | 618,607 |
| Dallas/Fort Worth (DFW) | 611,129 |
| Phoenix (PHX) | 393,666 |

- The four largest hubs each handle at least 1.5× the traffic of the fifth.
- **Cumulative share of departures:** top 20 airports 52%, top 50 78%, top 100 91%.
- **Busiest city pairs (both directions):** Los Angeles–San Francisco (23,041 flights), New York LaGuardia–Chicago O'Hare
  (22,022), New York JFK–Los Angeles (20,022).
- **Airline share of operated flights:** Southwest 19.9%, Delta 14.8%, American 14.0%, SkyWest 12.2%, United 11.9%.

**Implication:** disruption at a handful of hubs affects a large share of the network, so hub-level operations
deserve priority in planning and monitoring.

### Q2. Traffic follows a morning peak, a midweek and Saturday dip, and a summer high

- **By hour:** departures start at 05:00 and peak at **07:00 (1,415 per day)**. They hold a plateau of 1,100–1,200 an hour
  through the day and taper from 19:00. Almost nothing departs between 01:00 and 04:59.
- **By weekday:** Friday is busiest (19,957 flights a day) and **Saturday quietest (17,223, −14%)**. Tuesday and
  Wednesday also dip.
- **By month:** June 2026 averaged 19,919 flights a day; January 2026 averaged 16,722. January was lowered further by a
  storm: on 25 January, **8,252 of 18,675 scheduled flights (44%) were cancelled for weather**.
- **By airport:** seasonality differs sharply. Portland ME (2.30×), Valparaiso FL (2.00×) and Anchorage (1.86×) are
  busiest in summer. West Palm Beach (2.2× busier in winter), Palm Springs and Fort Myers peak in winter.

**Implication:** capacity pressure is predictable by hour and season, and seasonality has to be planned airport by
airport. A single network-wide pattern would misstate leisure airports.

### Q3. Flight time is least predictable on the ground, at congested hubs

- **Most variable routes:** long westbound flights from New York. Newark→San Francisco has a **62-minute** P10–P90
  spread; Newark→Los Angeles 60; LaGuardia→Dallas/Fort Worth 59.
- **Where the variation comes from (within routes):** **taxi-out 45%**, airborne time 34%, taxi-in 20%.
- **Least predictable taxi-out:** LaGuardia, Newark, JFK and Chicago O'Hare, each with a standard deviation of 15–16
  minutes.
- **Winds:** New York JFK→Los Angeles takes **33 minutes longer in the air in January than in July** (341 vs 308 min
  median airborne time), because it flies into the stronger winter jet stream. The return direction shows the opposite
  pattern.
- **Relative terms:** short feeder flights into congested hubs (e.g. Charlotte→Greenville-Spartanburg, Chicago O'Hare→South Bend) vary
  by almost 29% of their typical duration. Hawaii–West Coast routes are the most stable (under 4%).
- **Padding:** flights finish **5.7 minutes earlier than scheduled** on average.

**Supporting analysis: how delays spread.** Airlines attribute **40% of all delay minutes to late-arriving aircraft**,
more than any other cause. To see how this depends on turnaround time, I linked each flight to the same aircraft's
previous flight that day at the same airport (5.1 million linked pairs) and compared how often the next departure left
15+ minutes late:

| Scheduled time on the ground | Next departure late (inbound on time) | Next departure late (inbound late) |
|---|---|---|
| under 35 min | 22% | 95% |
| 35–44 min | 15% | 93% |
| 45–59 min | 11% | 86% |
| 60–89 min | 10% | 69% |
| 90–179 min | 10% | 43% |

**Implication:** a uniform schedule buffer is wrong in both directions. It is too short for New York departures at
peak times and westbound flights in winter, and longer than needed elsewhere. Turnaround time is the main lever for
stopping delays from spreading.

### Q4. A model adds little over a corrected schedule

Tested on 708,287 flights from July – September 2026:

| Approach | MAE (min) | RMSE (min) | Within 10 min |
|---|---|---|---|
| Published airline schedule | 12.0 | 16.0 | 52% |
| Route median (historical) | 11.2 | 16.6 | 62% |
| Schedule minus average padding | 10.2 | 15.2 | 63% |
| Ridge regression | 10.5 | 15.4 | 62% |
| **Gradient boosting** | **10.0** | **15.4** | **66%** |

- The model beats the published schedule by 17%, but beats a one-line correction (subtracting average padding) by only
  **2%** on MAE and is slightly worse on RMSE.
- Almost all predictive value comes from the route's historical median and the scheduled time. Aircraft age contributes
  nothing.
- The model is better on short flights (8.5 vs 9.2 min error) and worse on long flights (13.4 vs 12.9), where winds
  dominate.

**Implication:** with schedule data alone, a predictive model is not worth deploying. The remaining error comes from
congestion and weather, which this dataset does not contain.

---

## 6. Recommendations

| # | Recommendation | Evidence |
|---|---|---|
| 1 | Correct schedule padding before building a model: recalibrate scheduled flight times by route and season instead of a network-wide average. | Removing average padding captures most of the model's gain (Q4) |
| 2 | Size buffers by airport and departure hour, with extra taxi-out allowance at the New York airports and Chicago O'Hare during peaks. | Taxi-out is 45% of variability; these airports have the highest taxi-out spread (Q3) |
| 3 | Make westbound transcontinental flight times seasonal. | JFK→LAX airborne time varies by 33 minutes between January and July (Q3) |
| 4 | Protect turnaround buffers of 60 minutes or more on rotations where inbound delays are common. | The chance of a late inbound causing a late departure falls from 95% to 43% as ground time grows (Q3) |
| 5 | Acquire weather and upper-air wind data before investing further in prediction. | Residual model error is concentrated on long flights and in seasonal shifts (Q4) |

These recommendations rest on 12 months of observational data. They identify where to look and what to test, not
guaranteed savings.

---

## 7. Data quality and verification

| Check | Result |
|---|---|
| Rows validated | 7,057,696 (12 of 12 monthly files) |
| Rows rejected | 0 |
| Rows flagged | 18,623 (18,465 missing tail number; 158 delay causes not adding up) |
| Duplicate flights | 0 |
| Load reconciliation | Rows loaded equal rows stored for every file |
| FAA registry match | 99.4% of flights; 0.36% not in the current registry; 0.26% without a tail number |

**Errors caught during analysis and corrected before publishing:**
- A model feature was available in training months but missing in test months. Test error was 48 minutes vs 8 in
  training. I removed the feature and added a regression test.
- A cumulative-share query filtered before summing and reported that the top 100 airports handle 13% of traffic. The
  correct figure is 91%.
- A draft statement that the largest hubs had "almost double" the traffic of the fifth; the data shows 1.55×.

---

## 8. Assumptions and limitations

- **Coverage:** only airlines that report to the US DOT. Regional airlines (Envoy, SkyWest, PSA, Republic) are reported
  separately from the brands they fly for.
- **Reported times:** flight times are reported by airlines and taken as accurate.
- **No external drivers:** weather, wind and air-traffic-control programmes are not in the data, so causes are inferred
  from patterns (e.g. direction and season for winds), not measured.
- **One seasonal cycle:** twelve months cannot separate normal seasonality from one-off events such as the January 2026
  storm.
- **Registry snapshot:** the FAA registry reflects aircraft as of November 2026. Tail numbers reassigned since a flight
  could match the wrong aircraft, so implausible aircraft ages are excluded.
- **Observational data:** findings show associations, not proven causes.

---

## 9. Next steps

1. Add NOAA weather and upper-air wind data, then re-test the duration model (Q4).
2. Extend to 24+ months to separate normal seasonality from one-off events.
3. Quantify the cost of delay that spreads to later flights, to put a value on turnaround buffers.
4. Compare with European traffic patterns using EUROCONTROL's OPDI data.

---

## Appendix A. Deliverables

- **Interactive case-study site** (`reports/site/`): research questions, a filterable dashboard (month, airline,
  airport), a route explorer, the methodology, and a duration estimator for the 150 busiest routes.
- **Research report** (`reports/web/index.html`): the four questions with charts and data tables.
- **SQL** (`sql/`): the queries behind each finding, reporting views and data-quality checks.
- **Documentation** (`docs/`): [project specification](docs/SPEC.md), [architecture and design decisions](docs/architecture.md),
  [data dictionary](docs/data_dictionary.md).

## Appendix B. Tech stack

| Area | Tools |
|---|---|
| Language | Python 3.11+ |
| Data processing | pandas, NumPy |
| Data collection | httpx (streaming downloads, retries, exponential backoff), SHA-256 file fingerprints |
| Database | PostgreSQL 16: range partitions, materialised views, window functions, percentiles, `COPY` bulk loads |
| Database access & schema | SQLAlchemy 2, psycopg 3, Alembic migrations |
| Validation & config | Pydantic, YAML |
| Machine learning | scikit-learn: HistGradientBoosting, Ridge, permutation importance |
| Testing | pytest (33 tests, unit and PostgreSQL integration), respx |
| Visualisation | HTML, CSS and JavaScript with hand-written SVG charts (no chart libraries) |

## Appendix C. Reproducing the analysis

Requirements: Python 3.11+ and PostgreSQL 16+.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
createdb aeroscope && createdb aeroscope_test

python -m aeroscope db-upgrade          # create tables and views
python -m aeroscope ingest              # download, validate and load Oct 2025 – Sep 2026 (~350 MB)

# The FAA website blocks automated downloads; save this file in a browser to data/raw/faa/:
#   https://registry.faa.gov/database/ReleasableAircraft.zip
python -m aeroscope load-faa

python -m aeroscope.ml.train             # train and evaluate the duration models
python -m aeroscope.site.build --refresh # build the case-study site into reports/site/
python -m http.server -d reports/site 8000

psql aeroscope -f sql/analytics.sql     # queries behind each finding
pytest -q
```

## Appendix D. Background

The project began as a flight-fare analysis. Real, current fare data turned out not to be available to individuals
through legitimate channels: the main free API had been retired, and the remaining live APIs are invite-only or require a
verified business. Rather than use scraped or simulated prices, I re-scoped the analysis to flight operations, where
official data is public, detailed and published monthly, and reused the pipeline design.

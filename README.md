# AeroScope: US Air Traffic & Operational Efficiency

AeroScope is a data project built on **every scheduled US domestic flight from October 2025 to September 2026:
7,057,696 flights** published by the US Department of Transportation. It covers the full path from raw government files
to answers: a tested ingestion pipeline, a PostgreSQL warehouse, SQL analysis, a flight-duration model, and an
interactive case-study website.

The analysis focuses on **air traffic and operational efficiency**: where traffic concentrates, when it peaks, which
routes have the least predictable flight times, and whether machine learning can predict flight duration better than
the airline's own schedule.

---

## Research questions and findings

| # | Question | Finding |
|---|---|---|
| 1 | Which airports and routes carry the most traffic? | Traffic is highly concentrated. Chicago O'Hare, Denver, Atlanta and Dallas/Fort Worth each handled over 600,000 takeoffs and landings. The top 20 of 361 airports handle **52%** of departures; the top 100 handle **91%**. The busiest city pair is Los Angeles–San Francisco (23,041 flights). |
| 2 | How does traffic change by hour, weekday and season? | Departures peak at **07:00** (about 1,415 per day). Saturday is **14%** quieter than Friday. June 2026 averaged 19,919 flights a day vs 16,722 in January 2026, which included a winter storm (on 25 Jan, 44% of flights were cancelled for weather). Portland, Maine is 2.3× busier in summer; West Palm Beach is 2.2× busier in winter. |
| 3 | Which routes have the least predictable flight time? | Long westbound flights from New York. Newark→San Francisco varies by **62 minutes** between its 10th and 90th percentile. Within a route, **taxi-out** accounts for 45% of the variation, time in the air 34% and taxi-in 20%. Prevailing winds make New York→Los Angeles about 33 minutes longer in January than in July. |
| 4 | Can a model predict flight duration better than the schedule? | Only slightly. A gradient-boosting model is off by **10.0 minutes** on average vs 12.0 for the published schedule, but only **2%** better than the schedule corrected for average padding, and slightly worse on RMSE. Almost all of its accuracy comes from the route's typical duration and the scheduled time; aircraft age adds nothing. Weather and wind data would be the next step. |

Other patterns in the data: 76.8% of flights arrived on time (less than 15 minutes late); on-time performance falls
from 91.5% for 05:00 departures to 66.5% by 20:00 as delays build up during the day; and late-arriving aircraft cause
40% of all delay minutes.

---

## What's in the project

**Data pipeline**
- Downloads the monthly BTS files with retries, backoff and a circuit breaker, and records each file's SHA-256
  fingerprint, size and publication date.
- Parses 40 of the 109 source columns with explicit types (about 3.5 seconds per month).
- Applies 12 validation rules. Rows that fail are kept in a quarantine table with the rule and line number, never
  silently dropped. On the real data, **0 of 7,057,696 rows were rejected** and 18,623 were flagged with warnings.
- Loads each month into a month-partitioned PostgreSQL table in a single transaction. Re-running with an unchanged file
  does nothing; a revised file replaces its month; a corrupt download leaves existing data untouched.

**Analysis**
- Materialised views pre-aggregate the 7 million rows; reporting views and SQL queries answer each research question.
- The FAA Aircraft Registry is joined on tail number to add aircraft model and age (99.4% of flights matched). Only
  aircraft columns are read; the registry's owner names and addresses never enter the database.

**Model**
- Predicts actual gate-to-gate time using only what is known when a flight is scheduled.
- Trained on October 2025 – June 2026 and tested on July – September 2026, so it is always judged on months it has not
  seen.
- Compared against strong baselines, including the airline's scheduled time. A unit test fails if any feature measured
  during the flight (taxi time, delays and so on) is used.

**Interactive case-study site**
A static website (no frameworks or chart libraries) with five sections:
- **Overview:** the questions, the answers and the project history.
- **Dashboard:** filters by month, airline and airport, plus a route explorer. Figures are calculated from the full
  dataset in the browser, so they match the SQL results exactly.
- **How it's built:** the pipeline step by step, data-quality rules with real counts, source-file fingerprints, SQL
  queries with results, and issues found during testing.
- **Model:** the evaluation, plus a duration estimator for the 150 busiest routes.
- **By role:** what the project shows for systems, business, operations, consulting and data/AI roles.

---

## Tech stack

| Area | Tools |
|---|---|
| Language | Python 3.11+ |
| Data processing | pandas, NumPy |
| Downloads | httpx (streaming, retries, exponential backoff) |
| Database | PostgreSQL 16: range partitions, materialised views, window functions, `COPY` bulk loads |
| Database access & migrations | SQLAlchemy 2, psycopg 3, Alembic |
| Configuration & validation | YAML config, Pydantic |
| Machine learning | scikit-learn (HistGradientBoosting, Ridge, permutation importance), joblib |
| Testing | pytest (unit and PostgreSQL integration tests), respx (HTTP mocking) |
| Website | HTML, CSS and JavaScript with hand-written SVG charts; light and dark mode; mobile layout |
| Logging | Structured JSON logs with run IDs |

---

## Data sources

| Source | Used for | Licence |
|---|---|---|
| [BTS Airline On-Time Performance](https://www.transtats.bts.gov/) (US Department of Transportation) | Every scheduled domestic flight by reporting carriers: scheduled and actual times, taxi-out, airborne time, taxi-in, delays, cancellations | US government work, public domain |
| [FAA Aircraft Registry](https://registry.faa.gov/database/ReleasableAircraft.zip) | Aircraft manufacturer, model and year, joined on tail number | US government work, public domain |

Raw downloads (about 350 MB) are not stored in this repository; the pipeline downloads them.

---

## Running it

Requirements: Python 3.11+ and PostgreSQL 16+.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
createdb aeroscope && createdb aeroscope_test

python -m aeroscope db-upgrade          # create tables and views
python -m aeroscope ingest              # download, validate and load Oct 2025 – Sep 2026 (~350 MB)

# The FAA website blocks automated downloads, so download this file in a browser:
#   https://registry.faa.gov/database/ReleasableAircraft.zip  →  data/raw/faa/
python -m aeroscope load-faa

python -m aeroscope.ml.train             # train and evaluate the duration model (~1 min)
python -m aeroscope.site.build --refresh # build the website into reports/site/
python -m http.server -d reports/site 8000   # open http://localhost:8000

psql aeroscope -f sql/analytics.sql     # the SQL behind each finding
pytest -q                               # 33 tests
```

---

## Repository layout

```
config/aeroscope.yaml        months to load, source URLs, validation limits, airline names
src/aeroscope/
  download.py, bts.py        downloading and parsing the BTS files
  validate.py, load.py       validation rules and transactional month loads
  faa.py                     FAA registry import (aircraft columns only)
  ml/                        features (with the leakage guard) and model training
  site/                      website data builder and front end (web/)
  report/                    standalone research report
migrations/                  database schema (Alembic)
sql/                         reporting views, analysis queries, data-quality checks
tests/                       unit and PostgreSQL integration tests
docs/                        specification, architecture, data dictionary
```

More detail: [project specification](docs/SPEC.md) · [architecture and design decisions](docs/architecture.md) ·
[data dictionary](docs/data_dictionary.md).

---

## Limitations

- Covers domestic flights by airlines that report to the US Department of Transportation. International, cargo, charter
  and private flights are not included.
- Flight times are reported by airlines. Weather and wind are not in the data, which limits the duration model.
- The FAA registry is a current snapshot. A tail number reassigned since a flight would match today's aircraft, so
  implausible aircraft ages are excluded from the age analysis.
- Twelve months is a single seasonal cycle, so seasonal effects can't be separated from one-off events such as the
  January 2026 storm.

---

## Background

AeroScope started as a fare-price project. While building its pipeline I found that real, current fare data isn't
available to individuals through legitimate channels: the main free API had been retired, and the remaining live APIs
are invite-only or require a verified business. Rather than use scraped or simulated prices, I changed the question to flight operations,
where official data is public, detailed and published monthly, and kept the pipeline design.

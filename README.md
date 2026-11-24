# AeroScope

An end-to-end analytics project on **US domestic air traffic**. It ingests a year of official flight records
(7.06 million flights, Oct 2025 – Sep 2026) into PostgreSQL, validates every row, analyses traffic and flight-time
variability in SQL, and tests whether machine learning can predict flight duration better than the airline schedule.
The results are published as an interactive case-study site with a filterable dashboard.

**Python · PostgreSQL · SQL · scikit-learn · HTML/CSS/JS (hand-built SVG charts)**

📄 **[Read the full analysis report](docs/REPORT.md)**

---

## Research questions

| # | Question | Headline result |
|---|---|---|
| 1 | Which airports and routes carry the most traffic? | 20 of 361 airports handle 52% of departures; LAX–SFO is the busiest pair (23,041 flights) |
| 2 | How does traffic vary by hour, weekday and season? | Peak at 07:00 (1,415 departures/day); Saturday runs 14% below Friday |
| 3 | Which routes have the least predictable flight time? | Newark→San Francisco (62-min P10–P90 spread); taxi-out drives 45% of the variability |
| 4 | Can ML predict flight duration better than the schedule? | Gradient boosting MAE 10.0 min vs 12.0 for the schedule, but only 2% better than a simple padding correction |

The [report](docs/REPORT.md) covers the methodology, KPI definitions, full findings, recommendations and limitations.

## How it works

```mermaid
flowchart LR
    A[BTS monthly files] --> B[Download<br/>retries + SHA-256]
    F[FAA aircraft registry] --> C
    B --> C[Validate<br/>12 rules + quarantine]
    C --> D[(PostgreSQL<br/>month partitions)]
    D --> E[Materialised views<br/>+ analysis SQL]
    E --> G[ML model<br/>flight duration]
    E --> H[Case-study site<br/>+ dashboard]
    G --> H
```

1. **Ingest:** downloads each monthly BTS file with retries and backoff, fingerprints it with SHA-256, and skips
   files that haven't changed. Re-running a month replaces it in a single transaction, so loads are idempotent.
2. **Validate:** checks each row against 12 rules (valid airports and dates, consistent cancellation codes, plausible
   distances, duplicates and more). Failing rows go to a quarantine table instead of being dropped silently.
3. **Store:** loads with `COPY` into a PostgreSQL table range-partitioned by month, with Alembic-managed migrations.
4. **Enrich:** joins the FAA registry on tail number for aircraft model and age (99.4% match). Owner names and
   addresses are never loaded; an allow-list and a test enforce this.
5. **Analyse:** materialised views and window-function queries answer Q1–Q3 (see [`sql/analytics.sql`](sql/analytics.sql)).
6. **Model:** compares baselines, Ridge and gradient boosting on a chronological split (train Oct–Jun, test
   Jul–Sep), with a leakage check on the feature list.
7. **Publish:** pre-aggregates the data into small JSON cubes that drive the static site and its dashboard.

Design decisions are recorded in [docs/architecture.md](docs/architecture.md).

## Data quality

| Check | Result |
|---|---|
| Rows validated | 7,057,696 across 12 monthly files |
| Rows rejected | 0 |
| Rows flagged with warnings | 18,623 (mostly missing tail numbers) |
| Duplicate flights | 0 |
| Load reconciliation | Rows loaded = rows stored for every file |

## Tech stack

| Area | Tools |
|---|---|
| Language | Python 3.11+ |
| Data processing | pandas, NumPy |
| Ingestion | httpx (streaming, retries, exponential backoff), SHA-256 provenance |
| Database | PostgreSQL 16: range partitions, materialised views, window functions, `percentile_cont`, `COPY` |
| Database access | SQLAlchemy 2, psycopg 3, Alembic |
| Config & validation | Pydantic, YAML |
| Machine learning | scikit-learn: HistGradientBoostingRegressor, Ridge, permutation importance |
| Testing | pytest (33 unit and PostgreSQL integration tests), respx |
| Front end | HTML, CSS, vanilla JavaScript, hand-written SVG charts (no chart libraries) |

## Getting started

**Requirements:** Python 3.11+ and PostgreSQL 16+.

```bash
git clone https://github.com/yunieyeonseolee/aeroscope.git
cd aeroscope
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
createdb aeroscope && createdb aeroscope_test
```

**Load the data:**

```bash
python -m aeroscope db-upgrade      # create tables and views
python -m aeroscope ingest          # download, validate and load Oct 2025 – Sep 2026 (~350 MB)
python -m aeroscope status          # check which months are loaded
```

The FAA website blocks automated downloads. Save
[ReleasableAircraft.zip](https://registry.faa.gov/database/ReleasableAircraft.zip) in a browser to `data/raw/faa/`,
then run:

```bash
python -m aeroscope load-faa
```

**Train the model and build the site:**

```bash
python -m aeroscope.ml.train               # writes models/ and reports/ml/duration_metrics.json
python -m aeroscope.site.build --refresh   # builds reports/site/
python -m http.server -d reports/site 8000 # open http://localhost:8000
```

**Run the queries and tests:**

```bash
psql aeroscope -f sql/analytics.sql
pytest -q
```

### CLI commands

| Command | What it does |
|---|---|
| `db-upgrade` | Apply migrations and create reporting views |
| `ingest [--from YYYY-MM --to YYYY-MM] [--refresh] [--force]` | Download, validate and load BTS months |
| `load-faa [--file PATH]` | Load the FAA aircraft registry |
| `status` | Show loaded months and row counts |
| `export` | Export reporting CSVs |

## Project structure

```
aeroscope/
├── config/aeroscope.yaml      # time window, source URLs, validation and reporting settings
├── migrations/                # Alembic schema migrations
├── sql/
│   ├── views.sql              # materialised reporting views
│   ├── analytics.sql          # queries behind each finding
│   └── data_quality.sql       # data-quality checks
├── src/aeroscope/
│   ├── cli.py                 # command-line entry point
│   ├── download.py            # downloads with retries and provenance
│   ├── bts.py, faa.py         # source parsers
│   ├── validate.py            # row validation rules
│   ├── load.py                # partitioned COPY loads
│   ├── ml/                    # features and model training
│   ├── report/                # static research report
│   └── site/                  # case-study site and dashboard
├── tests/                     # unit and PostgreSQL integration tests
└── docs/                      # report, spec, architecture, data dictionary
```

## Documentation

- [Analysis report](docs/REPORT.md): findings, recommendations and limitations
- [Architecture and design decisions](docs/architecture.md)
- [Data dictionary](docs/data_dictionary.md)
- [Project specification](docs/SPEC.md)

## Data sources

- [BTS Airline On-Time Performance](https://www.transtats.bts.gov/), US Department of Transportation
- [FAA Aircraft Registry](https://registry.faa.gov/aircraftinquiry/)

Both are US government public-domain data. Only airlines that report to the US DOT are included; international,
cargo, charter and private flights are out of scope.

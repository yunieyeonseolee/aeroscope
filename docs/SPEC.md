# AeroScope: Aviation Operations & Delay Intelligence

**Project specification · v1.0 · 22 Nov 2026**

## 1. Purpose
Act as a technical analyst at an airline or aviation consultancy: build a reliable, reproducible
pipeline over **official, real, current** flight-operations data, explain where and why
disruptions happen, and (Phase 2) predict late arrivals with an honestly evaluated model.
Portfolio focus: data ingestion at scale, PostgreSQL, validation and reliability, SQL/Excel/Power BI
reporting, ML evaluation.

## 2. Questions to answer
1. Which airports have the most delays and cancellations, normalised by volume?
2. Which months, weekdays and hours of the day are most disrupted?
3. Which airlines have the best on-time performance (OTP), and how does that change over time?
4. Are longer flights more or less likely to arrive late?
5. What causes delay minutes (carrier, weather, NAS / air traffic system, security, late-arriving aircraft), by airport and airline?
6. Do aircraft characteristics (manufacturer, model, age) relate to delays? (FAA registry join)
7. (Phase 2) Can we predict, before departure, whether a flight will arrive 15+ minutes late?
8. (Optional) How do flight volumes compare across European airports and countries? (OPDI)

## 3. Data sources (verified 22 Nov 2026)
| Source | Use | Access | Licence | Verified |
|---|---|---|---|---|
| **US BTS Airline On-Time Performance** (transtats.bts.gov PREZIP monthly files) | Core: every scheduled domestic flight by reporting US carriers, with scheduled and actual times, delays, cancellations, diversions, delay causes | Direct download, no account | US government work, public domain | Sep 2026 file: 570,266 flights, 109 columns, 12 carriers, 353 airports, 0 duplicate keys |
| **FAA Aircraft Registry** (ReleasableAircraft.zip) | Aircraft manufacturer, model, year, seats, by tail (N-number) | Download in a browser (automated requests get 403) | US government, public domain | Pending manual download |
| **OPDI** (EUROCONTROL, opdi.aero) | Optional: European flight counts by airport/country, Jan 2022–Sep 2026, Parquet | Direct download | Licence page not yet read; must be confirmed before use | Download links verified |
| OpenSky Trino | Not used. No schedule or delay data; research-only access by application | — | — | — |

**Window:** Oct 2025 – Sep 2026 (12 months, about 6.8M flights). Extendable by config.

## 4. Scope
**Phase 1, operations analytics (MVP).** Download → validate → load PostgreSQL → SQL analytics →
Excel workbook → Power BI (or a documented Windows blocker).

**Phase 2, delay prediction.** Binary target `ArrDel15` on completed flights. Baseline (majority class
and a route/hour historical rate) vs logistic regression vs random forest / gradient boosting.
Metrics: precision, recall, F1, ROC-AUC, PR-AUC, calibration. **Chronological split** (train on earlier
months, test on the last months). Error analysis by airport, airline and hour.

**Leakage rule.** Features must be known before scheduled departure: carrier, origin, destination, scheduled
departure hour and arrival hour, day of week, month, distance, scheduled elapsed time, aircraft attributes from
the registry, and historical rates computed only from *earlier* data. **Never** use actual times, DepDelay,
TaxiOut, WheelsOff/On, ArrDelay, delay causes, Cancelled or Diverted as inputs.

**Non-goals.** No web frontend, real-time tracking, cloud deployment or scheduled automation.
No delay prediction for passengers. Results describe US domestic operations by reporting carriers only.

## 5. Success criteria
| Area | Criterion |
|---|---|
| Ingestion | Monthly files downloaded with retries; provenance stored (URL, SHA-256, size, Last-Modified, row count) |
| Idempotency | Re-running a month with an unchanged file loads nothing; a revised file replaces that month atomically |
| Validation | Every rule in §7 is applied; failing rows are quarantined with a code and never reach metrics; counts reported per file |
| Database | 12 months loaded into a month-partitioned `flights` table; aggregate (materialised) views refresh after each load |
| Analytics | SQL answers questions 1–6 with sample sizes; definitions in the data dictionary |
| Excel | Summary workbook (Excel cannot hold raw rows) with formulas that reconcile with SQL |
| Power BI | One-page dashboard, or the plan plus the Windows blocker documented honestly |
| Tests | Unit tests for parsing and rules; PostgreSQL integration tests; fresh-checkout run documented |
| Phase 2 | Reproducible model artifact, leakage-safe features, chronological evaluation, honest limitations |

## 6. Architecture
```
BTS PREZIP ──download(retry, checksum)──▶ data/raw/bts/*.zip (git-ignored)
                                          │
                                          ▼
                          parse + validate (vectorised, chunked)
                           │                         │
                     valid rows                quarantined rows
                           ▼                         ▼
        flights (partitioned by month)        quarantine (code, details)
                           │
                           ▼
        materialised views ──▶ CSV exports ──▶ Excel workbook / Power BI
```
Run tracking: `load_runs` (one per command) and `source_files` (one per monthly file). Structured JSON
logs carry run_id and file_id.

## 7. Validation rules (row level)
| Code | Rule | Severity |
|---|---|---|
| BAD_AIRPORT_CODE | Origin/Dest not 3 uppercase letters | error |
| SAME_ORIGIN_DEST | Origin = Dest | error |
| DATE_OUTSIDE_FILE | FlightDate not in the file's month | error |
| BAD_SCHEDULED_TIME | CRSDepTime/CRSArrTime not a valid hhmm (0000–2400) | error |
| BAD_DISTANCE | Distance ≤ 0 or > 6,000 miles | error |
| BAD_CANCEL_CODE | Cancelled = 1 without CancellationCode in A–D, or a code on a non-cancelled flight | error |
| MISSING_ARRIVAL | Completed (not cancelled, not diverted) flight without ArrDelay | error |
| INCONSISTENT_DEL15 | ArrDel15 disagrees with ArrDelay ≥ 15 | error |
| CAUSE_SUM_MISMATCH | Delay causes present but do not sum to ArrDelay (± 1 min) | warning |
| DUPLICATE_KEY | Repeated (date, carrier, flight number, origin, dest, scheduled departure) | error |
| MISSING_TAIL | Tail number missing | warning (kept; excluded from aircraft joins) |

Checked against the real Sep 2026 file (570,266 rows): every error rule finds 0 violations, so they only fire
on genuine corruption. CAUSE_SUM_MISMATCH flags 12 of 128,833 delayed flights. 7,031 tail numbers are stored without
the `N` prefix (e.g. `327NV`); they are normalised (`N327NV`) for the FAA join, not rejected.

## 8. Metric definitions
- **OTP (on-time performance)** = completed flights arriving < 15 min late ÷ completed flights (cancelled and diverted excluded), as in the DOT definition.
- **Cancellation rate** = cancelled ÷ scheduled flights.
- **Average arrival delay** = mean ArrDelay of completed flights (early arrivals count as negative); median also reported.
- **Delay minutes by cause** = sum of the five cause columns, for flights with ArrDel15 = 1.
- Every rate is shown with its denominator. Airports and routes under a minimum volume (default 500 flights in the window) are excluded from rankings.

## 9. Deliverables
README · this spec · data dictionary · architecture and ERD · incident report · reconciliation report ·
`sql/{views,analytics,data_quality}.sql` · `reports/excel/` workbook · `reports/powerbi/` (.pbix or plan) ·
tests · Phase 2 model card and evaluation report.

## 10. Risks
| Risk | Mitigation |
|---|---|
| Volume (about 6.8M rows, about 3 GB raw CSV/year) | Chunked parsing, COPY loads, monthly partitions, materialised aggregates |
| BTS revises past months | SHA-256 per file; a changed file replaces its month atomically |
| Delay causes only for delayed flights | Documented; cause analysis restricted to ArrDel15 = 1 |
| Regional carriers (MQ, OH, OO, YX) fly for mainline brands | Report by *operating* reporting carrier; note marketing relationships |
| Sites blocking automated download (FAA) | Manual browser download with checksum recorded |
| Model leakage | Explicit allow-list of features plus a test that fails if a forbidden column is used |

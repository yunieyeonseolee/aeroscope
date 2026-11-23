# AeroScope: Aviation Operations & Delay Intelligence

A reproducible data pipeline and analysis of **every scheduled US domestic flight by reporting
carriers, Oct 2025 – Sep 2026 (7,057,696 flights)**, using official US DOT data. It answers where,
when and why flights are late or cancelled, and (Phase 2) whether late arrivals can be predicted before departure.

All data is real and official: **BTS Airline On-Time Performance** and the **FAA Aircraft Registry**
(both US government, public domain). Spec: [docs/SPEC.md](docs/SPEC.md).

## Interactive case-study site
`python -m aeroscope.site.build --refresh` builds a static site in `reports/site/` (deploy the folder as-is):
- **Overview:** the four questions and answers, and how the project pivoted from fare data (FareScope) to flight operations.
- **Dashboard:** month / airline / airport filters over pre-aggregated cubes of all 7M flights (exact for any combination), plus a route explorer with duration distribution, variance by phase and the jet-stream comparison.
- **How it's built:** a clickable pipeline with measured numbers, the 12 validation rules with real counts, SHA-256 provenance per file, partition sizes, tests, the SQL behind the findings, bugs caught, and design decisions.
- **Model:** chronological split, allowed vs forbidden features, baselines, and a "predict a flight" widget (the trained model's predictions, precomputed for the 150 busiest routes).
- **For roles:** a "View as" lens that highlights what matters for systems, business, operations, consulting and data/AI roles.

Preview locally: `python -m http.server -d reports/site 8000`.

## Research report
**Focus: Air Traffic & Operational Efficiency.** A standalone web report (`reports/web/index.html`, no external
dependencies, light and dark mode, a table view for every chart) answers:
1. **Which airports and routes carry the most traffic?** ORD, DEN, ATL and DFW each handled 600k+ movements; the top 20 of 361 airports handle 52% of departures and the top 100 handle 91%. Busiest city pair: LAX–SFO (23,041 flights).
2. **How does traffic vary across hours, weekdays and seasons?** Peak at 07:00 (1,415 departures/day), Saturday 14% below Friday, June 2026 19,919 flights/day vs January 2026 16,722 (incl. the 24–26 Jan storm). Portland ME is 2.3× busier in summer; West Palm Beach is 2.2× busier in winter.
3. **Which routes have the most variable flight duration?** Long westbound flights from New York (EWR→SFO: 62 min between P10 and P90). Within routes, taxi-out drives 45% of duration variance, airborne time 34%, taxi-in 20%. The jet stream adds about 33 min to JFK→LAX in January vs July.
4. **Can ML predict flight duration?** Only marginally. Gradient boosting (chronological test, Jul–Sep 2026) has an MAE of 9.96 min vs 12.02 for the published schedule, but only 2% better than the schedule corrected for average padding (10.20), and slightly worse in RMSE. Route median and scheduled time carry almost all the signal; aircraft age adds nothing.

```bash
python -m aeroscope.ml.train                  # duration models -> reports/ml/duration_metrics.json, models/
python -m aeroscope.report.build --refresh    # recompute figures (about 1 min) -> reports/web/index.html
```
Leakage guard: features are an allow-list checked against measured-in-flight columns (`tests/unit/test_ml_features.py`).

## Delay findings (Oct 2025 – Sep 2026)
OTP = completed flights arriving < 15 min late ÷ completed flights (DOT definition).

- **Overall:** 76.8% on time; Feb 2026 best (80.2%), Jul 2026 worst (71.7%); Jan 2026 had the most cancellations (4.7%).
- **Time of day is the strongest pattern:** 91.5% on time for 05:00 departures, falling steadily to 66.5% by 20:00.
  Delays propagate through the day. **Late-arriving aircraft cause 40% of all delay minutes**, more than carrier
  issues (33%), the air traffic system (21%) or weather (6%).
- **Airlines:** Envoy (80.7%) and Delta (80.7%) lead. Spirit (69.7%), JetBlue (70.9%) and Frontier (72.5%) trail.
  Spirit and PSA cancel the most (5.2%, 4.9%).
- **Airports (≥5,000 flights):** Dallas Love (33.5% of departures delayed 15+ min), Fort Lauderdale, Chicago Midway and
  Nashville have the highest departure-delay rates. Chicago O'Hare, the busiest, has 69.9% OTP.
- **Distance:** longer flights are *not* later. 2,000+ mile flights arrive 5.4 min late on average vs 9.1 min for
  short hops, and recover 8.2 min in the air vs 4.8 (schedule padding).
- **Weather cancels, delays don't:** weather is 6% of delay minutes but 60% of cancellations (81,628 of 135,189).
- **Aircraft age:** cancellations rise with age (1.1% at 0–4 years → 2.1% at 15–19) and so do carrier-caused delay
  minutes per flight (4.35 → 6.50 at 20+). OTP shows no clear trend. Fleet age is confounded with airline; see
  `v_aircraft_age` by carrier.

## Pipeline
```
BTS monthly zips ─▶ download (retry, SHA-256, provenance) ─▶ parse (40 of 109 cols, ~3 s/month)
  ─▶ validate (11 rules) ─▶ COPY into month partition (one transaction per file)
  ─▶ materialised views ─▶ SQL / CSV / Excel  (FAA registry joined on tail number)
```
- **Idempotent:** an unchanged file is skipped; a revised BTS file replaces its month atomically; a corrupt download never touches loaded data.
- **Measured:** 12 files, 7,057,696 rows, **0 rejected**, 158 delay-cause warnings, 18,465 flights without a tail number.
  About 7 s to load a month (parse 3.5 s, COPY 2.6 s); the full year took 18 min, mostly download time. Database 1.4 GB.
- **Registry join:** 99.38% of flights matched an FAA-registered aircraft. 0.36% are not in the current registry (likely sold or re-registered since); 0.26% have no tail number.
- **Reconciliation:** Excel formulas recompute OTP from counts and match SQL for 12/12 months and 14/14 carriers (evaluated with the `formulas` engine).

## Quick start
```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"
cp .env.example .env && createdb aeroscope && createdb aeroscope_test
python -m aeroscope db-upgrade
python -m aeroscope ingest                 # Oct 2025 – Sep 2026 (config/aeroscope.yaml); ~350 MB download
# FAA registry: the site refuses automated downloads. Save
# https://registry.faa.gov/database/ReleasableAircraft.zip to data/raw/faa/ in a browser, then:
python -m aeroscope load-faa
python -m aeroscope export                 # reports/exports/*.csv + reports/excel/AeroScope_Operations.xlsx
psql aeroscope -f sql/analytics.sql        # every spec question
psql aeroscope -f sql/data_quality.sql     # provenance, quarantine, gaps, reconciliation
pytest -q                                  # 33 tests (PostgreSQL ones use aeroscope_test)
```

## Limitations
- US domestic flights by carriers that report to DOT only. Regional carriers (Envoy, SkyWest, PSA, Republic) fly for mainline brands and are reported separately.
- Delay causes exist only for flights 15+ min late, as reported by airlines.
- The FAA registry is a current snapshot (20 Nov 2026), not history. A reused N-number joins to today's aircraft: implausible build years are labelled `suspect` and excluded from age analysis.
- FAA reference data is uneven: manufacturer names vary ("EMBRAER", "EMBRAER S A", "YABORA…") and seat counts are certification values, not cabin layouts. Model comparisons are also confounded by airline.
- **Privacy:** the registry contains owners' names and addresses. AeroScope reads only aircraft columns (allow-list, enforced by a test).
- Power BI dashboard: not built yet (needs Windows).

## Status
| Phase | State |
|---|---|
| Phase 1: ingest, validation, PostgreSQL, SQL, Excel | done |
| Power BI | pending (Windows) |
| Phase 2: flight-duration prediction (Q4) | done (honest negative result) |
| Research report (web) | done |
| OPDI (European volumes) | optional |

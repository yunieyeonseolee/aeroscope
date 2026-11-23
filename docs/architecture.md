# Architecture

## Data flow
```mermaid
flowchart LR
    bts[(BTS PREZIP<br/>monthly zips)] -->|download: retry, checksum,<br/>atomic rename| raw[data/raw/bts<br/>+ .json provenance]
    faa[(FAA registry<br/>manual browser download)] -.-> raw
    raw --> parse[parse<br/>typed, ~40 of 109 columns]
    parse --> val{validate<br/>11 rules}
    val -->|valid| copy[COPY into month partition<br/>one transaction per file]
    val -->|errors / warnings| q[(quarantine)]
    copy --> flights[(flights<br/>partitioned by month)]
    flights --> mv[materialised views<br/>refresh after ingest]
    mv --> views[reporting views]
    views --> csv[reports/exports/*.csv] --> xlsx[Excel workbook]
    csv -.-> pbi[Power BI<br/>needs Windows]
    runs[(load_runs / source_files)] --- copy
```

## ERD
```mermaid
erDiagram
    load_runs ||--o{ source_files : "records"
    source_files ||--o{ flights : "provides rows"
    source_files ||--o{ quarantine : "rejects / flags"
    carriers ||--o{ flights : "operates"
    airports ||--o{ flights : "origin / dest"
    flights { date flight_date PK  varchar carrier PK  int flight_number PK  char origin PK  char dest PK  smallint crs_dep_time PK  smallint arr_delay  boolean arr_del15  boolean cancelled  int file_id FK }
    source_files { serial file_id PK  date period  char sha256  text status  int rows_loaded  jsonb error_counts }
    quarantine { bigserial quarantine_id PK  int file_id FK  int row_number  text error_code  text severity  jsonb details }
    load_runs { uuid run_id PK  text status  int files_loaded  bigint rows_loaded }
```

## Design decisions
**ADR-1: replace a month, don't upsert rows.** BTS republishes whole monthly files. Each file version is
identified by SHA-256. An unchanged file is skipped. A changed file replaces its month inside one transaction:
supersede the old `source_files` row, `TRUNCATE` the partition, `COPY` the new rows. Readers never see a half-loaded
month, and a corrupt download is rejected before anything is touched.

**ADR-2: monthly range partitions.** About 570k rows a month. Partitions make month replacement a cheap `TRUNCATE`,
let PostgreSQL prune by date, and keep indexes small.

**ADR-3: materialised aggregates, then thin views.** Five aggregates are computed in one pass each over about 7M
rows after every ingest. Reporting views and Excel read only these, so dashboards stay fast and every rate keeps its
numerator and denominator for reconciliation.

**ADR-4: quarantine, don't drop.** Every rejected source row is stored with its line number, rule code and identifying
fields, so data-quality numbers are auditable and reproducible.

**ADR-5: provenance on disk and in the database.** Each download writes `<file>.json` (URL, SHA-256, size,
Last-Modified, download time). The same facts are stored in `source_files`.

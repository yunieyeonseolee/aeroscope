-- AeroScope pipeline health and data quality.
--   psql aeroscope -f sql/data_quality.sql

-- DQ1. Every monthly file: provenance, rows read/loaded/rejected.
SELECT to_char(period, 'YYYY-MM') AS month, file_id, status, rows_read, rows_loaded, rows_rejected, reject_rate,
       error_counts, warning_counts, round(bytes / 1e6, 1) AS mb, left(sha256, 12) AS sha256_prefix, last_modified
FROM v_file_health;

-- DQ2. Quarantine by rule (current files only).
SELECT error_code, severity, sum(rows_n) AS rows_n FROM v_quarantine_summary
GROUP BY error_code, severity ORDER BY severity, rows_n DESC;

-- DQ3. Months missing from the configured window (gaps).
SELECT to_char(m, 'YYYY-MM') AS missing_month
FROM generate_series((SELECT min(period) FROM source_files), (SELECT max(period) FROM source_files), interval '1 month') m
WHERE NOT EXISTS (SELECT 1 FROM source_files f WHERE f.period = m::date AND f.status = 'loaded');

-- DQ4. Reconciliation: loaded rows per file = rows in the month partition.
SELECT to_char(f.period, 'YYYY-MM') AS month, f.rows_loaded,
       (SELECT count(*) FROM flights x WHERE x.file_id = f.file_id) AS rows_in_flights,
       f.rows_loaded = (SELECT count(*) FROM flights x WHERE x.file_id = f.file_id) AS reconciled
FROM source_files f WHERE f.status = 'loaded' ORDER BY f.period;

-- DQ5. Run history.
SELECT run_id, command, status, started_at, round(extract(epoch FROM finished_at - started_at)) AS seconds,
       files_loaded, files_skipped, files_failed, rows_loaded, notes
FROM load_runs ORDER BY started_at DESC LIMIT 20;

-- DQ6. Runs stuck in 'running' (crashed): investigate; never count as success.
SELECT run_id, command, started_at FROM load_runs WHERE status = 'running';

-- DQ7. Partition sizes.
SELECT c.relname AS partition, pg_size_pretty(pg_total_relation_size(c.oid)) AS size
FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid JOIN pg_class p ON p.oid = i.inhparent
WHERE p.relname = 'flights' ORDER BY c.relname;

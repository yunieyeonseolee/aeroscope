"""AeroScope command-line interface.

  python -m aeroscope db-upgrade                     # migrations + reporting views
  python -m aeroscope ingest [--from 2025-10 --to 2026-09] [--refresh] [--force]
  python -m aeroscope status                         # what is loaded
  python -m aeroscope export                         # CSVs + Excel workbook
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from dotenv import load_dotenv

from aeroscope.config import ConfigError, load_config
from aeroscope.logs import event, setup_logging

EXIT_SUCCESS, EXIT_FAILED, EXIT_USAGE, EXIT_PARTIAL = 0, 1, 2, 3


def cmd_db_upgrade(args) -> int:
    from aeroscope import db

    db.upgrade()
    eng = db.engine()
    db.apply_views(eng)
    print("schema at head; reporting views applied")
    return EXIT_SUCCESS


def cmd_ingest(args) -> int:
    from aeroscope import db
    from aeroscope.download import download
    from aeroscope.errors import ProviderError
    from aeroscope.load import FileOutcome, Loader

    log = setup_logging(args.log_file)
    try:
        cfg = load_config(args.config)
        if args.first:
            cfg.window.first_month = args.first
        if args.last:
            cfg.window.last_month = args.last
        months = cfg.months()
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    eng = db.engine()
    loader = Loader(eng, cfg, log)
    run_id = loader.start_run(" ".join(sys.argv[1:]) or "ingest")
    event(log, "run.started", run_id=str(run_id), months=[m.isoformat() for m in months])
    outcomes: list[FileOutcome] = []
    consecutive_download_failures = 0
    t0 = time.monotonic()
    for month in months:
        url = cfg.bts_url(month)
        try:
            info = download(url, cfg.bts_path(month), refresh=args.refresh,
                            on_retry=lambda a, e, d: event(log, "download.retry", logging.WARNING, run_id=str(run_id),
                                                           url=url, attempt=a, error_code=e.code, delay_s=round(d, 2)))
            consecutive_download_failures = 0
        except ProviderError as exc:
            consecutive_download_failures += 1
            outcomes.append(FileOutcome(month, "failed", message=f"{exc.code}: {exc}"))
            event(log, "download.failed", logging.ERROR, run_id=str(run_id), url=url, error_code=exc.code, error=str(exc))
            if consecutive_download_failures >= 3:  # circuit breaker: the source is down; stop hammering it
                event(log, "run.circuit_open", logging.ERROR, run_id=str(run_id))
                break
            continue
        outcome = loader.load_month(run_id, month, info, force=args.force)
        outcomes.append(outcome)
        print(f"  {month:%Y-%m}  {outcome.status:8s} read {outcome.rows_read:>9,}  loaded {outcome.rows_loaded:>9,}  "
              f"rejected {outcome.rows_rejected:>5,}  {outcome.message or ''}")

    notes = None
    if len(outcomes) < len(months):
        notes = f"stopped after {len(outcomes)} of {len(months)} months (circuit breaker)"
        outcomes += [FileOutcome(m, "failed", message="not attempted") for m in months[len(outcomes):]]
    if any(o.status == "loaded" for o in outcomes):
        t1 = time.monotonic()
        db.refresh_views(eng)
        event(log, "views.refreshed", run_id=str(run_id), seconds=round(time.monotonic() - t1, 1))
    status = loader.finish_run(run_id, outcomes, notes)
    elapsed = time.monotonic() - t0
    print(f"run {run_id} {status.upper()}: {sum(o.status == 'loaded' for o in outcomes)} loaded, "
          f"{sum(o.status == 'skipped' for o in outcomes)} unchanged, {sum(o.status == 'failed' for o in outcomes)} failed; "
          f"{sum(o.rows_loaded for o in outcomes):,} rows in {elapsed:.0f}s" + (f"\n  note: {notes}" if notes else ""))
    return {"success": EXIT_SUCCESS, "partial": EXIT_PARTIAL, "failed": EXIT_FAILED}[status]


def cmd_load_faa(args) -> int:
    from aeroscope import db
    from aeroscope.download import register_local
    from aeroscope.errors import ProviderError
    from aeroscope.faa import load_registry
    from aeroscope.load import Loader

    cfg = load_config(args.config)
    path = args.file or str(cfg.faa.raw_dir + "/ReleasableAircraft.zip")
    eng = db.engine()
    loader = Loader(eng, cfg)
    run_id = loader.start_run("load-faa")
    try:
        info = register_local(path, cfg.faa.url)
        file_id, rows = load_registry(eng, run_id, info)
    except ProviderError as exc:
        print(f"error: {exc}", file=sys.stderr)
        loader.finish_run(run_id, [], notes=str(exc))
        return EXIT_FAILED
    from aeroscope.load import FileOutcome

    loader.finish_run(run_id, [FileOutcome(None, "loaded" if rows else "skipped", file_id, rows, rows)],
                      notes="faa registry" + ("" if rows else " unchanged"))
    db.refresh_views(eng)
    print(f"FAA registry file {file_id}: {rows:,} aircraft loaded" if rows else f"FAA registry unchanged (file {file_id})")
    return EXIT_SUCCESS


def cmd_status(args) -> int:
    from sqlalchemy import text

    from aeroscope import db

    with db.engine().connect() as cx:
        rows = cx.execute(text(
            "SELECT period, status, rows_read, rows_loaded, rows_rejected, error_counts, warning_counts, loaded_at "
            "FROM source_files WHERE status IN ('loaded', 'failed') ORDER BY period")).all()
        total = cx.execute(text("SELECT count(*) FROM flights")).scalar_one()
    for r in rows:
        print(f"{r.period:%Y-%m}  {r.status:7s}  read {r.rows_read or 0:>9,}  loaded {r.rows_loaded or 0:>9,}  "
              f"rejected {r.rows_rejected or 0:>5,}  warnings {dict(r.warning_counts)}")
    print(f"flights in database: {total:,}")
    return EXIT_SUCCESS


def cmd_export(args) -> int:
    from aeroscope import db
    from aeroscope.export import build_workbook, export_csvs

    cfg = load_config(args.config)
    eng = db.engine()
    frames = export_csvs(eng, args.out, cfg)
    path = build_workbook(frames, args.workbook, cfg)
    print(f"exported {len(frames)} CSVs to {args.out}/ and workbook {path}")
    return EXIT_SUCCESS


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aeroscope", description="AeroScope aviation operations pipeline")
    p.add_argument("--config", default=None)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("db-upgrade", help="apply migrations and reporting views").set_defaults(func=cmd_db_upgrade)

    i = sub.add_parser("ingest", help="download, validate and load BTS monthly files")
    i.add_argument("--from", dest="first", default=None, help="first month YYYY-MM (default: config window)")
    i.add_argument("--to", dest="last", default=None, help="last month YYYY-MM")
    i.add_argument("--refresh", action="store_true", help="re-download even if a cached file exists")
    i.add_argument("--force", action="store_true", help="reload even if the file is unchanged")
    i.add_argument("--log-file", default="logs/aeroscope.jsonl")
    i.set_defaults(func=cmd_ingest)

    f = sub.add_parser("load-faa", help="load the FAA aircraft registry zip (downloaded in a browser)")
    f.add_argument("--file", default=None, help="path to ReleasableAircraft.zip (default: data/raw/faa/)")
    f.set_defaults(func=cmd_load_faa)

    sub.add_parser("status", help="show loaded months").set_defaults(func=cmd_status)

    e = sub.add_parser("export", help="export reporting CSVs and the Excel workbook")
    e.add_argument("--out", default="reports/exports")
    e.add_argument("--workbook", default="reports/excel/AeroScope_Operations.xlsx")
    e.set_defaults(func=cmd_export)
    return p


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)
    if args.config is None:
        from aeroscope.config import DEFAULT_CONFIG

        args.config = DEFAULT_CONFIG
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

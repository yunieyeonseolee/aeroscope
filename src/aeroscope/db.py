from __future__ import annotations

import os

from sqlalchemy import Engine, create_engine

from aeroscope.config import ROOT

DEFAULT_DATABASE_URL = "postgresql+psycopg://localhost:5432/aeroscope"


def database_url() -> str:
    return os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)


def engine(url: str | None = None) -> Engine:
    return create_engine(url or database_url(), future=True, pool_pre_ping=True)


def upgrade(url: str | None = None) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["database_url"] = url or database_url()
    command.upgrade(cfg, "head")


def apply_views(eng: Engine) -> None:
    sql = (ROOT / "sql" / "views.sql").read_text()
    with eng.begin() as cx:
        cx.exec_driver_sql(sql)  # views.sql avoids percent-sign literals


def refresh_views(eng: Engine) -> None:
    with eng.begin() as cx:
        for (name,) in cx.exec_driver_sql(
            "SELECT matviewname FROM pg_matviews WHERE schemaname = 'public' ORDER BY matviewname"
        ).all():
            cx.exec_driver_sql(f"REFRESH MATERIALIZED VIEW {name}")

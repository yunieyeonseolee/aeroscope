"""AeroScope initial schema.

Revision ID: 0001
Revises:
Create Date: 2026-11-22
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE load_runs (
    run_id        uuid PRIMARY KEY,
    command       text        NOT NULL,
    started_at    timestamptz NOT NULL,
    finished_at   timestamptz,
    status        text        NOT NULL CHECK (status IN ('running', 'success', 'partial', 'failed')),
    files_total   integer     NOT NULL DEFAULT 0,
    files_loaded  integer     NOT NULL DEFAULT 0,
    files_skipped integer     NOT NULL DEFAULT 0,
    files_failed  integer     NOT NULL DEFAULT 0,
    rows_loaded   bigint      NOT NULL DEFAULT 0,
    notes         text
);

-- One row per source file version. A month is "current" in exactly one row.
CREATE TABLE source_files (
    file_id        serial PRIMARY KEY,
    source         text        NOT NULL,          -- 'bts_ontime'
    period         date        NOT NULL,          -- first day of the month covered
    url            text        NOT NULL,
    sha256         char(64)    NOT NULL,
    bytes          bigint      NOT NULL,
    last_modified  timestamptz,
    downloaded_at  timestamptz NOT NULL,
    run_id         uuid        NOT NULL REFERENCES load_runs (run_id),
    status         text        NOT NULL CHECK (status IN ('loaded', 'failed', 'superseded')),
    rows_read      integer,
    rows_loaded    integer,
    rows_rejected  integer,
    error_counts   jsonb       NOT NULL DEFAULT '{}'::jsonb,
    warning_counts jsonb       NOT NULL DEFAULT '{}'::jsonb,
    loaded_at      timestamptz,
    message        text,
    UNIQUE (source, period, sha256)
);
CREATE UNIQUE INDEX ux_source_files_current ON source_files (source, period) WHERE status = 'loaded';

CREATE TABLE carriers (
    carrier      varchar(3) PRIMARY KEY,
    name         text NOT NULL,
    carrier_type text NOT NULL
);

CREATE TABLE airports (
    airport          char(3) PRIMARY KEY,
    bts_airport_id   integer,
    city             text,
    state            text,
    state_name       text,
    last_seen_period date
);

-- Month-partitioned fact table. Partitions are created on demand by the loader.
CREATE TABLE flights (
    flight_date         date        NOT NULL,
    carrier             varchar(3)  NOT NULL,
    flight_number       integer     NOT NULL,
    tail_number         varchar(10),
    origin              char(3)     NOT NULL,
    dest                char(3)     NOT NULL,
    day_of_week         smallint    NOT NULL CHECK (day_of_week BETWEEN 1 AND 7),
    crs_dep_time        smallint    NOT NULL,
    dep_hour            smallint    NOT NULL CHECK (dep_hour BETWEEN 0 AND 23),
    dep_time            smallint,
    dep_delay           smallint,
    dep_del15           boolean,
    taxi_out            smallint,
    taxi_in             smallint,
    crs_arr_time        smallint    NOT NULL,
    arr_time            smallint,
    arr_delay           smallint,
    arr_del15           boolean,
    cancelled           boolean     NOT NULL,
    cancellation_code   char(1)     CHECK (cancellation_code IN ('A', 'B', 'C', 'D')),
    diverted            boolean     NOT NULL,
    crs_elapsed_min     smallint,
    actual_elapsed_min  smallint,
    air_time_min        smallint,
    distance_mi         smallint    NOT NULL CHECK (distance_mi > 0),
    carrier_delay       smallint,
    weather_delay       smallint,
    nas_delay           smallint,
    security_delay      smallint,
    late_aircraft_delay smallint,
    file_id             integer     NOT NULL,
    PRIMARY KEY (flight_date, carrier, flight_number, origin, dest, crs_dep_time),
    CHECK (origin <> dest),
    CHECK (cancelled OR cancellation_code IS NULL)
) PARTITION BY RANGE (flight_date);

-- Rejected rows (errors) and flagged rows (warnings), per source file.
CREATE TABLE quarantine (
    quarantine_id bigserial PRIMARY KEY,
    file_id       integer NOT NULL REFERENCES source_files (file_id),
    row_number    integer NOT NULL,
    error_code    text    NOT NULL,
    severity      text    NOT NULL CHECK (severity IN ('error', 'warning')),
    details       jsonb   NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX ix_quarantine_file ON quarantine (file_id, error_code);
"""

DOWNGRADE = """
DROP TABLE IF EXISTS quarantine, flights, airports, carriers, source_files, load_runs CASCADE;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)

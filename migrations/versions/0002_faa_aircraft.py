"""FAA aircraft registry (aircraft attributes only; owner names and addresses are NOT stored).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-22
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE aircraft (
    tail_number       varchar(10) PRIMARY KEY,   -- 'N' + FAA N-NUMBER
    serial_number     text,
    mfr_mdl_code      varchar(7),
    manufacturer      text,
    model             text,
    year_mfr          smallint,
    aircraft_type     text,                      -- decoded TYPE AIRCRAFT
    engine_type       text,                      -- decoded TYPE ENGINE
    num_engines       smallint,
    num_seats         smallint,
    weight_class      text,                      -- ACFTREF AC-WEIGHT (CLASS 1..4)
    mode_s_hex        varchar(10),
    airworthiness_date date,
    status_code       varchar(2),
    file_id           integer NOT NULL REFERENCES source_files (file_id)
);
CREATE INDEX ix_aircraft_model ON aircraft (manufacturer, model);
""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS aircraft;")

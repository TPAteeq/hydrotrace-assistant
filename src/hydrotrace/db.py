from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS seed_lots (
    lot_code     TEXT PRIMARY KEY,
    crop         TEXT NOT NULL,
    variety      TEXT,
    supplier     TEXT,
    received_on  TEXT,
    status       TEXT NOT NULL DEFAULT 'OK' CHECK (status IN ('OK', 'RECALLED'))
);

CREATE TABLE IF NOT EXISTS batches (
    batch_id         TEXT PRIMARY KEY,
    crop             TEXT NOT NULL,
    variety          TEXT,
    seed_lot         TEXT NOT NULL REFERENCES seed_lots(lot_code),
    system           TEXT,
    location         TEXT NOT NULL,
    sown_on          TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'ACTIVE'
                     CHECK (status IN ('ACTIVE', 'ON_HOLD', 'SPLIT', 'CLOSED', 'DISCARDED')),
    parent_batch_id  TEXT REFERENCES batches(batch_id),
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS observations (
    obs_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id     TEXT NOT NULL REFERENCES batches(batch_id),
    observed_on  TEXT NOT NULL,
    kind         TEXT NOT NULL,
    value        REAL,
    unit         TEXT,
    note         TEXT,
    severity     TEXT NOT NULL CHECK (severity IN ('INFO', 'OK', 'WARN', 'CRITICAL')),
    resolved_on  TEXT,
    resolution   TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS harvests (
    harvest_id    TEXT PRIMARY KEY,
    batch_id      TEXT NOT NULL REFERENCES batches(batch_id),
    harvested_on  TEXT NOT NULL,
    weight_kg     REAL NOT NULL CHECK (weight_kg > 0),
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS treatments (
    treatment_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id         TEXT NOT NULL REFERENCES batches(batch_id),
    applied_on       TEXT NOT NULL,
    product          TEXT NOT NULL,
    withholding_days INTEGER NOT NULL DEFAULT 0 CHECK (withholding_days >= 0),
    note             TEXT,
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    session_id  TEXT,
    action      TEXT NOT NULL,
    target      TEXT,
    status      TEXT NOT NULL,
    detail      TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id  TEXT PRIMARY KEY,
    state_json  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_obs_batch ON observations(batch_id);
CREATE INDEX IF NOT EXISTS idx_harvest_batch ON harvests(batch_id);
CREATE INDEX IF NOT EXISTS idx_batch_parent ON batches(parent_batch_id);
CREATE INDEX IF NOT EXISTS idx_treat_batch ON treatments(batch_id);
CREATE INDEX IF NOT EXISTS idx_obs_severity ON observations(severity, observed_on);
"""


def connect(db_path: str) -> sqlite3.Connection:
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    # Autocommit mode: Repository.transaction() issues BEGIN/SAVEPOINT itself so that
    # nested operations roll back cleanly.
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)

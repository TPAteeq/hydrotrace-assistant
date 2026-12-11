"""Synthetic demo farm. No real supplier, grower or customer data is used anywhere."""
from __future__ import annotations

import argparse
from datetime import date, timedelta

from . import rules
from .config import get_settings, today as default_today
from .db import connect
from .repository import Repository

SEED_LOTS = [
    # lot, crop, variety, supplier, received (days ago), status
    ("SL-1001", "lettuce", "Butterhead", "GreenStart Seeds (synthetic)", 60, "OK"),
    ("SL-1002", "basil", "Genovese", "Leafline Supply (synthetic)", 50, "OK"),
    ("SL-1003", "lettuce", "Lollo Rosso", "GreenStart Seeds (synthetic)", 30, "OK"),
    ("SL-1004", "spinach", "Bloomsdale", "Leafline Supply (synthetic)", 80, "OK"),
    ("SL-1005", "basil", "Thai", "Northbank Seed Co (synthetic)", 45, "RECALLED"),
    ("SL-1006", "kale", "Lacinato", "Northbank Seed Co (synthetic)", 20, "OK"),
]

BATCHES = [
    # id, crop, seed lot, system, location, sown (days ago), parent
    ("LET-0001", "lettuce", "SL-1001", "NFT", "Rack A1", 40, None),
    ("LET-0002", "lettuce", "SL-1003", "NFT", "Rack A2", 18, None),
    ("LET-0003", "lettuce", "SL-1001", "NFT", "Zone P1", 45, None),
    ("LET-0004", "lettuce", "SL-1001", "NFT", "Rack A3", 45, "LET-0003"),
    ("LET-0005", "lettuce", "SL-1001", "NFT", "Rack A5", 45, "LET-0003"),
    ("BAS-0001", "basil", "SL-1002", "DWC", "Rack B1", 32, None),
    ("BAS-0002", "basil", "SL-1005", "DWC", "Rack B4", 30, None),
    ("SPI-0001", "spinach", "SL-1004", "ebb and flow", "Rack C1", 60, None),
]

READINGS = [
    # batch, days ago, kind, value
    ("LET-0001", 7, "ph", 6.0), ("LET-0001", 7, "ec", 1.0), ("LET-0001", 2, "ph", 6.3),
    ("LET-0001", 2, "temp", 21.0), ("LET-0003", 30, "ph", 6.8), ("LET-0004", 10, "ec", 1.5),
    ("LET-0004", 4, "ph", 6.1), ("LET-0002", 3, "ph", 5.9), ("BAS-0001", 5, "ph", 6.1),
    ("BAS-0002", 3, "ec", 1.3), ("SPI-0001", 20, "ph", 6.5), ("SPI-0001", 20, "ec", 2.0),
]

ISSUES = [("BAS-0001", 2, "root rot")]

HARVESTS = [("LET-0004", 3, 3.1), ("SPI-0001", 10, 5.6)]

# batch, days ago, product, withholding days. LET-0005 is mature but inside its interval.
TREATMENTS = [("LET-0005", 3, "neem oil", 7)]

STATUS_OVERRIDES = {"LET-0003": "SPLIT", "BAS-0001": "ON_HOLD", "SPI-0001": "CLOSED"}


def seed_demo(repo: Repository, today: date) -> None:
    ago = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
    for lot, crop, variety, supplier, received, status in SEED_LOTS:
        repo.add_seed_lot(lot, crop, variety, supplier, ago(received), status)
    varieties = {lot[0]: lot[2] for lot in SEED_LOTS}
    for batch_id, crop, lot, system, location, sown, parent in BATCHES:
        repo.create_batch(crop=crop, seed_lot=lot, location=location, sown_on=ago(sown),
                          variety=varieties[lot], system=system, parent_batch_id=parent,
                          batch_id=batch_id, status=STATUS_OVERRIDES.get(batch_id, "ACTIVE"))
    crops = {b[0]: b[1] for b in BATCHES}
    for batch_id, days, kind, value in READINGS:
        severity, _ = rules.classify_reading(crops[batch_id], kind, value)
        repo.add_observation(batch_id, ago(days), kind, severity, value=value, unit=rules.UNITS[kind])
    for batch_id, days, note in ISSUES:
        repo.add_observation(batch_id, ago(days), "issue", rules.classify_issue(note), note=note)
    for batch_id, days, weight in HARVESTS:
        repo.add_harvest(batch_id, ago(days), weight)
    for batch_id, days, product, hold in TREATMENTS:
        repo.add_treatment(batch_id, ago(days), product, hold)


def reset_demo(repo: Repository, today: date) -> None:
    """Wipe every table and load the demo farm on an open connection (works for :memory: too)."""
    with repo.transaction():
        repo.clear_all()
        seed_demo(repo, today)


def reset_and_seed(db_path: str, today: date) -> None:
    conn = connect(db_path)
    reset_demo(Repository(conn), today)
    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset the database and load the synthetic demo farm.")
    parser.add_argument("--db", default=get_settings().db_path)
    args = parser.parse_args()
    reset_and_seed(args.db, default_today())
    print("Seeded synthetic demo data into %s (today = %s)" % (args.db, default_today().isoformat()))


if __name__ == "__main__":
    main()

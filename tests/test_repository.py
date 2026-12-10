"""Persistence and lineage (owner: Kanakala Vighnesh)."""
import sqlite3

import pytest


def test_batch_ids_follow_crop_prefix(app):
    assert app.repo.next_batch_id("lettuce") == "LET-0006"
    assert app.repo.next_batch_id("kale") == "KAL-0001"


def test_harvest_ids_are_sequential_per_batch(app):
    assert app.repo.add_harvest("LET-0004", "2026-12-09", 1.0) == "H-LET-0004-02"
    assert app.repo.add_harvest("LET-0004", "2026-12-10", 1.0) == "H-LET-0004-03"


def test_lineage_walks_from_child_to_root(app):
    chain = [b["batch_id"] for b in app.repo.lineage("LET-0004")]
    assert chain == ["LET-0004", "LET-0003"]


def test_lineage_survives_a_cycle(app):
    app.conn.execute("UPDATE batches SET parent_batch_id = 'LET-0004' WHERE batch_id = 'LET-0003'")
    assert len(app.repo.lineage("LET-0004")) == 2


def test_split_keeps_seed_lot_and_sowing_date(app):
    children = app.repo.split_batch("LET-0001", ["Rack E1", "Rack E2"])
    parent = app.repo.get_batch("LET-0001")
    assert parent["status"] == "SPLIT"
    for cid in children:
        child = app.repo.get_batch(cid)
        assert child["parent_batch_id"] == "LET-0001"
        assert child["seed_lot"] == parent["seed_lot"]
        assert child["sown_on"] == parent["sown_on"]


def test_foreign_keys_reject_unknown_seed_lot(app):
    with pytest.raises(sqlite3.IntegrityError):
        app.repo.create_batch("lettuce", "SL-9999", "Rack Z9", "2026-12-01")


def test_weight_must_be_positive_at_db_level(app):
    with pytest.raises(sqlite3.IntegrityError):
        app.repo.add_harvest("LET-0001", "2026-12-10", 0)


def test_session_round_trip(app):
    app.repo.save_session("s", '{"a": 1}')
    app.repo.save_session("s", '{"a": 2}')
    assert app.repo.load_session("s") == '{"a": 2}'

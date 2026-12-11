"""Persistence and lineage (owner: Kanakala Vighnesh)."""
import sqlite3

import pytest

from hydrotrace.repository import Repository, TransactionError


class FlakyConn:
    """Wraps a real connection and makes chosen SQL statements fail.

    sqlite3.Connection is a C type, so its methods can't be patched on the instance.
    fail_on maps a statement prefix to how many times it should fail before working again.
    """

    def __init__(self, conn, fail_on):
        self._conn = conn
        self.fail_on = dict(fail_on)

    def execute(self, sql, *args):
        for prefix, left in self.fail_on.items():
            if left > 0 and sql.startswith(prefix):
                self.fail_on[prefix] = left - 1
                raise sqlite3.OperationalError("simulated failure on " + prefix)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def _count(conn, table):
    return conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]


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


# transactions and savepoints


def test_inner_failure_rolls_back_only_the_inner_block(app):
    before = _count(app.conn, "audit_log")
    with app.repo.transaction():
        app.repo.log_audit("s", "outer", "X", "SUCCESS")
        with pytest.raises(ValueError):
            with app.repo.transaction():
                app.repo.log_audit("s", "inner", "X", "SUCCESS")
                raise ValueError("tool failed")
        assert app.repo._depth == 1
    actions = [e["action"] for e in app.repo.audit_entries("X")]
    assert actions == ["outer"]
    assert _count(app.conn, "audit_log") == before + 1


def test_outer_failure_rolls_back_everything(app):
    before = _count(app.conn, "harvests")
    with pytest.raises(RuntimeError):
        with app.repo.transaction():
            app.repo.add_harvest("LET-0001", "2026-12-10", 1.0)
            raise RuntimeError("turn failed")
    assert _count(app.conn, "harvests") == before
    assert not app.conn.in_transaction


def test_release_failure_rolls_back(app):
    repo = Repository(FlakyConn(app.conn, {"RELEASE": 1}))
    before = _count(app.conn, "audit_log")
    with repo.transaction():
        with pytest.raises(sqlite3.OperationalError):
            with repo.transaction():
                repo.log_audit("s", "inner", "R", "SUCCESS")
        # the savepoint was undone, so nothing from the inner block is visible
        assert _count(app.conn, "audit_log") == before
    assert repo._depth == 0


def test_commit_failure_leaves_connection_usable(app):
    repo = Repository(FlakyConn(app.conn, {"COMMIT": 1}))
    before = _count(app.conn, "harvests")
    with pytest.raises(sqlite3.OperationalError):
        with repo.transaction():
            repo.add_harvest("LET-0001", "2026-12-10", 1.0)
    assert _count(app.conn, "harvests") == before
    assert not app.conn.in_transaction
    # the next transaction works normally
    assert repo.add_harvest("LET-0001", "2026-12-10", 1.0) == "H-LET-0001-01"


def test_failed_rollback_escalates_to_transaction_error(app):
    repo = Repository(FlakyConn(app.conn, {"ROLLBACK TO": 1}))
    with repo.transaction():
        with pytest.raises(TransactionError):
            with repo.transaction():
                raise ValueError("tool failed")
    # TransactionError is not a sqlite3.Error, so per-tool handlers can't swallow it
    assert not issubclass(TransactionError, sqlite3.Error)


def test_audit_failure_undoes_the_harvest_in_the_same_block(app):
    """The original bug: harvest written, then the audit insert fails, harvest must not persist."""
    before = _count(app.conn, "harvests")
    with pytest.raises(sqlite3.IntegrityError):
        with app.repo.transaction():
            app.repo.add_harvest("LET-0001", "2026-12-10", 1.0)
            app.conn.execute("INSERT INTO audit_log (ts, action, status) VALUES (NULL, 'x', 'y')")
    assert _count(app.conn, "harvests") == before


# other repository behaviour


def test_resolve_issues_only_closes_the_given_observations(app):
    first = app.repo.add_observation("LET-0001", "2026-12-10", "ph", "CRITICAL", value=7.4, unit="pH")
    second = app.repo.add_observation("LET-0001", "2026-12-10", "ph", "CRITICAL", value=7.6, unit="pH")
    assert app.repo.resolve_issues("LET-0001", "2026-12-10", "flushed", obs_ids=[first]) == 1
    open_ids = [o["obs_id"] for o in app.repo.open_issues("LET-0001")]
    assert open_ids == [second]
    assert app.repo.resolve_issues("LET-0001", "2026-12-10", "flushed", obs_ids=[]) == 0


def test_split_of_unknown_batch_creates_nothing(app):
    before = _count(app.conn, "batches")
    with pytest.raises(KeyError):
        app.repo.split_batch("LET-9999", ["Rack E1"])
    assert _count(app.conn, "batches") == before


def test_clear_all_empties_every_table(app):
    app.repo.clear_all()
    for table in ("seed_lots", "batches", "observations", "harvests", "audit_log", "sessions"):
        assert _count(app.conn, table) == 0


# input checks at the repository level


def test_split_needs_at_least_two_locations(app):
    with pytest.raises(ValueError):
        app.repo.split_batch("LET-0001", [])
    with pytest.raises(ValueError):
        app.repo.split_batch("LET-0001", ["Rack E1"])
    assert app.repo.get_batch("LET-0001")["status"] == "ACTIVE"
    assert app.repo.children("LET-0001") == []


def test_unknown_batch_gives_a_clear_error_for_harvests_and_observations(app):
    with pytest.raises(KeyError):
        app.repo.add_harvest("LET-9999", "2026-12-10", 1.0)
    with pytest.raises(KeyError):
        app.repo.add_observation("LET-9999", "2026-12-10", "ph", "OK", value=6.0)
    assert _count(app.conn, "harvests") == 2


def test_harvest_id_does_not_repeat_after_a_gap(app):
    app.repo.add_harvest("LET-0004", "2026-12-09", 1.0)          # H-LET-0004-02
    app.conn.execute("DELETE FROM harvests WHERE harvest_id = 'H-LET-0004-01'")
    assert app.repo.add_harvest("LET-0004", "2026-12-10", 1.0) == "H-LET-0004-03"

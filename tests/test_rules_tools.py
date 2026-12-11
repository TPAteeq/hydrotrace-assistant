"""Business rules and tool status reporting (owner: Pradhumn Singh)."""
import sqlite3

import pytest

from hydrotrace import rules
from hydrotrace.tools import Status


def test_reading_severity_bands():
    assert rules.classify_reading("lettuce", "ph", 6.0)[0] == "OK"
    assert rules.classify_reading("lettuce", "ph", 6.8)[0] == "WARN"
    assert rules.classify_reading("lettuce", "ph", 7.4)[0] == "CRITICAL"


def test_critical_reading_puts_batch_on_hold(app):
    r = app.tools.log_observation("LET-0001", "ph", value=7.4)
    assert r.status == Status.SUCCESS and r.data["hold_applied"]
    assert app.repo.get_batch("LET-0001")["status"] == "ON_HOLD"


def test_implausible_reading_is_blocked_and_not_saved(app):
    before = len(app.repo.observations("LET-0001"))
    r = app.tools.log_observation("LET-0001", "ph", value=25)
    assert r.status == Status.BLOCKED
    assert len(app.repo.observations("LET-0001")) == before


def test_harvest_blocked_for_each_rule(app):
    cases = {
        "BAS-0001": "unresolved critical",     # open root rot, on hold
        "BAS-0002": "recalled",                # recalled seed lot
        "LET-0002": "days old",                # too young
        "SPI-0001": "CLOSED",                  # closed batch
    }
    for batch_id, fragment in cases.items():
        r = app.tools.record_harvest(batch_id, 2.0)
        assert r.status == Status.BLOCKED, batch_id
        assert any(fragment in reason for reason in r.reasons), (batch_id, r.reasons)
        assert app.repo.harvests_for_batch(batch_id) == [] or batch_id == "SPI-0001"


def test_harvest_success_and_audit(app):
    r = app.tools.record_harvest("LET-0001", 4.2)
    assert r.status == Status.SUCCESS
    assert app.repo.get_harvest(r.data["harvest_id"])["weight_kg"] == 4.2
    assert app.repo.audit_entries("LET-0001")[-1]["status"] == "SUCCESS"


def test_register_rejects_wrong_crop_and_occupied_rack(app):
    r = app.tools.register_batch("basil", "SL-1001", "Rack A1")
    assert r.status == Status.BLOCKED
    assert any("lettuce seed" in x for x in r.reasons)
    assert any("occupied" in x for x in r.reasons)


def test_discard_needs_approval(app):
    r = app.tools.request_discard("BAS-0002", "recall")
    assert r.status == Status.PENDING_APPROVAL
    assert app.repo.get_batch("BAS-0002")["status"] == "ACTIVE"


def test_notify_is_simulated(app):
    r = app.tools.notify("shift lead", "hello")
    assert r.status == Status.SIMULATED
    assert "simulated" in r.message.lower()


def test_unavailable_label_printer_fails_honestly(app):
    r = app.tools.print_label("H-LET-0004-01")
    assert r.status == Status.FAILED


def test_database_error_becomes_failed(app, monkeypatch):
    def boom(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(app.repo, "add_harvest", boom)
    r = app.tools.record_harvest("LET-0001", 1.0)
    assert r.status == Status.FAILED
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_resolve_lifts_hold(app):
    r = app.tools.resolve_issues("BAS-0001", "replaced reservoir")
    assert r.status == Status.SUCCESS and r.data["released"]
    assert app.repo.get_batch("BAS-0001")["status"] == "ACTIVE"


# Regression tests for issues found in the Codex review.

def test_audit_failure_rolls_back_the_operation(app, monkeypatch):
    def broken_audit(*a, **k):
        raise sqlite3.OperationalError("audit table locked")
    monkeypatch.setattr(app.repo, "log_audit", broken_audit)
    r = app.tools.record_harvest("LET-0001", 2.0)
    assert r.status == Status.FAILED
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_failed_hold_rolls_back_the_observation(app, monkeypatch):
    before = len(app.repo.observations("LET-0001"))
    def broken(*a, **k):
        raise sqlite3.OperationalError("disk full")
    monkeypatch.setattr(app.repo, "set_status", broken)
    r = app.tools.log_observation("LET-0001", "ph", value=7.4)
    assert r.status == Status.FAILED
    assert len(app.repo.observations("LET-0001")) == before


def test_malformed_printer_url_fails_cleanly(app):
    app.tools.label_printer_url = "not-a-url"
    assert app.tools.print_label("H-LET-0004-01").status == Status.FAILED


def test_failed_readiness_renders(app, monkeypatch):
    from hydrotrace import responder
    def broken(*a, **k):
        raise sqlite3.OperationalError("boom")
    monkeypatch.setattr(app.repo, "get_seed_lot", broken)
    r = app.tools.harvest_readiness("LET-0001")
    assert r.status == Status.FAILED
    assert responder.render(r).startswith("[FAILED]")


def test_clear_finding_is_info_and_no_hold(app):
    r = app.tools.log_observation("LET-0001", "clear", note="checked, no aphid found")
    assert r.data["severity"] == "INFO" and not r.data["hold_applied"]


# Second review round.

def test_negation_after_the_term_and_hedging():
    assert rules.find_issues("root rot is not present") == ([], ["root rot"])
    assert rules.find_issues("cannot rule out root rot")[0] == ["root rot"]
    assert rules.find_issues("possible pythium")[0] == ["pythium"]
    assert rules.find_issues("no sign of aphids") == ([], ["aphid"])


@pytest.mark.parametrize("url", ["http://127.0.0.1:badport", "http://local host/"])
def test_invalid_printer_urls_fail_cleanly(app, url):
    app.tools.label_printer_url = url
    assert app.tools.print_label("H-LET-0004-01").status == Status.FAILED


def test_release_failure_rolls_back(app, monkeypatch):
    """If finalising the tool's savepoint fails, the harvest must not survive."""
    calls = {"n": 0}
    real_execute = app.conn.execute

    class Conn:
        def __getattr__(self, name):
            return getattr(app.conn, name)

        def execute(self, sql, *args):
            if sql.startswith("RELEASE") and calls["n"] == 0:
                calls["n"] += 1
                raise sqlite3.OperationalError("release refused")
            return real_execute(sql, *args)

    monkeypatch.setattr(app.repo, "conn", Conn())
    r = app.tools.record_harvest("LET-0001", 2.0)
    assert r.status == Status.FAILED
    assert app.repo.harvests_for_batch("LET-0001") == []
    assert not app.conn.in_transaction


def test_commit_failure_leaves_connection_usable(app, monkeypatch):
    real_execute = app.conn.execute
    state = {"fail": True}

    class Conn:
        def __getattr__(self, name):
            return getattr(app.conn, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and state["fail"]:
                state["fail"] = False
                raise sqlite3.OperationalError("commit refused")
            return real_execute(sql, *args)

    monkeypatch.setattr(app.repo, "conn", Conn())
    with pytest.raises(sqlite3.OperationalError):
        with app.repo.transaction():
            app.repo.add_harvest("LET-0001", "2026-12-10", 1.0)
    assert app.repo.harvests_for_batch("LET-0001") == []
    assert app.tools.record_harvest("LET-0001", 1.0).status == Status.SUCCESS


def test_printer_accepted_then_db_failure_is_reported_honestly(app, monkeypatch):
    import io
    import urllib.request
    from hydrotrace import responder

    class Resp(io.BytesIO):
        status = 200

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Resp(b"ok"))
    app.tools.label_printer_url = "http://printer.local/print"

    def broken(*a, **k):
        raise sqlite3.OperationalError("audit locked")
    monkeypatch.setattr(app.repo, "log_audit", broken)
    r = app.tools.print_label("H-LET-0004-01")
    assert r.status == Status.FAILED and r.data["external_done"]
    text = responder.render(r)
    assert "accepted" in text and "Do not repeat" in text and "Nothing was changed" not in text


# Treatments with a withholding period, and the impact query.

def test_withholding_interval_blocks_harvest_until_it_lapses():
    from datetime import date
    batch = {"batch_id": "LET-0005", "status": "ACTIVE", "crop": "lettuce", "sown_on": "2026-10-26"}
    t = [{"product": "neem oil", "applied_on": "2026-12-07", "withholding_days": 7}]
    today = date(2026, 12, 10)
    blocked = rules.harvest_violations(batch, None, [], today, 2.0, today, t)
    assert blocked == ["neem oil was applied on 2026-12-07 with a 7-day withholding period; harvest allowed from 2026-12-14"]
    later = date(2026, 12, 14)
    assert rules.harvest_violations(batch, None, [], later, 2.0, later, t) == []
    assert rules.active_withholding([], today) is None
    assert rules.harvest_violations(batch, None, [], today, 2.0, today) == []  # no treatments known


def test_seeded_treatment_blocks_let_0005(app):
    r = app.tools.record_harvest("LET-0005", 1.5)
    assert r.status == Status.BLOCKED and "neem oil" in r.reasons[0]
    assert app.repo.harvests_for_batch("LET-0005") == []
    ready = app.tools.harvest_readiness("LET-0005")
    assert ready.data["ready"] is False and "neem oil" in ready.data["reasons"][0]


def test_log_treatment_validates_and_audits(app):
    bad = app.tools.log_treatment("LET-0999", "neem oil", 7)
    assert bad.status == Status.BLOCKED
    bad = app.tools.log_treatment("LET-0001", "neem oil", 99)
    assert bad.status == Status.BLOCKED and "between 0 and" in bad.reasons[0]
    bad = app.tools.log_treatment("SPI-0001", "neem oil", 1)
    assert bad.status == Status.BLOCKED and "CLOSED" in bad.reasons[0]
    assert app.repo.treatments_for_batch("LET-0001") == []
    ok = app.tools.log_treatment("LET-0001", "neem oil", 7)
    assert ok.status == Status.SUCCESS and ok.data["harvest_from"] == "2026-12-17"
    assert len(app.repo.treatments_for_batch("LET-0001")) == 1
    assert app.repo.audit_entries("LET-0001")[-1]["action"] == "log_treatment"
    assert app.tools.record_harvest("LET-0001", 2.0).status == Status.BLOCKED


def test_impact_query_filters_by_window_location_and_kind(app):
    r = app.tools.impact_query(window_days=14)
    assert r.status == Status.SUCCESS and r.data["batches"] == ["BAS-0001", "LET-0004"]
    assert app.tools.impact_query(window_days=14, location="Rack A3").data["batches"] == ["LET-0004"]
    assert app.tools.impact_query(window_days=14, kind="ph").data["batches"] == []
    assert app.tools.impact_query(window_days=5).data["batches"] == ["BAS-0001"]
    assert app.tools.impact_query(window_days=0).data["window_days"] == 1
    assert all(e["action"] != "impact_query" for e in app.repo.audit_entries())

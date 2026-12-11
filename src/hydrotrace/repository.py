from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional

CROP_CODES = {
    "lettuce": "LET",
    "basil": "BAS",
    "spinach": "SPI",
    "strawberry": "STR",
    "tomato": "TOM",
    "kale": "KAL",
}


class TransactionError(RuntimeError):
    """Raised when a rollback itself fails. Deliberately not a sqlite3.Error."""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    return dict(row) if row is not None else None


class Repository:
    """All SQL lives here. Callers get plain dicts back, never sqlite3.Row objects."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._depth = 0

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Outermost call opens a transaction; nested calls use savepoints.

        An exception rolls back only the innermost block, so a failed tool call inside a
        turn is undone completely while the rest of the turn can still be committed.
        COMMIT and RELEASE sit inside the try, so a failure while finalising also rolls back.
        """
        depth = self._depth
        name = "sp%d" % depth
        self.conn.execute("BEGIN" if depth == 0 else "SAVEPOINT " + name)
        self._depth += 1
        try:
            yield
            self.conn.execute("COMMIT" if depth == 0 else "RELEASE " + name)
        except BaseException as exc:
            try:
                if depth == 0:
                    if self.conn.in_transaction:
                        self.conn.execute("ROLLBACK")
                else:
                    self.conn.execute("ROLLBACK TO " + name)
                    self.conn.execute("RELEASE " + name)
            except sqlite3.Error as rollback_exc:
                # The savepoint is in an unknown state. Escalate past the per-tool
                # sqlite3.Error handlers so the whole turn is rolled back.
                raise TransactionError("rollback of %s failed: %s" % (name, rollback_exc)) from exc
            raise
        finally:
            self._depth = depth

    def clear_all(self) -> None:
        with self.transaction():
            for table in ("audit_log", "sessions", "harvests", "treatments", "observations", "batches",
                          "seed_lots"):
                self.conn.execute("DELETE FROM %s" % table)

    # seed lots

    def add_seed_lot(self, lot_code: str, crop: str, variety: str = "", supplier: str = "",
                     received_on: str = "", status: str = "OK") -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT INTO seed_lots VALUES (?, ?, ?, ?, ?, ?)",
                (lot_code, crop, variety, supplier, received_on, status),
            )

    def get_seed_lot(self, lot_code: str) -> Optional[Dict[str, Any]]:
        return _row(self.conn.execute(
            "SELECT * FROM seed_lots WHERE lot_code = ?", (lot_code,)).fetchone())

    # batches

    def next_batch_id(self, crop: str) -> str:
        prefix = CROP_CODES.get(crop, crop[:3].upper())
        rows = self.conn.execute(
            "SELECT batch_id FROM batches WHERE batch_id LIKE ?", (prefix + "-%",)).fetchall()
        numbers = [int(r["batch_id"].split("-")[1]) for r in rows
                   if r["batch_id"].split("-")[1].isdigit()]
        return "%s-%04d" % (prefix, max(numbers, default=0) + 1)

    def create_batch(self, crop: str, seed_lot: str, location: str, sown_on: str,
                     variety: str = "", system: str = "", parent_batch_id: Optional[str] = None,
                     batch_id: Optional[str] = None, status: str = "ACTIVE") -> str:
        batch_id = batch_id or self.next_batch_id(crop)
        with self.transaction():
            self.conn.execute(
                "INSERT INTO batches (batch_id, crop, variety, seed_lot, system, location, sown_on,"
                " status, parent_batch_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (batch_id, crop, variety, seed_lot, system, location, sown_on, status,
                 parent_batch_id, _now()),
            )
        return batch_id

    def get_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        return _row(self.conn.execute(
            "SELECT * FROM batches WHERE batch_id = ?", (batch_id,)).fetchone())

    def find_batches(self, crop: Optional[str] = None, statuses: Optional[List[str]] = None,
                     location: Optional[str] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM batches WHERE 1=1", []  # type: str, List[Any]
        if crop:
            sql += " AND crop = ?"
            args.append(crop)
        if statuses:
            sql += " AND status IN (%s)" % ",".join("?" * len(statuses))
            args.extend(statuses)
        if location:
            sql += " AND lower(location) = lower(?)"
            args.append(location)
        return [dict(r) for r in self.conn.execute(sql + " ORDER BY batch_id", args)]

    def all_batch_ids(self) -> List[str]:
        return [r["batch_id"] for r in self.conn.execute("SELECT batch_id FROM batches")]

    def set_status(self, batch_id: str, status: str) -> None:
        with self.transaction():
            self.conn.execute("UPDATE batches SET status = ? WHERE batch_id = ?", (status, batch_id))

    def children(self, batch_id: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM batches WHERE parent_batch_id = ? ORDER BY batch_id", (batch_id,))]

    def split_batch(self, batch_id: str, locations: List[str]) -> List[str]:
        """Parent becomes SPLIT and each child inherits crop, seed lot and sowing date.

        Runs in one transaction so a failure part-way leaves no orphan children.
        """
        parent = self.get_batch(batch_id)
        if parent is None:
            raise KeyError(batch_id)
        if len(locations) < 2:
            raise ValueError("a split needs at least two destination locations")
        new_ids = []  # type: List[str]
        prefix = CROP_CODES.get(parent["crop"], parent["crop"][:3].upper())
        with self.transaction():
            start = int(self.next_batch_id(parent["crop"]).split("-")[1])
            for offset, loc in enumerate(locations):
                child_id = "%s-%04d" % (prefix, start + offset)
                self.conn.execute(
                    "INSERT INTO batches (batch_id, crop, variety, seed_lot, system, location,"
                    " sown_on, status, parent_batch_id, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?)",
                    (child_id, parent["crop"], parent["variety"], parent["seed_lot"],
                     parent["system"], loc, parent["sown_on"], batch_id, _now()),
                )
                new_ids.append(child_id)
            self.conn.execute("UPDATE batches SET status = 'SPLIT' WHERE batch_id = ?", (batch_id,))
        return new_ids

    # observations

    def add_observation(self, batch_id: str, observed_on: str, kind: str, severity: str,
                        value: Optional[float] = None, unit: str = "", note: str = "") -> int:
        if self.get_batch(batch_id) is None:
            raise KeyError(batch_id)
        with self.transaction():
            cur = self.conn.execute(
                "INSERT INTO observations (batch_id, observed_on, kind, value, unit, note, severity,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (batch_id, observed_on, kind, value, unit, note, severity, _now()),
            )
        return int(cur.lastrowid)

    def observations(self, batch_id: str, kind: Optional[str] = None,
                     limit: Optional[int] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM observations WHERE batch_id = ?", [batch_id]  # type: str, List[Any]
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        sql += " ORDER BY observed_on DESC, obs_id DESC"
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        return [dict(r) for r in self.conn.execute(sql, args)]

    def open_issues(self, batch_id: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM observations WHERE batch_id = ? AND severity = 'CRITICAL'"
            " AND resolved_on IS NULL ORDER BY obs_id", (batch_id,))]

    def resolve_issues(self, batch_id: str, resolved_on: str, resolution: str,
                       obs_ids: Optional[List[int]] = None) -> int:
        """Close open critical observations. With obs_ids, only those exact ones are closed."""
        sql = ("UPDATE observations SET resolved_on = ?, resolution = ? WHERE batch_id = ?"
               " AND severity = 'CRITICAL' AND resolved_on IS NULL")
        args = [resolved_on, resolution, batch_id]  # type: List[Any]
        if obs_ids is not None:
            if not obs_ids:
                return 0
            sql += " AND obs_id IN (%s)" % ",".join("?" * len(obs_ids))
            args.extend(obs_ids)
        with self.transaction():
            cur = self.conn.execute(sql, args)
        return cur.rowcount

    def flagged_observations(self, since: Optional[str] = None, until: Optional[str] = None,
                             location: Optional[str] = None, kind: Optional[str] = None,
                             batch_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """WARN and CRITICAL observations in a date window, joined with the batch they sit on.

        Used by the impact query: "which batches had readings out of range last week?".
        """
        sql = ("SELECT o.*, b.crop, b.location, b.status AS batch_status FROM observations o"
               " JOIN batches b ON b.batch_id = o.batch_id"
               " WHERE o.severity IN ('WARN', 'CRITICAL')")
        args = []  # type: List[Any]
        if since:
            sql += " AND o.observed_on >= ?"
            args.append(since)
        if until:
            sql += " AND o.observed_on <= ?"
            args.append(until)
        if location:
            sql += " AND lower(b.location) = lower(?)"
            args.append(location)
        if kind:
            sql += " AND o.kind = ?"
            args.append(kind)
        if batch_id:
            sql += " AND o.batch_id = ?"
            args.append(batch_id)
        sql += " ORDER BY o.observed_on DESC, o.obs_id DESC"
        return [dict(r) for r in self.conn.execute(sql, args)]

    # treatments

    def add_treatment(self, batch_id: str, applied_on: str, product: str,
                      withholding_days: int = 0, note: str = "") -> int:
        with self.transaction():
            cur = self.conn.execute(
                "INSERT INTO treatments (batch_id, applied_on, product, withholding_days, note, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (batch_id, applied_on, product, int(withholding_days), note, _now()),
            )
        return int(cur.lastrowid)

    def treatments_for_batch(self, batch_id: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM treatments WHERE batch_id = ? ORDER BY applied_on DESC, treatment_id DESC",
            (batch_id,))]

    # harvests

    def add_harvest(self, batch_id: str, harvested_on: str, weight_kg: float) -> str:
        if self.get_batch(batch_id) is None:
            raise KeyError(batch_id)
        with self.transaction():
            # Next number after the highest existing one, so IDs stay unique even if a row is ever removed.
            prefix = "H-%s-" % batch_id
            rows = self.conn.execute(
                "SELECT harvest_id FROM harvests WHERE batch_id = ?", (batch_id,)).fetchall()
            numbers = [int(r["harvest_id"][len(prefix):]) for r in rows
                       if r["harvest_id"][len(prefix):].isdigit()]
            harvest_id = "%s%02d" % (prefix, max(numbers, default=0) + 1)
            self.conn.execute(
                "INSERT INTO harvests VALUES (?, ?, ?, ?, ?)",
                (harvest_id, batch_id, harvested_on, weight_kg, _now()),
            )
        return harvest_id

    def get_harvest(self, harvest_id: str) -> Optional[Dict[str, Any]]:
        return _row(self.conn.execute(
            "SELECT * FROM harvests WHERE harvest_id = ?", (harvest_id,)).fetchone())

    def harvests_for_batch(self, batch_id: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM harvests WHERE batch_id = ? ORDER BY harvest_id", (batch_id,))]

    # lineage

    def lineage(self, batch_id: str) -> List[Dict[str, Any]]:
        """Batch chain from the given batch up to the root batch. A cycle guard stops bad data looping."""
        chain, seen = [], set()  # type: List[Dict[str, Any]], set
        current = self.get_batch(batch_id)
        while current is not None and current["batch_id"] not in seen:
            chain.append(current)
            seen.add(current["batch_id"])
            parent_id = current["parent_batch_id"]
            current = self.get_batch(parent_id) if parent_id else None
        return chain

    # audit + sessions

    def log_audit(self, session_id: str, action: str, target: str, status: str,
                  detail: Any = None) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT INTO audit_log (ts, session_id, action, target, status, detail)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (_now(), session_id, action, target, status,
                 json.dumps(detail, default=str) if detail is not None else None),
            )

    def audit_entries(self, target: Optional[str] = None) -> List[Dict[str, Any]]:
        if target:
            rows = self.conn.execute("SELECT * FROM audit_log WHERE target = ? ORDER BY id", (target,))
        else:
            rows = self.conn.execute("SELECT * FROM audit_log ORDER BY id")
        return [dict(r) for r in rows]

    def load_session(self, session_id: str) -> Optional[str]:
        row = self.conn.execute(
            "SELECT state_json FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        return row["state_json"] if row else None

    def save_session(self, session_id: str, state_json: str) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT INTO sessions VALUES (?, ?, ?) ON CONFLICT(session_id)"
                " DO UPDATE SET state_json = excluded.state_json, updated_at = excluded.updated_at",
                (session_id, state_json, _now()),
            )

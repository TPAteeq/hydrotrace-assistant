from __future__ import annotations

import functools
import http.client
import json
import sqlite3
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from . import rules
from .config import today as default_today
from .repository import Repository


class Status(str, Enum):
    SUCCESS = "SUCCESS"
    SIMULATED = "SIMULATED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"


@dataclass
class ActionResult:
    status: Status
    action: str
    message: str
    data: Dict[str, Any] = field(default_factory=dict)
    reasons: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == Status.SUCCESS


def _guarded(action: str) -> Callable:
    """Run a tool call and its audit row in one savepoint.

    A database error rolls the whole call back, so "nothing was saved" is then literally
    true. The FAILED outcome is audited afterwards in a separate savepoint, best effort.
    """
    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def inner(self: "Coordinator", *args: Any, **kwargs: Any) -> ActionResult:
            self.external_effect = None
            try:
                with self.repo.transaction():
                    return fn(self, *args, **kwargs)
            except sqlite3.Error as exc:
                if self.external_effect:
                    # The database rolled back, but an outside system already acted. Say so.
                    result = ActionResult(
                        Status.FAILED, action,
                        "%s, but the database write failed, so it is not in the audit trail. "
                        "Do not repeat it; check the device first." % self.external_effect,
                        data={"external_done": True}, reasons=[str(exc)])
                else:
                    result = ActionResult(Status.FAILED, action,
                                          "Database error, nothing was saved.", reasons=[str(exc)])
                target = kwargs.get("batch_id") or (args[0] if args and isinstance(args[0], str) else "")
                try:
                    with self.repo.transaction():
                        self._audit(action, target, result)
                except sqlite3.Error:
                    pass
                return result
        return inner
    return wrap


class Coordinator:
    """The backend tools the dialogue manager may call. Rules are checked here, never in the NLU."""

    def __init__(self, repo: Repository, session_id: str = "system",
                 label_printer_url: str = "", today_fn: Callable[[], date] = default_today):
        self.repo = repo
        self.session_id = session_id
        self.label_printer_url = label_printer_url
        self.today = today_fn
        self.external_effect = None  # type: Optional[str]

    def _audit(self, action: str, target: str, result: ActionResult) -> ActionResult:
        self.repo.log_audit(self.session_id, action, target, result.status.value,
                            {"message": result.message, "reasons": result.reasons,
                             "data": result.data})
        return result

    def _blocked(self, action: str, target: str, message: str, reasons: List[str]) -> ActionResult:
        return self._audit(action, target, ActionResult(Status.BLOCKED, action, message,
                                                        reasons=reasons))

    @staticmethod
    def _parse_date(value: Optional[str], fallback: date) -> date:
        return date.fromisoformat(value) if value else fallback

    # write actions

    @_guarded("register_batch")
    def register_batch(self, crop: str, seed_lot: str, location: str, variety: str = "",
                       system: str = "", sown_on: Optional[str] = None) -> ActionResult:
        action = "register_batch"
        sown = self._parse_date(sown_on, self.today())
        reasons = []
        if crop not in rules.CROP_PROFILES:
            reasons.append("no crop profile for '%s' (known: %s)"
                           % (crop, ", ".join(sorted(rules.CROP_PROFILES))))
        lot = self.repo.get_seed_lot(seed_lot)
        if lot is None:
            reasons.append("seed lot %s is not in the seed-lot register" % seed_lot)
        else:
            if lot["crop"] != crop:
                reasons.append("seed lot %s is %s seed, not %s" % (seed_lot, lot["crop"], crop))
            if lot["status"] == "RECALLED":
                reasons.append("seed lot %s has been recalled" % seed_lot)
        occupied = self.repo.find_batches(statuses=["ACTIVE", "ON_HOLD"], location=location)
        if occupied:
            reasons.append("%s is already occupied by %s" % (location, occupied[0]["batch_id"]))
        if sown > self.today():
            reasons.append("sowing date %s is in the future" % sown.isoformat())
        if reasons:
            return self._blocked(action, seed_lot, "Batch not registered.", reasons)
        batch_id = self.repo.create_batch(crop=crop, seed_lot=seed_lot, location=location,
                                          sown_on=sown.isoformat(), variety=variety or
                                          (lot["variety"] if lot else ""), system=system)
        return self._audit(action, batch_id, ActionResult(
            Status.SUCCESS, action, "Registered batch %s." % batch_id,
            data={"batch": self.repo.get_batch(batch_id)}))

    @_guarded("log_observation")
    def log_observation(self, batch_id: str, kind: str, value: Optional[float] = None,
                        note: str = "", observed_on: Optional[str] = None) -> ActionResult:
        action = "log_observation"
        batch = self.repo.get_batch(batch_id)
        if batch is None:
            return self._blocked(action, batch_id, "Observation not saved.",
                                 ["batch %s does not exist" % batch_id])
        if batch["status"] in ("CLOSED", "DISCARDED", "SPLIT"):
            return self._blocked(action, batch_id, "Observation not saved.",
                                 ["batch %s is %s; log against its active successor instead"
                                  % (batch_id, batch["status"])])
        when = self._parse_date(observed_on, self.today())
        if when > self.today() or when < date.fromisoformat(batch["sown_on"]):
            return self._blocked(action, batch_id, "Observation not saved.",
                                 ["observation date %s is outside the batch's life" % when])
        if value is not None:
            try:
                severity, explanation = rules.classify_reading(batch["crop"], kind, value)
            except ValueError as exc:
                return self._blocked(action, batch_id, "Observation not saved.", [str(exc)])
            unit = rules.UNITS.get(kind, "")
        elif kind == "clear":
            severity, explanation, unit = "INFO", "negative finding: %s" % note, ""
        else:
            severity = rules.classify_issue(note)
            explanation = "issue reported: %s" % note
            unit = ""
        obs_id = self.repo.add_observation(batch_id, when.isoformat(), kind, severity,
                                           value=value, unit=unit, note=note)
        hold = severity == "CRITICAL" and batch["status"] == "ACTIVE"
        if hold:
            self.repo.set_status(batch_id, "ON_HOLD")
        return self._audit(action, batch_id, ActionResult(
            Status.SUCCESS, action, "Saved observation #%d on %s." % (obs_id, batch_id),
            data={"obs_id": obs_id, "severity": severity, "explanation": explanation,
                  "hold_applied": hold, "kind": kind, "value": value, "unit": unit,
                  "batch_id": batch_id}))

    @_guarded("log_treatment")
    def log_treatment(self, batch_id: str, product: str, withholding_days: int = 0,
                      applied_on: Optional[str] = None, note: str = "") -> ActionResult:
        """A spray or dose. Its withholding period blocks harvests until it has elapsed."""
        action = "log_treatment"
        batch = self.repo.get_batch(batch_id)
        if batch is None:
            return self._blocked(action, batch_id, "Treatment not saved.",
                                 ["batch %s does not exist" % batch_id])
        if batch["status"] in ("CLOSED", "DISCARDED", "SPLIT"):
            return self._blocked(action, batch_id, "Treatment not saved.",
                                 ["batch %s is %s; nothing growing to treat" % (batch_id, batch["status"])])
        when = self._parse_date(applied_on, self.today())
        reasons = []
        if when > self.today() or when < date.fromisoformat(batch["sown_on"]):
            reasons.append("application date %s is outside the batch's life" % when)
        days = int(withholding_days or 0)
        if days < 0 or days > rules.MAX_WITHHOLDING_DAYS:
            reasons.append("withholding period must be between 0 and %d days" % rules.MAX_WITHHOLDING_DAYS)
        product = (product or "").strip()
        if not product:
            reasons.append("the product name is missing")
        if reasons:
            return self._blocked(action, batch_id, "Treatment not saved.", reasons)
        tid = self.repo.add_treatment(batch_id, when.isoformat(), product, days, note)
        until = (when + timedelta(days=days)).isoformat()
        return self._audit(action, batch_id, ActionResult(
            Status.SUCCESS, action, "Saved treatment #%d on %s." % (tid, batch_id),
            data={"treatment_id": tid, "batch_id": batch_id, "product": product,
                  "withholding_days": days, "applied_on": when.isoformat(), "harvest_from": until}))

    @_guarded("record_harvest")
    def record_harvest(self, batch_id: str, weight_kg: Optional[float],
                       harvested_on: Optional[str] = None) -> ActionResult:
        action = "record_harvest"
        batch = self.repo.get_batch(batch_id)
        when = self._parse_date(harvested_on, self.today())
        lot = self.repo.get_seed_lot(batch["seed_lot"]) if batch else None
        issues = self.repo.open_issues(batch_id) if batch else []
        treatments = self.repo.treatments_for_batch(batch_id) if batch else []
        reasons = rules.harvest_violations(batch, lot, issues, when, weight_kg, self.today(), treatments)
        if reasons:
            return self._blocked(action, batch_id, "Harvest NOT recorded.", reasons)
        harvest_id = self.repo.add_harvest(batch_id, when.isoformat(), float(weight_kg))
        return self._audit(action, batch_id, ActionResult(
            Status.SUCCESS, action, "Recorded harvest %s." % harvest_id,
            data={"harvest_id": harvest_id, "batch_id": batch_id, "weight_kg": weight_kg,
                  "harvested_on": when.isoformat(), "seed_lot": batch["seed_lot"]}))

    @_guarded("resolve_issues")
    def request_resolution(self, batch_id: str, resolution: str) -> ActionResult:
        """Lifting a food-safety hold is never done in one step. This only checks and asks."""
        action = "resolve_issues"
        batch = self.repo.get_batch(batch_id)
        if batch is None:
            return self._blocked(action, batch_id, "Nothing resolved.",
                                 ["batch %s does not exist" % batch_id])
        issues = self.repo.open_issues(batch_id)
        if not issues:
            return self._blocked(action, batch_id, "Nothing resolved.",
                                 ["batch %s has no open critical observations" % batch_id])
        return self._audit(action, batch_id, ActionResult(
            Status.PENDING_APPROVAL, action, "Resolving issues on %s needs confirmation." % batch_id,
            data={"batch_id": batch_id, "resolution": resolution, "held": batch["status"] == "ON_HOLD",
                  "obs_ids": [o["obs_id"] for o in issues],
                  "issues": ["#%d %s" % (o["obs_id"], rules.describe_observation(o)) for o in issues]}))

    @_guarded("resolve_issues")
    def resolve_issues(self, batch_id: str, resolution: str,
                       obs_ids: Optional[List[int]] = None) -> ActionResult:
        """Close the approved observations. The hold lifts only if nothing critical is left open,
        so an issue reported after the approval was shown keeps the batch on hold."""
        action = "resolve_issues"
        batch = self.repo.get_batch(batch_id)
        if batch is None:
            return self._blocked(action, batch_id, "Nothing resolved.",
                                 ["batch %s does not exist" % batch_id])
        count = self.repo.resolve_issues(batch_id, self.today().isoformat(), resolution, obs_ids)
        if count == 0:
            return self._blocked(action, batch_id, "Nothing resolved.",
                                 ["the approved observations on %s are no longer open" % batch_id])
        remaining = self.repo.open_issues(batch_id)
        released = batch["status"] == "ON_HOLD" and not remaining
        if released:
            self.repo.set_status(batch_id, "ACTIVE")
        return self._audit(action, batch_id, ActionResult(
            Status.SUCCESS, action, "Resolved %d critical observation(s) on %s." % (count, batch_id),
            data={"count": count, "released": released, "batch_id": batch_id,
                  "remaining": ["#%d %s" % (o["obs_id"], rules.describe_observation(o)) for o in remaining]}))

    @_guarded("split_batch")
    def split_batch(self, batch_id: str, locations: List[str]) -> ActionResult:
        action = "split_batch"
        batch = self.repo.get_batch(batch_id)
        reasons = rules.split_violations(batch, locations)
        for loc in locations:
            occupied = self.repo.find_batches(statuses=["ACTIVE", "ON_HOLD"], location=loc)
            if occupied and occupied[0]["batch_id"] != batch_id:
                reasons.append("%s is already occupied by %s" % (loc, occupied[0]["batch_id"]))
        if reasons:
            return self._blocked(action, batch_id, "Batch not split.", reasons)
        children = self.repo.split_batch(batch_id, locations)
        return self._audit(action, batch_id, ActionResult(
            Status.SUCCESS, action, "Split %s into %s." % (batch_id, ", ".join(children)),
            data={"children": children, "locations": locations, "batch_id": batch_id}))

    @_guarded("discard_batch")
    def request_discard(self, batch_id: str, reason: str) -> ActionResult:
        """Discarding destroys traceable stock, so it only ever returns PENDING_APPROVAL here."""
        action = "discard_batch"
        batch = self.repo.get_batch(batch_id)
        if batch is None:
            return self._blocked(action, batch_id, "Discard not requested.",
                                 ["batch %s does not exist" % batch_id])
        if batch["status"] in ("CLOSED", "DISCARDED", "SPLIT"):
            return self._blocked(action, batch_id, "Discard not requested.",
                                 ["batch %s is already %s" % (batch_id, batch["status"])])
        return self._audit(action, batch_id, ActionResult(
            Status.PENDING_APPROVAL, action, "Discarding %s needs explicit confirmation." % batch_id,
            data={"batch_id": batch_id, "reason": reason}))

    @_guarded("discard_batch")
    def confirm_discard(self, batch_id: str, reason: str) -> ActionResult:
        action = "discard_batch"
        batch = self.repo.get_batch(batch_id)
        if batch is None or batch["status"] in ("CLOSED", "DISCARDED", "SPLIT"):
            return self._blocked(action, batch_id, "Batch not discarded.",
                                 ["batch %s can no longer be discarded" % batch_id])
        self.repo.set_status(batch_id, "DISCARDED")
        self.repo.add_observation(batch_id, self.today().isoformat(), "discard", "INFO",
                                  note="discarded: %s" % reason)
        return self._audit(action, batch_id, ActionResult(
            Status.SUCCESS, action, "Batch %s marked DISCARDED." % batch_id,
            data={"batch_id": batch_id, "reason": reason}))

    @_guarded("notify")
    def notify(self, recipient: str, message: str) -> ActionResult:
        """No messaging gateway in Phase I. The result says SIMULATED so nobody thinks it was sent."""
        return self._audit("notify", recipient, ActionResult(
            Status.SIMULATED, "notify",
            "Notification to %s was simulated, nothing was actually sent." % recipient,
            data={"recipient": recipient, "message": message}))

    @_guarded("print_label")
    def print_label(self, harvest_id: str) -> ActionResult:
        action = "print_label"
        harvest = self.repo.get_harvest(harvest_id)
        if harvest is None:
            return self._blocked(action, harvest_id, "No label printed.",
                                 ["harvest %s does not exist" % harvest_id])
        if not self.label_printer_url:
            return self._audit(action, harvest_id, ActionResult(
                Status.FAILED, action, "Label printer is unavailable, no label was printed.",
                reasons=["HYDRO_LABEL_PRINTER_URL is not configured"]))
        if not self.label_printer_url.lower().startswith(("http://", "https://")):
            return self._audit(action, harvest_id, ActionResult(
                Status.FAILED, action, "Label printer is unavailable, no label was printed.",
                reasons=["HYDRO_LABEL_PRINTER_URL must start with http:// or https://"]))
        payload = json.dumps({"harvest_id": harvest_id, "batch_id": harvest["batch_id"],
                              "weight_kg": harvest["weight_kg"]}).encode()
        try:
            req = urllib.request.Request(self.label_printer_url, data=payload,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=3) as resp:
                code = resp.status
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
            return self._audit(action, harvest_id, ActionResult(
                Status.FAILED, action, "Label printer did not respond, no label was printed.",
                reasons=[str(exc)]))
        if 200 <= code < 300:
            self.external_effect = "The printer accepted the label for %s" % harvest_id
            return self._audit(action, harvest_id, ActionResult(
                Status.SUCCESS, action, "Label for %s accepted by the printer service at %s."
                % (harvest_id, self.label_printer_url)))
        return self._audit(action, harvest_id, ActionResult(
            Status.FAILED, action, "Label printer returned HTTP %d, no label was printed." % code))

    # read-only queries

    @_guarded("batch_status")
    def batch_status(self, batch_id: str, kind: Optional[str] = None) -> ActionResult:
        batch = self.repo.get_batch(batch_id)
        if batch is None:
            return ActionResult(Status.BLOCKED, "batch_status", "Unknown batch.",
                                reasons=["batch %s does not exist" % batch_id])
        sown = date.fromisoformat(batch["sown_on"])
        return ActionResult(Status.SUCCESS, "batch_status", "Status of %s." % batch_id, data={
            "batch": batch,
            "age_days": (self.today() - sown).days,
            "observations": self.repo.observations(batch_id, kind=kind, limit=5),
            "open_issues": self.repo.open_issues(batch_id),
            "harvests": self.repo.harvests_for_batch(batch_id),
            "children": [c["batch_id"] for c in self.repo.children(batch_id)],
            "kind": kind,
        })

    @_guarded("harvest_readiness")
    def harvest_readiness(self, batch_id: str) -> ActionResult:
        """Dry run of the harvest rules. It writes nothing."""
        batch = self.repo.get_batch(batch_id)
        if batch is None:
            return ActionResult(Status.BLOCKED, "harvest_readiness", "Unknown batch.",
                                reasons=["batch %s does not exist" % batch_id])
        lot = self.repo.get_seed_lot(batch["seed_lot"])
        reasons = rules.harvest_violations(batch, lot, self.repo.open_issues(batch_id),
                                           self.today(), 1.0, self.today(),
                                           self.repo.treatments_for_batch(batch_id))
        min_days = rules.CROP_PROFILES.get(batch["crop"], {}).get("days_to_harvest")
        return ActionResult(Status.SUCCESS, "harvest_readiness", "Readiness of %s." % batch_id,
                            data={"batch": batch, "ready": not reasons, "reasons": reasons,
                                  "age_days": (self.today() - date.fromisoformat(batch["sown_on"])).days,
                                  "min_days": min_days})

    @_guarded("list_batches")
    def list_batches(self, crop: Optional[str] = None,
                     statuses: Optional[List[str]] = None) -> ActionResult:
        rows = self.repo.find_batches(crop=crop, statuses=statuses)
        return ActionResult(Status.SUCCESS, "list_batches", "%d batch(es)." % len(rows),
                            data={"batches": rows, "crop": crop, "statuses": statuses})

    @_guarded("trace_lineage")
    def trace(self, harvest_id: Optional[str] = None, batch_id: Optional[str] = None) -> ActionResult:
        harvest = None
        if harvest_id:
            harvest = self.repo.get_harvest(harvest_id)
            if harvest is None:
                return ActionResult(Status.BLOCKED, "trace_lineage", "Unknown harvest.",
                                    reasons=["harvest %s does not exist" % harvest_id])
            batch_id = harvest["batch_id"]
        if not batch_id or self.repo.get_batch(batch_id) is None:
            return ActionResult(Status.BLOCKED, "trace_lineage", "Unknown batch.",
                                reasons=["batch %s does not exist" % batch_id])
        chain = self.repo.lineage(batch_id)
        root_lot = self.repo.get_seed_lot(chain[-1]["seed_lot"])
        flagged = []  # type: List[Dict[str, Any]]
        for b in chain:
            flagged.extend(o for o in self.repo.observations(b["batch_id"])
                           if o["severity"] in ("WARN", "CRITICAL"))
        return ActionResult(Status.SUCCESS, "trace_lineage", "Lineage of %s." % (harvest_id or batch_id),
                            data={"harvest": harvest, "chain": chain, "seed_lot": root_lot,
                                  "flagged": flagged,
                                  "harvests": self.repo.harvests_for_batch(batch_id)})

    @_guarded("impact_query")
    def impact_query(self, window_days: int = 7, location: Optional[str] = None,
                     kind: Optional[str] = None, batch_id: Optional[str] = None) -> ActionResult:
        """Which batches had WARN or CRITICAL observations in the last N days. Writes nothing."""
        days = max(1, min(7 if window_days is None else int(window_days), 365))
        since = (self.today() - timedelta(days=days)).isoformat()
        rows = self.repo.flagged_observations(since=since, until=self.today().isoformat(),
                                              location=location, kind=kind, batch_id=batch_id)
        batches = []  # type: List[str]
        for r in rows:
            if r["batch_id"] not in batches:
                batches.append(r["batch_id"])
        return ActionResult(Status.SUCCESS, "impact_query",
                            "%d flagged observation(s) on %d batch(es)." % (len(rows), len(batches)),
                            data={"observations": rows, "batches": batches, "window_days": days,
                                  "since": since, "location": location, "kind": kind})

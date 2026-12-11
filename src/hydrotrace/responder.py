from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List

from . import rules
from .tools import ActionResult, Status

TAGS = {
    Status.SUCCESS: "[SUCCESS]",
    Status.SIMULATED: "[SIMULATED]",
    Status.PENDING_APPROVAL: "[PENDING APPROVAL]",
    Status.BLOCKED: "[BLOCKED]",
    Status.FAILED: "[FAILED]",
}

# Read-only lookups don't change anything, so they get no status tag.
QUERY_ACTIONS = {"batch_status", "list_batches", "trace_lineage", "harvest_readiness", "impact_query"}

HELP_TEXT = (
    "I keep the traceability record for the hydroponic crop batches. You can ask me to:\n"
    "  - register a batch:    new lettuce batch from seed lot SL-1001 in Rack A4\n"
    "  - log a reading:       pH 6.8 and EC 1.1 on LET-0001\n"
    "  - report a problem:    spotted aphids on the basil in Rack B1\n"
    "  - check readiness:     is LET-0002 ready to harvest?\n"
    "  - record a harvest:    harvested 4.2 kg from LET-0001\n"
    "  - log a treatment:     sprayed LET-0001 with neem oil, 7 day withholding (blocks harvest until it lapses)\n"
    "  - find excursions:     which batches had readings out of range in the last 10 days?\n"
    "  - trace a harvest:     where did H-LET-0003-01 come from?\n"
    "  - resolve an issue:    resolved the issue on BAS-0001 by replacing the reservoir (asks you to confirm)\n"
    "  - split a batch:       split LET-0001 into Rack B2 and Rack B3\n"
    "  - discard a batch:     discard BAS-0002 because of root rot (asks you to confirm)\n"
    "  - notify / label:      notify the shift lead that ... / print label for H-LET-0001-01\n"
    "Status tags: [SUCCESS] saved, [BLOCKED] a rule stopped it, [FAILED] something broke, "
    "[SIMULATED] not really executed, [PENDING APPROVAL] waiting for your yes/no."
)


def _fmt_value(kind: str, value: Any, unit: str = "") -> str:
    label = {"ph": "pH", "ec": "EC", "temp": "temp", "humidity": "humidity"}.get(kind, kind)
    if value is None:
        return label
    unit = unit or rules.UNITS.get(kind, "")
    return ("%s %g %s" % (label, value, unit)).strip()


def _obs_line(o: Dict[str, Any]) -> str:
    what = _fmt_value(o["kind"], o["value"], o["unit"]) if o["value"] is not None else (o["note"] or o["kind"])
    line = "%s  %s  [%s]" % (o["observed_on"], what, o["severity"])
    if o.get("resolved_on"):
        line += "  resolved %s: %s" % (o["resolved_on"], o["resolution"])
    return line


def _reasons(reasons: List[str]) -> str:
    return "\n".join("  - " + r for r in reasons)


def render(result: ActionResult) -> str:
    renderer = _RENDERERS.get(result.action)
    if result.status in (Status.BLOCKED, Status.FAILED):
        text = "%s %s\n%s" % (TAGS[result.status], result.message, _reasons(result.reasons))
        if result.status == Status.FAILED and not result.data.get("external_done"):
            text += "\nNothing was changed. You can try again once the problem is fixed."
        return text.rstrip()
    body = renderer(result) if renderer else result.message
    if result.action in QUERY_ACTIONS:
        return body
    return "%s %s" % (TAGS[result.status], body)


def _register(r: ActionResult) -> str:
    b = r.data["batch"]
    days = rules.CROP_PROFILES[b["crop"]]["days_to_harvest"]
    earliest = date.fromisoformat(b["sown_on"]) + timedelta(days=days)
    return ("Registered %s: %s%s from seed lot %s at %s, sown %s. Earliest harvest %s."
            % (b["batch_id"], b["crop"], " (%s)" % b["variety"] if b["variety"] else "",
               b["seed_lot"], b["location"], b["sown_on"], earliest.isoformat()))


def _observation(r: ActionResult) -> str:
    d = r.data
    what = _fmt_value(d["kind"], d["value"], d["unit"]) if d["value"] is not None else d["explanation"]
    text = "Logged %s on %s (observation #%d). Severity %s" % (what, d["batch_id"], d["obs_id"], d["severity"])
    text += ": %s." % d["explanation"] if d["value"] is not None else "."
    if d["hold_applied"]:
        text += ("\n%s is now ON HOLD. Harvests are blocked until the issue is resolved."
                 % d["batch_id"])
    return text


def _harvest(r: ActionResult) -> str:
    d = r.data
    return ("Recorded harvest %s: %g kg from %s (seed lot %s) on %s."
            % (d["harvest_id"], d["weight_kg"], d["batch_id"], d["seed_lot"], d["harvested_on"]))


def _readiness(r: ActionResult) -> str:
    d = r.data
    b = d["batch"]
    if d["ready"]:
        return ("%s can be harvested: it is ACTIVE, %d days old (%s needs %s) and has no open issues."
                % (b["batch_id"], d["age_days"], b["crop"], d["min_days"]))
    return "%s is not ready to harvest:\n%s" % (b["batch_id"], _reasons(d["reasons"]))


def _trace(r: ActionResult) -> str:
    d = r.data
    lines = []
    indent = ""
    if d["harvest"]:
        h = d["harvest"]
        lines.append("Harvest %s: %g kg, harvested %s" % (h["harvest_id"], h["weight_kg"], h["harvested_on"]))
        indent = "  "
    for i, b in enumerate(d["chain"]):
        label = "batch" if i == 0 else "split from"
        lines.append("%s└ %s %s: %s %s, %s, %s, sown %s"
                     % (indent, label, b["batch_id"], b["crop"], b["variety"] or "", b["location"],
                        b["status"], b["sown_on"]))
        indent += "  "
    lot = d["seed_lot"]
    if lot:
        lines.append("%s└ seed lot %s: %s, supplier %s, received %s, status %s"
                     % (indent, lot["lot_code"], lot["variety"], lot["supplier"], lot["received_on"],
                        lot["status"]))
    if d["flagged"]:
        lines.append("Flagged observations along this lineage:")
        lines.extend("  - %s %s" % (o["batch_id"], _obs_line(o)) for o in d["flagged"])
    else:
        lines.append("No WARN or CRITICAL observations along this lineage.")
    return "\n".join(lines)


def _status(r: ActionResult) -> str:
    d = r.data
    b = d["batch"]
    lines = ["%s: %s %s, %s, %s, %s, day %d, seed lot %s%s"
             % (b["batch_id"], b["crop"], b["variety"] or "", b["location"], b["system"] or "-",
                b["status"], d["age_days"], b["seed_lot"],
                ", split from %s" % b["parent_batch_id"] if b["parent_batch_id"] else "")]
    heading = "Latest %s readings" % _fmt_value(d["kind"], None) if d["kind"] else "Latest observations"
    if d["observations"]:
        lines.append(heading + ":")
        lines.extend("  - " + _obs_line(o) for o in d["observations"])
    else:
        lines.append(heading + ": none recorded.")
    lines.append("Open critical issues: %s" % (", ".join("#%d %s" % (o["obs_id"], rules.describe_observation(o))
                                                          for o in d["open_issues"]) or "none"))
    if d["harvests"]:
        lines.append("Harvests: " + ", ".join("%s (%g kg)" % (h["harvest_id"], h["weight_kg"])
                                              for h in d["harvests"]))
    if d["children"]:
        lines.append("Split into: " + ", ".join(d["children"]))
    return "\n".join(lines)


def _list(r: ActionResult) -> str:
    rows = r.data["batches"]
    if not rows:
        return "No batches match that."
    return "\n".join("%s  %-10s %-12s %-9s sown %s" % (b["batch_id"], b["crop"], b["location"],
                                                       b["status"], b["sown_on"]) for b in rows)


def _resolve(r: ActionResult) -> str:
    d = r.data
    if r.status == Status.PENDING_APPROVAL:
        return ("Resolving %s will close %s%s. Corrective action on record: \"%s\". Reply 'yes' to "
                "confirm or 'no' to leave it open." % (d["batch_id"], ", ".join(d["issues"]),
                                                       " and lift the hold" if d["held"] else "",
                                                       d["resolution"]))
    text = r.message
    if d["released"]:
        text += " The hold is lifted and %s is ACTIVE again." % d["batch_id"]
    elif d.get("remaining"):
        text += (" %s stays ON HOLD because %s is still open and was not part of this approval."
                 % (d["batch_id"], ", ".join(d["remaining"])))
    return text


def _split(r: ActionResult) -> str:
    d = r.data
    pairs = ", ".join("%s at %s" % (c, loc) for c, loc in zip(d["children"], d["locations"]))
    return ("Split %s into %s. The children keep the parent's seed lot and sowing date, and %s is "
            "now SPLIT." % (d["batch_id"], pairs, d["batch_id"]))


def _discard(r: ActionResult) -> str:
    d = r.data
    if r.status == Status.PENDING_APPROVAL:
        return ("Discarding %s (reason: %s) can't be undone. Reply 'yes' to discard it or 'no' to keep it."
                % (d["batch_id"], d["reason"]))
    return "%s marked DISCARDED. Reason recorded: %s." % (d["batch_id"], d["reason"])


def _treatment(r: ActionResult) -> str:
    d = r.data
    text = "Logged %s on %s (treatment #%d), applied %s." % (d["product"], d["batch_id"], d["treatment_id"],
                                                             d["applied_on"])
    if d["withholding_days"]:
        text += (" Withholding period %d days: harvests of %s are blocked until %s."
                 % (d["withholding_days"], d["batch_id"], d["harvest_from"]))
    else:
        text += " No withholding period was given, so harvests are not blocked by it."
    return text


def _impact(r: ActionResult) -> str:
    d = r.data
    scope = " in %s" % d["location"] if d["location"] else ""
    scope += " for %s" % _fmt_value(d["kind"], None) if d["kind"] else ""
    if not d["observations"]:
        return ("No WARN or CRITICAL observations%s in the last %d days (since %s)."
                % (scope, d["window_days"], d["since"]))
    lines = ["Out-of-range observations%s in the last %d days (since %s):" % (scope, d["window_days"], d["since"])]
    for o in d["observations"]:
        lines.append("  - %s (%s, %s, %s): %s" % (o["batch_id"], o["crop"], o["location"], o["batch_status"],
                                                 _obs_line(o)))
    lines.append("Batches affected: %s." % ", ".join(d["batches"]))
    return "\n".join(lines)


def _notify(r: ActionResult) -> str:
    return '%s Message: "%s"' % (r.message, r.data["message"])


_RENDERERS = {
    "register_batch": _register,
    "log_observation": _observation,
    "record_harvest": _harvest,
    "harvest_readiness": _readiness,
    "trace_lineage": _trace,
    "batch_status": _status,
    "list_batches": _list,
    "resolve_issues": _resolve,
    "split_batch": _split,
    "discard_batch": _discard,
    "notify": _notify,
    "log_treatment": _treatment,
    "impact_query": _impact,
}

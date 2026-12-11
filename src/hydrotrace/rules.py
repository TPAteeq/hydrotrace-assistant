from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

# Approximate nutrient-solution targets taken from general hydroponics references
# (Resh 2012, plus university extension guides). Good enough for the demo; a real
# farm would load its own agronomist-approved profile.
CROP_PROFILES = {
    "lettuce":    {"ph": (5.5, 6.5), "ec": (0.8, 1.2), "temp": (15.0, 24.0), "days_to_harvest": 30},
    "basil":      {"ph": (5.5, 6.5), "ec": (1.0, 1.6), "temp": (18.0, 30.0), "days_to_harvest": 25},
    "spinach":    {"ph": (6.0, 7.0), "ec": (1.8, 2.3), "temp": (10.0, 22.0), "days_to_harvest": 35},
    "strawberry": {"ph": (5.5, 6.2), "ec": (1.0, 1.5), "temp": (15.0, 26.0), "days_to_harvest": 60},
    "tomato":     {"ph": (5.5, 6.5), "ec": (2.0, 3.5), "temp": (18.0, 29.0), "days_to_harvest": 70},
    "kale":       {"ph": (5.5, 6.5), "ec": (1.2, 1.6), "temp": (10.0, 24.0), "days_to_harvest": 40},
}

# Anything this far outside the target band is CRITICAL rather than WARN.
CRITICAL_MARGIN = {"ph": 0.5, "ec": 0.5, "temp": 4.0}

# Plausibility limits. A pH of 25 is a typo, not a reading, so it is rejected outright.
PLAUSIBLE = {"ph": (0.0, 14.0), "ec": (0.0, 10.0), "temp": (-5.0, 50.0), "humidity": (0.0, 100.0)}

UNITS = {"ph": "", "ec": "mS/cm", "temp": "C", "humidity": "%"}

CRITICAL_ISSUES = ["root rot", "pythium", "botrytis", "powdery mildew", "downy mildew",
                   "spider mite", "aphid", "thrips", "whitefly", "whiteflies", "e. coli",
                   "contamination", "mould", "mold", "brown roots", "slimy roots"]
WARN_ISSUES = ["tipburn", "yellowing", "wilting", "fungus gnat", "algae", "leaf spot"]

# A sighting only becomes a clean finding with explicit absence wording right before the
# term ("no aphids", "ruled out root rot") or right after it ("root rot is not present").
# Any other negation ("cannot exclude", "no improvement in") stays a sighting, as does
# hedged wording. For a food-safety hold it is better to check a batch that turns out
# fine than to release one that isn't.
RE_ABSENT_BEFORE = re.compile(
    r"(?:\bno|\bzero|\bwithout|\bfree of|\bfree from|\bruled out|\bnegative for|\bno signs? of|"
    r"\bno evidence of|\bnot seeing|\bnot finding|\bdidn'?t (?:see|find)|\bdid not (?:see|find)|"
    r"\bnever saw|\bnone of the)(?:\s+any)?\s*$")
RE_ABSENT_AFTER = re.compile(r"^\s*(?:is|are|was|were)?\s*(?:not (?:present|found|seen|detected|visible)|"
                             r"absent|gone|negative)\b")
RE_NEGATION = re.compile(r"\b(not|never|cannot|can't|haven't|hasn't|didn't|wasn't|isn't)\b|n't\b")
RE_UNCERTAIN = re.compile(r"\b(cannot|can't|can not|unable|rule out|possible|possibly|maybe|might|may be|"
                          r"suspect\w*|could be|unsure|not sure|probably|likely|looks like|still|"
                          r"persist\w*|spreading|worse)\b")

MAX_HARVEST_KG = 500.0

# A pre-harvest interval longer than this is almost certainly a typo (hours or a date).
MAX_WITHHOLDING_DAYS = 60


def classify_reading(crop: str, kind: str, value: float) -> Tuple[str, str]:
    """Return (severity, explanation) for a numeric reading."""
    low, high = PLAUSIBLE.get(kind, (float("-inf"), float("inf")))
    if not low <= value <= high:
        raise ValueError("%s %s is outside the physically plausible range %s-%s"
                         % (kind, value, low, high))
    profile = CROP_PROFILES.get(crop, {})
    if kind not in profile:
        return "INFO", "no target range on file for %s %s" % (crop, kind)
    lo, hi = profile[kind]
    if lo <= value <= hi:
        return "OK", "within target %s-%s" % (lo, hi)
    distance = lo - value if value < lo else value - hi
    direction = "below" if value < lo else "above"
    severity = "CRITICAL" if distance > CRITICAL_MARGIN.get(kind, 0) else "WARN"
    return severity, "%s target %s-%s by %.2f" % (direction, lo, hi, distance)


def find_issues(text: str) -> Tuple[List[str], List[str]]:
    """Split known pest/disease terms into (reported, ruled_out).

    "no aphids, but some mould" gives (["mould"], ["aphid"]). "cannot exclude root rot",
    "no improvement in root rot" and "possible pythium" are all reported.
    """
    lowered = text.lower()
    reported, ruled_out = [], []  # type: List[str], List[str]
    for term in sorted(CRITICAL_ISSUES + WARN_ISSUES, key=len, reverse=True):
        for m in re.finditer(r"\b%s(?:s|es)?\b" % re.escape(term), lowered):
            before = re.split(r"[.;,!?]|\bbut\b|\band\b", lowered[:m.start()])[-1]
            after = re.split(r"[.;,!?]|\bbut\b|\band\b", lowered[m.end():])[0]
            absent_m = RE_ABSENT_BEFORE.search(before)
            if absent_m and RE_NEGATION.search(before[:absent_m.start()]):
                absent_m = None  # "have not ruled out root rot" is not an all-clear
            absent = bool(absent_m or RE_ABSENT_AFTER.match(after))
            hedged = bool(RE_UNCERTAIN.search(before) or RE_UNCERTAIN.search(after))
            target = ruled_out if absent and not hedged else reported
            if term not in target:
                target.append(term)
    return reported, [t for t in ruled_out if t not in reported]


def classify_issue(issue: str) -> str:
    reported, _ = find_issues(issue)
    if any(t in CRITICAL_ISSUES for t in reported):
        return "CRITICAL"
    if any(t in WARN_ISSUES for t in reported):
        return "WARN"
    return "INFO"


def describe_observation(obs: Dict[str, Any]) -> str:
    if obs.get("value") is not None:
        label = {"ph": "pH", "ec": "EC"}.get(obs["kind"], obs["kind"])
        return ("%s %g %s" % (label, obs["value"], obs.get("unit") or "")).strip()
    return obs.get("note") or obs["kind"]


def withholding_until(treatment: Dict[str, Any]) -> date:
    """First day the batch may be harvested after this treatment."""
    return date.fromisoformat(treatment["applied_on"]) + timedelta(days=int(treatment["withholding_days"] or 0))


def active_withholding(treatments: List[Dict[str, Any]], on: date) -> Optional[Dict[str, Any]]:
    """The treatment whose pre-harvest interval still covers `on`, or None.

    If several overlap, the one that ends last wins, because that is the date that matters.
    """
    active = [t for t in treatments if withholding_until(t) > on]
    if not active:
        return None
    return max(active, key=withholding_until)


def harvest_violations(batch: Optional[Dict[str, Any]], seed_lot: Optional[Dict[str, Any]],
                       open_issues: List[Dict[str, Any]], harvested_on: date,
                       weight_kg: Optional[float], today: date,
                       treatments: Optional[List[Dict[str, Any]]] = None) -> List[str]:
    """Every reason the harvest must not be recorded. An empty list means it may proceed."""
    if batch is None:
        return ["batch does not exist"]
    reasons = []
    held = active_withholding(treatments or [], harvested_on)
    if held is not None:
        reasons.append("%s was applied on %s with a %d-day withholding period; harvest allowed from %s"
                       % (held["product"], held["applied_on"], held["withholding_days"],
                          withholding_until(held).isoformat()))
    if batch["status"] != "ACTIVE":
        reasons.append("batch status is %s, only ACTIVE batches can be harvested" % batch["status"])
    if open_issues:
        listed = ", ".join("#%d %s" % (o["obs_id"], describe_observation(o)) for o in open_issues)
        reasons.append("unresolved critical observation(s): %s" % listed)
    if seed_lot is not None and seed_lot["status"] == "RECALLED":
        reasons.append("seed lot %s has been recalled" % seed_lot["lot_code"])
    sown = date.fromisoformat(batch["sown_on"])
    if harvested_on > today:
        reasons.append("harvest date %s is in the future" % harvested_on.isoformat())
    if harvested_on < sown:
        reasons.append("harvest date is before the sowing date %s" % batch["sown_on"])
    min_days = CROP_PROFILES.get(batch["crop"], {}).get("days_to_harvest")
    age = (harvested_on - sown).days
    if min_days is not None and 0 <= age < min_days:
        reasons.append("batch is %d days old, %s needs at least %d" % (age, batch["crop"], min_days))
    if weight_kg is None or weight_kg <= 0:
        reasons.append("harvest weight must be a positive number")
    elif weight_kg > MAX_HARVEST_KG:
        reasons.append("%.1f kg is above the %.0f kg plausibility limit for one batch"
                       % (weight_kg, MAX_HARVEST_KG))
    return reasons


def split_violations(batch: Optional[Dict[str, Any]], locations: List[str]) -> List[str]:
    if batch is None:
        return ["batch does not exist"]
    reasons = []
    if batch["status"] != "ACTIVE":
        reasons.append("only ACTIVE batches can be split (this one is %s)" % batch["status"])
    if len(locations) < 2:
        reasons.append("a split needs at least two destination locations")
    if len({loc.lower() for loc in locations}) != len(locations):
        reasons.append("destination locations must be different")
    if any(loc.lower() == batch["location"].lower() for loc in locations):
        reasons.append("%s is where %s already is; name only the new locations"
                       % (batch["location"], batch["batch_id"]))
    return reasons

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from ..rules import find_issues

MAX_INPUT_CHARS = 1000

CROP_PREFIX = {"LET": "lettuce", "BAS": "basil", "SPI": "spinach",
               "STR": "strawberry", "TOM": "tomato", "KAL": "kale"}
_PREFIXES = "|".join(CROP_PREFIX)

TYPOS = {
    "letuce": "lettuce", "lettuse": "lettuce", "lettece": "lettuce", "basl": "basil",
    "bazil": "basil", "spinch": "spinach", "harvst": "harvest", "harvset": "harvest",
    "obervation": "observation", "observaton": "observation", "seedlot": "seed lot",
    "resolv": "resolve", "statsu": "status", "staus": "status",
}

# A whole number token only. The look-arounds stop "1.2.3", "1e3" or "x.5" from yielding a
# suffix like "2.3" or "3". ".5" reads as 0.5 and "1,200" as 1200. Anything else numeric
# is ignored, so the assistant asks again instead of storing a wrong value.
_NUM = (r"(?<![\d.,/])(?<!\d[eE])(?<!\d[eE][-+])"
        r"(-?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+))"
        r"(?![.,]?\d|[eE][-+]?\d|\s*/\s*\d)")
_LINK = (r"\s*(?:is|was|of|at|reading|level|now|=|:|spiked to|jumped to|rose to|climbed to|dropped to|fell to|"
         r"went (?:up|down) to|came back at|is now at|now at)?\s*(?:is|was|at|of)?\s*")
_TEMP_UNIT = r"\s*(?:°|deg(?:rees)?\b)?\s*(fahrenheit|celsius|centigrade|[cf](?![a-z]))?"

RE_HARVEST = re.compile(r"\bH-?(%s)-?(\d{1,6})-(\d{1,4})\b" % _PREFIXES, re.I)
RE_BATCH = re.compile(r"\b(%s)[-\s]?(\d{1,6})\b" % _PREFIXES, re.I)
RE_SEED_LOT = re.compile(r"\bSL[-\s]?(\d{3,6})\b", re.I)
RE_CROP = re.compile(r"\b(lettuces?|basils?|spinach|strawberr(?:y|ies)|tomato(?:es)?|kales?)\b", re.I)
RE_CROP_OTHER = re.compile(r"\b(?:batch|tray|crop) of ([a-z]+)\b", re.I)
RE_LOCATION = re.compile(r"\b(rack|zone|bay|row|channel)\s*([a-z]?\d{1,2}[a-z]?|[a-z])\b", re.I)
RE_SYSTEM = re.compile(r"\b(nft|dwc|deep water culture|ebb (?:and|&) flow|drip|aeroponics?)\b", re.I)

RE_PH = re.compile(r"\bph" + _LINK + _NUM, re.I)
RE_EC = re.compile(r"\b(?:ec|conductivity)" + _LINK + _NUM + r"\s*([a-z]+(?:/[a-z]+)?)?", re.I)
RE_EC_UNIT = re.compile(_NUM + r"\s*(ms/cm|ms|us/cm|us|ds/m)\b", re.I)
# Units an EC value may carry. dS/m and mmho/cm equal mS/cm; uS/cm is a thousandth of it.
EC_FACTORS = {"ms": 1.0, "ms/cm": 1.0, "ds/m": 1.0, "mmho": 1.0, "mmho/cm": 1.0,
              "us": 0.001, "us/cm": 0.001}
# Tokens that are clearly a unit we don't support. Ordinary words after the number
# ("EC 1.0 as well") are not units and are ignored.
EC_UNKNOWN_UNITS = {"s", "siemens", "ppm", "ppt", "cf", "tds", "mho", "mhos", "us/m", "ms/m", "s/cm"}
RE_TEMP = re.compile(r"\b(?:water\s+)?temp(?:erature)?" + _LINK + _NUM + _TEMP_UNIT, re.I)
RE_TEMP_UNIT = re.compile(_NUM + r"\s*(?:°\s*([cf])?|deg(?:rees)?\b\s*(fahrenheit|celsius|centigrade|[cf](?![a-z]))?"
                          r"|(fahrenheit|celsius|centigrade)\b)", re.I)
RE_HUMIDITY = re.compile(r"\b(?:humidity|rh)" + _LINK + _NUM + r"\s*%?|" + _NUM + r"\s*%\s*(?:rh|humidity)", re.I)
RE_WEIGHT = re.compile(_NUM + r"\s*(kg|kgs|kilos?|kilograms?|g|grams?|lbs?|pounds?)\b", re.I)
RE_BARE_NUMBER = re.compile(r"^\s*" + _NUM + r"\s*$")

RE_ISO_DATE = re.compile(r"\b(\d{4})-(\d+)-(\d+)\b")
RE_DAYS_AGO = re.compile(r"\b(\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)\s+days?\s+ago\b", re.I)
# Any single date expression; two of them in one message are refused.
RE_DATE_WORDS = re.compile(r"\b(?:\d{4}-\d+-\d+|day before yesterday|day after tomorrow|yesterday|today|"
                           r"tomorrow|tonight|last night|this (?:morning|afternoon|evening)|"
                           r"(?:\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten) days? ago)\b", re.I)
# Time expressions we can't turn into one exact date. They are asked again, never read as today.
RE_VAGUE_TIME = re.compile(
    r"\b(?:last|earlier|previous|past|this|next)\s+(?:week|weekend|month|few days|couple of days)\b"
    r"|\b(?:\d+|a|one|two|three|few|couple of)\s+(?:weeks?|months?)\s+ago\b"
    r"|\b(?:a|a few|few|couple of|several)\s+days?\s+ago\b|\b(?:recently|the other day)\b", re.I)
_MONTHS = r"(?:jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
RE_OTHER_DATE = re.compile(
    r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"
    r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:%s|may)\b" % _MONTHS +
    r"|\b%s\.?\s+\d{1,2}(?:st|nd|rd|th)?\b" % _MONTHS +
    r"|\bmay\s+\d{1,2}(?:st|nd|rd|th)?\b(?!\s*(?:kg|kgs|g|grams?|kilos?|lbs?|%))"
    r"|\b(?:(?:on|last|next|this)\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|\b(?:on|last|next|this)\s+(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\b\.?"
    r"|\b(?:on\s+)?the\s+\d{1,2}(?:st|nd|rd|th)\b", re.I)

RE_KIND_WORD = re.compile(r"\b(ph|ec|conductivity|temp(?:erature)?|humidity)\b", re.I)
RE_REFERENCE = re.compile(r"\b(it|its|it's|this batch|that batch|same batch|this one|that one|"
                          r"this harvest|that harvest)\b", re.I)
RE_YES = re.compile(r"^\s*(yes|y|yeah|yep|confirm(?:ed)?|go ahead|do it|approve[d]?|ok(?:ay)?|sure)"
                    r"\b[\s.!]*(?:please)?[\s.!]*$", re.I)
RE_NO = re.compile(r"^\s*(no|n|nope|cancel|stop|abort|don'?t|do not|never ?mind|forget it)\b", re.I)

_ORDINAL_WORDS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth",
                  "ninth", "tenth"]
_NUMBER_WORDS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
_SUFFIXED = ["1st", "2nd", "3rd"] + ["%dth" % n for n in range(4, 11)]
ORDINALS = {}  # type: Dict[str, int]
for _i in range(10):
    for _word in (_ORDINAL_WORDS[_i], _NUMBER_WORDS[_i], _SUFFIXED[_i]):
        ORDINALS[_word] = _i
RE_ORDINAL = re.compile(r"^\s*(?:the\s+|number\s+|option\s+|no\.?\s*|#)?(\w+)(?:\s+one)?\s*[.!]?\s*$", re.I)

# "to" only counts when a location follows it, so "I want to split ..." is not a direction.
RE_DIRECTION = re.compile(r"\b(?:into|onto|across|between)\b|\bto\b(?=\s+(?:rack|zone|bay|row|channel)\b)", re.I)
SOURCE_WORDS = {"in", "at", "from"}

# Treatments. The product is only read when an application verb is present, so a corrective
# action like "treated the aphids with neem oil" (a resolution) does not become a treatment.
RE_TREAT_VERB = re.compile(r"\b(applied|appl(?:y|ying)|spray(?:ed|ing)?|dos(?:ed|e|ing)|drench(?:ed|ing)?|fogged|fumigated)\b", re.I)
# Things "applied" can take that are not products.
_NOT_PRODUCTS = {"fix", "fixes", "label", "labels", "rule", "rules", "hold", "change", "changes", "update",
                 "patch", "it", "them", "this", "that", "pressure", "treatment", "same"}
RE_PRODUCT_WITH = re.compile(r"\bwith\s+(?:(?:a|an|the|some)\s+)?([a-z][a-z0-9 .\-/%]*?)"
                             r"(?=\s*(?:,|;|\.|$|\b(?:on|to|for|at|today|yesterday|this|last|and|withholding|phi)\b|\d))", re.I)
RE_PRODUCT_VERB = re.compile(r"\b(?:applied|appl(?:y|ying)|spray(?:ed|ing)?|dos(?:ed|e|ing)|drench(?:ed|ing)?|fogged|fumigated)\s+(?:(?:a|an|the|some)\s+)?"
                             r"([a-z][a-z0-9 .\-/%]*?)\s+(?:on|to|over|onto)\b", re.I)
RE_WITHHOLDING = re.compile(r"\b(\d{1,2})[- ]?days?\s+(?:withholding|phi|pre-?harvest(?: interval)?|hold)\b"
                            r"|\b(?:withholding|phi|pre-?harvest interval)\s*(?:period|interval)?\s*(?:of|is|:|=)?\s*(\d{1,2})\s*days?\b", re.I)
# "in the last 10 days", "past two weeks", "this week": a look-back window for the impact query.
RE_WINDOW = re.compile(r"\b(?:last|past|previous|this|within)\s+(?:the\s+)?(\d{1,3}|a|one|two|three|four|five|six|seven|"
                       r"eight|nine|ten|couple of|few)?\s*(days?|weeks?|fortnight|month)\b", re.I)
_WINDOW_WORDS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                 "eight": 8, "nine": 9, "ten": 10, "couple of": 2, "few": 3}

STATUS_WORDS = {"on hold": "ON_HOLD", "held": "ON_HOLD", "active": "ACTIVE", "closed": "CLOSED",
                "harvested": "CLOSED", "discarded": "DISCARDED", "split": "SPLIT"}


class UnitError(ValueError):
    pass


def _num(token: str) -> float:
    return float(token.replace(",", ""))


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    # NFKC turns the micro sign into Greek mu, so fold both to "u" before unit parsing.
    text = text.replace("\u03bc", "u").replace("\u00b5", "u")
    # NFKC turns "½" into "1\u20442" (fraction slash). Make it a plain slash so the number
    # pattern sees a fraction and refuses it, instead of reading the "2".
    text = text.replace("\u2044", "/")
    text = text.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[‐-―]", "-", text)
    text = "".join(ch for ch in text if ch.isprintable() or ch == " ")
    text = re.sub(r"\s+", " ", text).strip()
    for wrong, right in TYPOS.items():
        text = re.sub(r"\b%s\b" % wrong, right, text, flags=re.I)
    return text


def _canonical_crop(word: str) -> str:
    w = word.lower()
    for crop in ("lettuce", "basil", "spinach", "kale"):
        if w.startswith(crop):
            return crop
    if w.startswith("strawberr"):
        return "strawberry"
    if w.startswith("tomato"):
        return "tomato"
    return w


def resolve_date(text: str, today: date) -> Tuple[Optional[str], Optional[str]]:
    """Return (iso_date, problem). A date the user wrote but we can't read is a problem, never 'today'."""
    m = RE_ISO_DATE.search(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(), None
        except ValueError:
            return None, m.group(0)
    m = RE_OTHER_DATE.search(text)
    if m:
        return None, m.group(0)
    # Longest phrases first, so "the day before yesterday" is not read as "yesterday".
    if re.search(r"\bday before yesterday\b", text, re.I):
        return (today - timedelta(days=2)).isoformat(), None
    if re.search(r"\bday after tomorrow\b", text, re.I):
        return (today + timedelta(days=2)).isoformat(), None
    m = RE_DAYS_AGO.search(text)
    if m:
        token = m.group(1).lower()
        days = int(token) if token.isdigit() else _NUMBER_WORDS.index(token) + 1
        return (today - timedelta(days=days)).isoformat(), None
    m = RE_VAGUE_TIME.search(text)
    if m:
        return None, m.group(0)
    if re.search(r"\byesterday\b|\blast night\b", text, re.I):
        return (today - timedelta(days=1)).isoformat(), None
    if re.search(r"\btomorrow\b", text, re.I):
        return (today + timedelta(days=1)).isoformat(), None
    if re.search(r"\btoday\b|\bthis (?:morning|afternoon|evening)\b|\btonight\b", text, re.I):
        return today.isoformat(), None
    return None, None


def _temperature(text: str) -> Optional[float]:
    m = RE_TEMP.search(text)
    if m:
        value, unit = _num(m.group(1)), (m.group(2) or "c").lower()
    else:
        m = RE_TEMP_UNIT.search(text)
        if not m:
            return None
        value, unit = _num(m.group(1)), (m.group(2) or m.group(3) or m.group(4) or "c").lower()
    if unit.startswith("f"):
        value = round((value - 32) * 5 / 9, 1)
    return value


RE_RANGE_AFTER = re.compile(r"^\s*(?:-|to|or|and)\s*-?\.?\d", re.I)


def extract_readings(text: str) -> List[Tuple[str, float]]:
    """Readings found in the text. A range ("pH 6.2 to 7.4") is refused, not reduced to one end."""
    for pattern in (RE_PH, RE_EC, RE_TEMP, RE_HUMIDITY):
        for m in pattern.finditer(text):
            if RE_RANGE_AFTER.match(text[m.end(1) if m.lastindex else m.end():]):
                raise UnitError("a range ('%s'). Please give one exact reading"
                                % text[m.start():m.end() + 8].strip())
    for kind, pattern in (("pH", RE_PH), ("EC", RE_EC), ("temperature", RE_TEMP), ("humidity", RE_HUMIDITY)):
        values = {m.group(1) or (m.group(m.lastindex) if m.lastindex else "") for m in pattern.finditer(text)}
        values.discard(None)
        if len(values) > 1:
            raise UnitError("two different %s values (%s). Please send the one correct reading"
                            % (kind, " and ".join(sorted(values))))
    readings = []  # type: List[Tuple[str, float]]
    m = RE_PH.search(text)
    if m:
        readings.append(("ph", _num(m.group(1))))
    m = RE_EC.search(text) or RE_EC_UNIT.search(text)
    if m:
        value, unit = _num(m.group(1)), (m.group(2) or "").lower()
        if unit and unit not in EC_FACTORS and ("/" in unit or unit in EC_UNKNOWN_UNITS):
            # An explicit unit we don't know (S/m, ppm, CF) is never silently read as mS/cm.
            raise UnitError("the EC unit '%s'. Please give EC in mS/cm or uS/cm (dS/m also works)" % m.group(2))
        readings.append(("ec", round(value * EC_FACTORS.get(unit, 1.0), 3)))
    temp = _temperature(text)
    if temp is not None:
        readings.append(("temp", temp))
    m = RE_HUMIDITY.search(text)
    if m:
        readings.append(("humidity", _num(m.group(1) or m.group(2))))
    return readings


def _weight_kg(text: str) -> Optional[float]:
    m = RE_WEIGHT.search(text)
    if not m:
        return None
    value, unit = _num(m.group(1)), m.group(2).lower()
    if unit.startswith("g"):
        value /= 1000.0
    elif unit.startswith(("lb", "pound")):
        value *= 0.4536
    return round(value, 3)


def _tail_after(text: str, pattern: str) -> Optional[str]:
    m = re.search(pattern, text, re.I)
    if m:
        tail = m.group(1).strip(" .,:;-")
        return tail or None
    return None


def extract_entities(text: str, today: date) -> Dict[str, Any]:
    """Pull every slot we can recognise out of one utterance. Missing slots are simply absent."""
    slots = {}  # type: Dict[str, Any]
    work = text

    harvests = list(RE_HARVEST.finditer(work))
    if harvests:
        h = harvests[0]
        slots["harvest_id"] = "H-%s-%04d-%02d" % (h.group(1).upper(), int(h.group(2)), int(h.group(3)))
        for h in reversed(harvests):
            work = work[:h.start()] + " " + work[h.end():]

    batch_ids = []  # type: List[str]
    for m in RE_BATCH.finditer(work):
        bid = "%s-%04d" % (m.group(1).upper(), int(m.group(2)))
        if bid not in batch_ids:
            batch_ids.append(bid)
    if batch_ids:
        slots["batch_id"] = batch_ids[0]
        if len(batch_ids) > 1:
            slots["batch_ids"] = batch_ids

    m = RE_SEED_LOT.search(work)
    if m:
        slots["seed_lot"] = "SL-%s" % m.group(1)

    m = RE_CROP.search(work)
    if m:
        slots["crop"] = _canonical_crop(m.group(1))
    else:
        m = RE_CROP_OTHER.search(work)
        if m and m.group(1).lower() not in ("the", "a", "an", "it"):
            slots["crop"] = m.group(1).lower()

    found = []  # type: List[Tuple[int, str]]
    for m in RE_LOCATION.finditer(work):
        loc = "%s %s" % (m.group(1).title(), m.group(2).upper())
        if loc not in [f[1] for f in found]:
            found.append((m.start(), loc))
    if found:
        slots["location"] = found[0][1]
        slots["locations"] = [loc for _, loc in found]
        # For splits: "LET-0005 in Rack A5 into Rack E1 and Rack E2". A location after a
        # direction word is a destination. Before it, or right after in/at/from, it is the source.
        direction = RE_DIRECTION.search(work)
        sources, destinations = [], []  # type: List[str], List[str]
        for pos, loc in found:
            previous = re.findall(r"[a-z]+", work[:pos].lower())[-1:]
            if previous and previous[0] in SOURCE_WORDS:
                # "from Rack A5" / "in Rack A5" always describes the source, wherever it appears.
                sources.append(loc)
                if previous[0] == "from":
                    slots.setdefault("from_location", loc)
            elif direction is not None and pos < direction.start():
                sources.append(loc)
            else:
                destinations.append(loc)
        if destinations:
            slots["destinations"] = destinations
        if sources:
            slots["source_location"] = sources[0]
        if direction is not None:
            slots["direction_given"] = True

    m = RE_SYSTEM.search(work)
    if m:
        system = m.group(1).lower()
        slots["system"] = {"deep water culture": "DWC", "nft": "NFT", "dwc": "DWC"}.get(
            system, system.replace("&", "and"))

    try:
        readings = extract_readings(work)
    except UnitError as exc:
        readings = []
        slots["reading_error"] = str(exc)
    if readings:
        slots["readings"] = readings

    reported, ruled_out = find_issues(work)
    if reported:
        slots["issue"] = ", ".join(reported)
    if ruled_out:
        slots["clear_note"] = "checked, no %s found" % " or ".join(ruled_out)

    weight_match = RE_WEIGHT.search(work)
    ranged = weight_match is not None and re.search(r"\d\s*(?:-|to|or|and)\s*$", work[:weight_match.start()])
    if len(RE_WEIGHT.findall(work)) > 1 or ranged:
        # "2 kg 500 g" or "2 kg and 3 kg": ask for one total rather than guess.
        slots["weight_note"] = "several"
    else:
        weight = _weight_kg(work)
        if weight is not None:
            slots["weight_kg"] = weight
    m = RE_BARE_NUMBER.match(work)
    if m:
        slots["bare_number"] = _num(m.group(1))

    if len(RE_DATE_WORDS.findall(work)) + len(RE_OTHER_DATE.findall(work)) + len(RE_VAGUE_TIME.findall(work)) > 1:
        slots["multi_date"] = True
    when, problem = resolve_date(work, today)
    if when:
        slots["date"] = when
    if problem:
        slots["date_error"] = problem

    kinds = [k.lower() for k in RE_KIND_WORD.findall(work)]
    if kinds:
        kind = kinds[0]
        slots["query_kind"] = {"conductivity": "ec", "temperature": "temp"}.get(kind, kind)

    if RE_REFERENCE.search(work):
        slots["reference"] = True

    lowered = work.lower()
    statuses = [v for k, v in STATUS_WORDS.items() if re.search(r"\b%s\b" % k, lowered)]
    if statuses:
        slots["statuses"] = sorted(set(statuses))

    m = RE_ORDINAL.match(work)
    if m:
        token = m.group(1).lower()
        if token in ORDINALS:
            slots["ordinal"] = ORDINALS[token]
        elif token.isdigit() and 0 < int(token) <= 50:
            slots["ordinal"] = int(token) - 1

    m = RE_WITHHOLDING.search(work)
    if m:
        slots["withholding_days"] = int(m.group(1) or m.group(2))
    if RE_TREAT_VERB.search(work) or m:
        pm = RE_PRODUCT_VERB.search(work) or RE_PRODUCT_WITH.search(work)
        if pm:
            product = pm.group(1).strip(" .,;-")
            if product and product.lower() not in _NOT_PRODUCTS:
                slots["product"] = product
    m = RE_WINDOW.search(work)
    if m:
        count, unit = (m.group(1) or "").lower(), m.group(2).lower()
        n = int(count) if count.isdigit() else _WINDOW_WORDS.get(count, 1)
        if unit.startswith("week"):
            n *= 7
        elif unit == "fortnight":
            n = 14
        elif unit == "month":
            n *= 30
        slots["window_days"] = max(1, min(n, 365))

    reason = _tail_after(work, r"\b(?:because(?: of)?|due to|reason(?: is)?:?|since)\s+(.+)$")
    if reason:
        slots["reason"] = reason
    resolution = _tail_after(work, r"\b(?:by|after|with|resolution:?)\s+(.+)$")
    if resolution:
        slots["resolution"] = resolution
    message = _tail_after(work, r"\b(?:that|saying|message:?|:)\s+(.+)$")
    if message:
        slots["message"] = message
    recipient = _tail_after(work, r"\b(?:notify|alert|ping|tell|message)\s+(?:the\s+)?"
                                  r"((?:shift lead|grower|supervisor|manager|qa|quality team|team)\b)")
    if recipient:
        slots["recipient"] = recipient
    return slots

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Pattern, Tuple

from .preprocess import RE_NO, RE_YES, extract_entities, normalize

INTENTS = [
    "greet", "help", "confirm", "deny", "register_batch", "log_observation", "record_harvest",
    "harvest_readiness", "trace_lineage", "batch_status", "list_batches", "resolve_issue",
    "split_batch", "discard_batch", "notify", "print_label", "log_treatment", "impact_query", "unknown",
]


@dataclass
class ParseResult:
    intent: str
    slots: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    source: str = "rule"
    text: str = ""
    # True when an intent keyword matched, i.e. the user phrased a command. Entity-only
    # guesses ("LET-0002" on its own) stay False so they can't hijack a half-finished request.
    explicit: bool = False
    keyword_at: int = -1


def _rx(pattern: str) -> Pattern:
    return re.compile(pattern, re.I)


# Checked top to bottom; the first match wins. Specific actions sit above
# broad ones so "trace harvest H-..." is not read as a new harvest.
INTENT_PATTERNS = [
    ("greet", _rx(r"^\s*(hi|hello|hey|good (morning|afternoon|evening))\b[\s!.]*$")),
    ("help", _rx(r"\b(help|what can you do|how do i|commands)\b")),
    ("print_label", _rx(r"\bprint\b.*\blabels?\b|\blabels?\b.*\bprint")),
    ("notify", _rx(r"\b(notify|alert|ping|let .* know|tell the|send (a )?message)\b")),
    ("discard_batch", _rx(r"\b(discard|dump|destroy|write[- ]off|throw (it )?(away|out)|bin it)\b")),
    ("split_batch", _rx(r"\b(split|divide|transplant)\b")),
    ("resolve_issue", _rx(r"\b(resolve[ds]?|fixed|cleared|treated|lift (the )?hold|release (the )?hold|issue is gone)\b")),
    ("log_treatment", _rx(r"\b(applied|spray(?:ed|ing)?|dos(?:ed|ing)|drench(?:ed|ing)?|fogged|fumigated|withholding|"
                          r"pre-?harvest interval|phi)\b")),
    ("impact_query", _rx(r"\b(out of range|out-of-range|excursions?|went out|spiked|spikes?|dropped|drops?|"
                         r"affected|exposed|anomal\w*|flagged|off target|out of spec)\b")),
    ("trace_lineage", _rx(r"\b(trace|lineage|traceability|origin|come from|came from|where did|"
                          r"which seed|provenance|genealogy|parent batch)\b")),
    ("harvest_readiness", _rx(r"\b(ready (to|for) (harvest|cut)|can (i|we) harvest|"
                              r"okay to harvest|ok to harvest|harvestable)\b")),
    ("register_batch", _rx(r"\b(new (\w+ )?batch|register|start(ed|ing)? (a )?(new )?batch|"
                           r"seeded|sow(ed|n|ing)?|plant(ed|ing)? (a |some )?(new )?)\b")),
    ("record_harvest", _rx(r"\b(harvest(ed|ing)?|picked|reaped|cut \d)\b")),
    ("list_batches", _rx(r"\b(list|show (me )?all|which batches|what batches|all batches|"
                         r"any batches|batches (are|on|in))\b")),
    ("log_observation", _rx(r"\b(log|record|observed|noticed|measured|spotted|found|seeing|see)\b")),
    ("batch_status", _rx(r"\b(status|how is|how's|show|history|readings?|what about|details|"
                         r"check|latest|last|info)\b")),
]  # type: List[Tuple[str, Pattern]]


# The action verbs the intent patterns accept, so "do not divide ..." and "I have not cleared
# ..." are caught. Vaguer verbs (start, seed, tell) are left out because "I don't know the
# seed lot" is an answer, not a refusal.
RE_NEGATED_ACTION = _rx(r"\b(?:do not|don'?t|never|no need to|stop|shouldn'?t|must not|mustn'?t|"
                        r"have not|haven'?t|has not|hasn'?t|did not|didn'?t|not yet|cannot|can'?t)\b"
                        r"(?:\s+\w+){0,3}?\s+"
                        r"(split|divide|transplant|discard|dump|destroy|throw|bin|delete|write[- ]?off|"
                        r"harvest|pick|reap|record|log|register|sow|plant|"
                        r"resolve|clear|fix|treat|lift|release|notify|alert|ping|print)\w*\b")


# Verbs that only ever describe applying a product, unlike "applied" (a fix, a label, a rule).
RE_TREATMENT_VERB = _rx(r"\b(spray(?:ed|ing)?|dos(?:ed|ing)|drench(?:ed|ing)?|fogged|fumigated)\b")


class RuleParser:
    """Deterministic intent and slot parser. It always works offline and is the LLM fallback."""

    name = "rule"

    def parse(self, text: str, today: date) -> ParseResult:
        clean = normalize(text)
        if not clean:
            return ParseResult("unknown", {}, 0.0, self.name, clean)
        slots = extract_entities(clean, today)

        if RE_YES.match(clean):
            return ParseResult("confirm", slots, 0.95, self.name, clean, True, 0)
        if RE_NO.match(clean):
            return ParseResult("deny", slots, 0.95, self.name, clean, True, 0)
        if RE_NEGATED_ACTION.search(clean):
            slots["negated"] = True
            return ParseResult("deny", slots, 0.95, self.name, clean, True, 0)

        observed = (slots.get("readings") or slots.get("issue") or slots.get("clear_note")
                    or slots.get("reading_error"))
        for intent, pattern in INTENT_PATTERNS:
            m = pattern.search(clean)
            if m:
                if intent == "log_observation" and not observed:
                    continue
                if intent == "resolve_issue" and "withholding_days" in slots:
                    continue  # "treated LET-0005 with neem oil, 7 day withholding" is a treatment record
                if intent == "log_treatment" and not (slots.get("product") or "withholding_days" in slots
                                                      or RE_TREATMENT_VERB.search(clean)):
                    continue  # "applied the fix" alone is not a treatment record; "dosed it" is
                if intent == "impact_query" and observed:
                    continue  # "pH spiked to 7.4 on LET-0001" carries a reading: it is a log
                if intent == "record_harvest" and "harvest_id" in slots and "weight_kg" not in slots:
                    return ParseResult("trace_lineage", slots, 0.7, self.name, clean)
                return ParseResult(intent, slots, 0.9, self.name, clean, True, m.start())

        # No keyword matched, so fall back on what the entities imply.
        if observed:
            return ParseResult("log_observation", slots, 0.7, self.name, clean)
        if "harvest_id" in slots:
            return ParseResult("trace_lineage", slots, 0.6, self.name, clean)
        if "batch_id" in slots or "query_kind" in slots:
            return ParseResult("batch_status", slots, 0.6, self.name, clean)
        return ParseResult("unknown", slots, 0.2, self.name, clean)

from __future__ import annotations

import difflib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from . import responder, rules
from .nlu.preprocess import MAX_INPUT_CHARS, RE_WITHHOLDING, RE_YES
from .nlu.rule_parser import ParseResult
from .repository import Repository
from .tools import ActionResult, Coordinator, Status

REQUIRED = {
    "register_batch": ["crop", "seed_lot", "location"],
    "log_observation": ["batch_id", "measurement"],
    "record_harvest": ["batch_id", "weight_kg"],
    "harvest_readiness": ["batch_id"],
    "trace_lineage": ["target"],
    "batch_status": ["batch_id"],
    "resolve_issue": ["batch_id", "resolution"],
    "split_batch": ["batch_id", "locations"],
    "discard_batch": ["batch_id", "reason"],
    "notify": ["message"],
    "print_label": ["harvest_id"],
    "log_treatment": ["batch_id", "product"],
    "impact_query": [],
}

QUESTIONS = {
    "crop": "Which crop is it? I have profiles for basil, kale, lettuce, spinach, strawberry and tomato.",
    "seed_lot": "Which seed lot did the seed come from? (for example SL-1001)",
    "location": "Where is the batch growing? Give a rack or zone, like Rack A4.",
    "batch_id": "Which batch is this for? A batch ID like LET-0001 is easiest.",
    "measurement": "What did you observe? Give a reading such as pH 6.1 or EC 1.2, or describe the problem.",
    "weight_kg": "How much was harvested? Give the weight in kg or g.",
    "target": "Which harvest or batch should I trace? For example H-LET-0004-01 or LET-0001.",
    "resolution": "What corrective action was taken? I'll store it with the resolved observation.",
    "locations": "Where should the new batches go? Name at least two locations, e.g. Rack B2 and Rack B3.",
    "reason": "Why is it being discarded? The reason goes into the audit trail.",
    "message": "What should the notification say?",
    "harvest_id": "Which harvest is this for? For example H-LET-0004-01.",
    "date": "Which date? Please use YYYY-MM-DD, or say today, yesterday or 'N days ago'.",
    "product": "Which product was applied? Add the withholding period if it has one, e.g. 'neem oil, 7 day withholding'.",
}

# When we ask for one of these, the user's whole reply is the answer.
FREE_TEXT_SLOTS = {"resolution", "reason", "message"}

# Batch-level writes that are hard to undo never reuse the remembered batch silently.
NO_IMPLICIT_BATCH = {"discard_batch", "split_batch"}

# Intents whose date matters. Elsewhere an unreadable date is simply ignored.
DATED_INTENTS = {"register_batch", "log_observation", "record_harvest", "log_treatment"}

# Parser bookkeeping that should never be copied into a frame.
TRANSIENT_SLOTS = {"reference", "ordinal", "bare_number", "batch_ids", "negated", "direction_given",
                   "destinations", "source_location"}

ACTIVE_LIKE = ["ACTIVE", "ON_HOLD"]

# Slots that only make sense for certain intents. If a reply to "which batch?" carries a
# pH reading, the user has moved on to logging, whatever else the reply contains.
PAYLOAD_INTENTS = {
    "readings": {"log_observation"},
    "issue": {"log_observation"},
    "clear_note": {"log_observation"},
    "weight_kg": {"record_harvest"},
    "harvest_id": {"trace_lineage", "print_label"},
    "seed_lot": {"register_batch"},
    "product": {"log_treatment"},
    "withholding_days": {"log_treatment"},
    "window_days": {"impact_query"},
}

RE_REQUEST_LIKE = re.compile(r"^\s*(could|can|would|will|please|show|what|what's|how|how's|where|which|"
                             r"who|when|is|are|do|does|tell me|give me|list)\b|\?\s*$", re.I)
RE_CORRECTION = re.compile(r"\b(instead|actually|rather|change|not)\b", re.I)
# "Could you use LET-0001 please?" answers "which batch?"; "How is LET-0001 doing?" does not.
RE_ANSWER_MARKER = re.compile(r"\b(use|go with|pick|choose|select|it's|it is|that's|that is|the one)\b", re.I)
# Words that describe a corrective action, so "measured pH 6.1 and replaced the reservoir"
# is still an answer to "what corrective action was taken?".
RE_CORRECTIVE = re.compile(r"\b(replac|chang|flush|treat|spray|remov|clean|adjust|add|trimm?|appl|dos|"
                           r"swap|steril|disinfect|drain|refill|cut out|isolat|fix|repair|rins|saniti|"
                           r"prun|lower|rais|topp?ed up|bleach|peroxide|quarantin|pull|mov|reset|"
                           r"calibrat|recalibrat|repot|aerat|cool|heat)\w*", re.I)
# Completed corrective action: a corrective verb in the past tense (or a fixed phrase).
RE_CORRECTIVE_DONE = re.compile(r"\b(?:replac|chang|flush|treat|spray|remov|clean|adjust|add|trimm|appl|dos|"
                                r"swapp|steriliz|sterilis|disinfect|drain|refill|isolat|fix|repair|rins|"
                                r"sanitiz|sanitis|prun|lower|rais|bleach|quarantin|pull|mov|reset|calibrat|"
                                r"recalibrat|repott|aerat|cool|heat)\w*ed\b|\b(?:cut out|topped up|"
                                r"done|completed)\b", re.I)
# "resolved it by replacing the reservoir": past-tense main verb plus a corrective action.
RE_RESOLVED_PAST = re.compile(r"\b(resolved|fixed|cleared|treated|sorted)\b", re.I)
# An outcome that says the problem has not gone away, whatever it is called.
RE_ONGOING = re.compile(r"\b(still|again|continu\w*|persist\w*|worse\w*|worsen\w*|recurr\w*|came back|"
                        r"is back|not gone|no better|no improvement|remains?|spread\w*|fail\w*|"
                        r"unsuccessful|no effect|didn't work|did not work|not work\w*|dying|died|dead|wilt\w*|"
                        r"rotting|sick|infected|declin\w*|not improving|getting worse|losing)\b", re.I)
RE_STILL_THERE = re.compile(r"\b(present|still|remains?|again|back|spread\w*|visible|seen|persist\w*|"
                            r"continu\w*|worse\w*|worsen\w*|recurr\w*|return\w*|no better|not gone)\b", re.I)
RE_NON_ANSWER = re.compile(r"^\s*(not sure|no idea|idk|dunno|don'?t know|unknown|nothing|none|no|n/?a|"
                           r"\?+|nah|whatever)\W*$", re.I)

RE_UNSURE = re.compile(r"\b(not sure|unsure|whether|maybe|might|probably|perhaps|think|guess)\b|"
                       r"\bor\b", re.I)

# Write intents, split by what a write means. An event intent records something that
# physically happened, so a plan or a future tense means there is nothing to record yet.
# An action intent asks the assistant to do something, so "I want to split ..." is fine.
EVENT_INTENTS = {"register_batch", "log_observation", "record_harvest", "log_treatment"}
ACTION_INTENTS = {"resolve_issue", "split_batch", "discard_batch", "notify", "print_label"}
WRITE_INTENTS = EVENT_INTENTS | ACTION_INTENTS
RE_STATE_QUESTION = re.compile(r"^\s*(?:please\s+)?(have|has|had|was|were|did|is|are|does|do|check|verify|confirm|see if|"
                               r"find out|look up|tell me|show me|let me know)\b|\bwhether\b", re.I)
RE_ACTION_REQUEST = re.compile(
    r"^\s*(?:(?:can|could|would|will) (?:you|we) (?:please )?|please )"
    r"(?:record|log|register|add|save|enter|mark|note|split|divide|discard|resolve|print|notify|"
    r"alert|use|go with|pick|choose|select|start|create)\b", re.I)
# Plans for system actions ("we will split ... tomorrow"). "I want to split" stays a request.
RE_FUTURE = re.compile(r"\b(will|going to|gonna|plan(?:ning|s)? to|intend(?:s|ing)? to|about to|tomorrow|"
                       r"later|next week|soon|may|maybe|perhaps|possibly|consider\w*|thinking (?:about|of)|"
                       r"yet to|not yet|could|might|should|if|unless|unable to|couldn't|could not|"
                       r"failed to|wasn't able|were not able|weren't able)\b|'ll\b", re.I)
RE_POLITE_PREFIX = re.compile(r"^\s*(?:(?:can|could|would|will) (?:you|we) (?:please )?|please )", re.I)
# "I need to check that ...", "verify whether ...": a request to look something up.
RE_VERIFY = re.compile(r"\b(?:check|verify|confirm|find out|see|look up)\s+(?:that|if|whether)\b", re.I)
RE_NOT_YET = re.compile(r"\b(will|going to|gonna|plan(?:ning|s)? to|intend(?:s|ing)? to|about to|want to|"
                        r"wanna|would like to|should|could|might|may|maybe|perhaps|possibly|if|tomorrow|later|"
                        r"next week|soon|yet to|not yet|consider\w*|thinking (?:about|of)|unable to|couldn't|could not|"
                        r"failed to|wasn't able|were not able|weren't able|didn't get to|needs?|needed to|has to|"
                        r"have to|must|ought to|to be \w+ed)\b|'ll\b",
                        re.I)

APPROVAL_VERBS = {"discard_batch": "discard", "resolve_issues": "resolve the issues on"}


@dataclass
class DialogueState:
    session_id: str
    current_batch: Optional[str] = None
    last_harvest: Optional[str] = None
    frame: Optional[Dict[str, Any]] = None
    choices: List[str] = field(default_factory=list)
    pending_approval: Optional[Dict[str, Any]] = None
    turns: int = 0
    history: List[Dict[str, str]] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> "DialogueState":
        return cls(**json.loads(raw))


@dataclass
class Reply:
    text: str
    intent: str
    results: List[ActionResult] = field(default_factory=list)
    asked: Optional[str] = None
    source: str = "rule"

    @property
    def statuses(self) -> List[str]:
        return [r.status.value for r in self.results]


class DialogueManager:
    """Owns the conversation: slot filling, context carry-over, disambiguation and approvals.

    It never touches SQL and never decides business rules. It works out what the user wants,
    asks for whatever is missing, and passes complete requests to the Coordinator.
    """

    def __init__(self, repo: Repository, tools: Coordinator, parser: Any,
                 today_fn: Optional[Callable] = None):
        self.repo = repo
        self.tools = tools
        self.parser = parser
        self.today = today_fn or tools.today

    # session persistence

    def load_state(self, session_id: str) -> DialogueState:
        raw = self.repo.load_session(session_id)
        if raw:
            try:
                return DialogueState.from_json(raw)
            except (ValueError, TypeError):
                pass
        return DialogueState(session_id=session_id)

    def save_state(self, state: DialogueState) -> None:
        self.repo.save_session(state.session_id, state.to_json())

    def reset(self, session_id: str) -> None:
        self.save_state(DialogueState(session_id=session_id))

    # main entry point

    def handle(self, session_id: str, text: str) -> Reply:
        """One turn. The business writes and the saved dialogue state commit together or not at all."""
        with self.repo.transaction():
            state = self.load_state(session_id)
            self.tools.session_id = session_id
            reply = self._handle(state, text or "")
            state.turns += 1
            state.history = (state.history + [{"user": text, "bot": reply.text,
                                               "intent": reply.intent}])[-10:]
            self.save_state(state)
        return reply

    def _handle(self, state: DialogueState, text: str) -> Reply:
        if not text.strip():
            return Reply("I didn't get any text. Type 'help' to see what I can do.", "empty")
        if len(text) > MAX_INPUT_CHARS:
            return Reply("That message is %d characters long. Please keep it under %d and send one "
                         "request at a time." % (len(text), MAX_INPUT_CHARS), "too_long")

        parsed = self.parser.parse(text, self.today())
        notes = []  # type: List[str]

        if state.pending_approval:
            if parsed.intent == "confirm":
                return self._approve(state, parsed)
            pending = state.pending_approval
            verb = APPROVAL_VERBS.get(pending["action"], pending["action"])
            state.pending_approval = None
            if parsed.intent == "deny":
                return Reply("Okay, I did not %s %s. Nothing changed." % (verb, pending["batch_id"]),
                             "deny", source=parsed.source)
            notes.append("(The request to %s %s was cancelled because you moved on. Nothing "
                         "changed.)" % (verb, pending["batch_id"]))

        if state.frame:
            frame_reply = self._continue_frame(state, parsed, notes)
            if frame_reply is not None:
                return frame_reply

        if parsed.intent == "confirm":
            return self._finish(Reply("Nothing is waiting for a yes or no right now.", "confirm",
                                      source=parsed.source), notes)
        if parsed.intent == "deny":
            msg = ("Okay, I won't do that. Nothing was changed." if parsed.slots.get("negated")
                   else "Okay. Nothing is in progress, so there was nothing to cancel.")
            return self._finish(Reply(msg, "deny", source=parsed.source), notes)
        if parsed.intent == "greet":
            return self._finish(Reply("Hello. " + responder.HELP_TEXT, "greet", source=parsed.source), notes)
        if parsed.intent == "help":
            return self._finish(Reply(responder.HELP_TEXT, "help", source=parsed.source), notes)
        if parsed.intent == "unknown":
            return self._finish(Reply(
                "Sorry, I couldn't work out what you need. I handle batches, readings, harvests "
                "and lineage. Try something like 'pH 6.1 on LET-0001' or type 'help'.",
                "unknown", source=parsed.source), notes)

        if parsed.intent in WRITE_INTENTS:
            # Decide before any clarifying question; a later "LET-0001" must not turn a
            # question or a plan into a write.
            problem = self._write_problem(parsed.intent, parsed.text)
            if problem:
                return self._finish(self._refuse_write(state, parsed.intent, problem, parsed), notes)

        slots = {k: v for k, v in parsed.slots.items() if k not in TRANSIENT_SLOTS}
        if parsed.intent == "resolve_issue" and slots.get("resolution"):
            # Keep the whole sentence: "resolved ... by replacing X" says the fix was done,
            # the extracted tail "replacing X" alone does not.
            slots["resolution"] = parsed.text
        if parsed.intent == "split_batch":
            # "location" is where the batch being split is; "locations" are where the halves go.
            slots.pop("location", None)
            slots["locations"] = parsed.slots.get("destinations", [])
            if parsed.slots.get("source_location"):
                slots["location"] = parsed.slots["source_location"]
        frame = {"intent": parsed.intent, "slots": slots, "asking": None}
        if RE_UNSURE.search(parsed.text) and any(k in slots for k in ("batch_id", "crop", "location")) \
                and "batch_id" in REQUIRED.get(parsed.intent, []):
            for key in ("batch_id", "crop", "location"):
                slots.pop(key, None)
            frame["asking"] = "batch_id"
            state.frame = frame
            return self._finish(Reply("You don't sound sure which batch this is, so I haven't used "
                                      "any. %s" % QUESTIONS["batch_id"], parsed.intent,
                                      asked="batch_id", source=parsed.source), notes)
        return self._progress(state, frame, parsed, notes)

    # frame handling

    @staticmethod
    def _answers(asking: Optional[str], slots: Dict[str, Any]) -> bool:
        if asking == "batch_id":
            return any(k in slots for k in ("batch_id", "crop", "location", "ordinal"))
        if asking == "measurement":
            return any(slots.get(k) for k in ("readings", "issue", "clear_note"))
        if asking == "weight_kg":
            return "weight_kg" in slots or "bare_number" in slots
        if asking == "target":
            return "harvest_id" in slots or "batch_id" in slots
        return asking in slots if asking else False

    def _is_new_command(self, asking: Optional[str], frame: Dict[str, Any], parsed: ParseResult) -> bool:
        """Did the user start something else instead of answering our question?"""
        if parsed.intent in ("unknown", "confirm", "deny", frame["intent"]):
            return False
        request_like = bool(RE_REQUEST_LIKE.search(parsed.text))
        if asking in FREE_TEXT_SLOTS:
            # Free text can mention anything ("replaced the reservoir and checked the status"),
            # so only a question, or an early command word with no corrective action, counts.
            if request_like:
                return True
            early = parsed.explicit and 0 <= parsed.keyword_at <= 20
            return early and not (asking == "resolution" and RE_CORRECTIVE.search(parsed.text))
        for key, owners in PAYLOAD_INTENTS.items():
            if parsed.slots.get(key) and frame["intent"] not in owners:
                return True
        if parsed.explicit:
            # A model label alone does not override a plain reply that fills the slot we asked for.
            model_only = parsed.source.startswith("llm") and parsed.keyword_at < 0
            if not (model_only and not request_like and self._answers(asking, parsed.slots)):
                return True
        if request_like:
            answers = self._answers(asking, parsed.slots)
            short = len(parsed.text.split()) <= 3
            return not (answers and (short or RE_ANSWER_MARKER.search(parsed.text)))
        return False

    def _continue_frame(self, state: DialogueState, parsed: ParseResult,
                        notes: List[str]) -> Optional[Reply]:
        frame = state.frame
        asking = frame.get("asking")
        slots = frame["slots"]

        if parsed.intent == "deny":
            state.frame, state.choices = None, []
            return Reply("Cancelled. I dropped the unfinished %s request and saved nothing."
                         % frame["intent"].replace("_", " "), "deny", source=parsed.source)

        if self._is_new_command(asking, frame, parsed):
            notes.append("(I dropped the unfinished %s request.)" % frame["intent"].replace("_", " "))
            state.frame, state.choices = None, []
            return None

        reply_slots = {k: v for k, v in parsed.slots.items() if k not in TRANSIENT_SLOTS}
        if frame["intent"] == "split_batch":
            self._split_answer(asking, slots, parsed, reply_slots)

        if asking in FREE_TEXT_SLOTS:
            problem = self._free_text_problem(asking, parsed.text)
            if problem:
                return Reply("%s %s" % (problem, QUESTIONS[asking]), frame["intent"], asked=asking,
                             source=parsed.source)
            slots[asking] = parsed.text
        elif asking == "measurement" and not self._answers("measurement", reply_slots):
            slots["observation_note"] = parsed.text
        elif asking == "weight_kg" and "weight_kg" not in reply_slots and "bare_number" in parsed.slots:
            slots["weight_kg"] = parsed.slots["bare_number"]
            notes.append("(I took %g as kilograms.)" % parsed.slots["bare_number"])
        elif asking == "product" and "product" not in reply_slots:
            # A bare answer ("neem oil, 7 day withholding"): the product is the text minus the period.
            product = RE_WITHHOLDING.sub("", parsed.text).strip(" .,;-")
            if product and not RE_NON_ANSWER.match(product):
                reply_slots["product"] = product
        if asking == "batch_id" and RE_UNSURE.search(parsed.text) and any(
                k in parsed.slots for k in ("batch_id", "ordinal", "crop", "location")):
            return Reply("I need you to be sure which batch it is before I save anything. %s"
                         % QUESTIONS["batch_id"], frame["intent"], asked="batch_id",
                         source=parsed.source)
        if asking == "batch_id" and state.choices and "ordinal" in parsed.slots \
                and "batch_id" not in reply_slots:
            idx = parsed.slots["ordinal"]
            if idx >= len(state.choices):
                return Reply("Please pick a number from 1 to %d, or give the batch ID."
                             % len(state.choices), frame["intent"], asked="batch_id",
                             source=parsed.source)
            slots["batch_id"] = state.choices[idx]

        conflict = self._selector_conflict(state, frame, reply_slots)
        if conflict is not None or frame.get("strict"):
            # After a conflict only an explicit choice counts; descriptions are not re-applied.
            reply_slots.pop("crop", None)
            reply_slots.pop("location", None)
        for key, value in reply_slots.items():
            if key in FREE_TEXT_SLOTS:
                continue
            slots[key] = value
        if conflict is not None:
            return conflict
        return self._progress(state, frame, parsed, notes)

    @staticmethod
    def _write_problem(intent: str, text: str) -> Optional[str]:
        """Why this message must not trigger the write it mentions, or None if it may."""
        polite = RE_ACTION_REQUEST.search(text)
        # Strip "could you / please" so its own words ("could", "will") don't count as a plan,
        # but still check the rest of the sentence for conditions and things that didn't happen.
        body = RE_POLITE_PREFIX.sub("", text)
        if RE_VERIFY.search(body):
            return "question"
        if not polite and (RE_STATE_QUESTION.search(text) or text.rstrip().endswith("?")):
            return "question"
        if intent in EVENT_INTENTS and RE_NOT_YET.search(body):
            return "not_yet"
        if intent in ACTION_INTENTS and RE_FUTURE.search(body):
            return "not_yet"
        return None

    def _refuse_write(self, state: DialogueState, intent: str, problem: str,
                      parsed: ParseResult) -> Reply:
        """A question or a plan that mentions an action is answered from the record, never executed."""
        verb = intent.replace("_", " ").split()[0]
        state.frame, state.choices = None, []
        batch_id = parsed.slots.get("batch_id")
        if not batch_id and parsed.slots.get("harvest_id"):
            harvest = self.repo.get_harvest(parsed.slots["harvest_id"])
            batch_id = harvest["batch_id"] if harvest else None
        if problem == "not_yet" and intent in ACTION_INTENTS:
            intro = ("That sounds like a plan for later, so I didn't %s anything yet. Ask me again "
                     "when you want it done." % verb)
        elif problem == "not_yet":
            intro = ("That sounds like it hasn't happened yet, so I didn't %s anything. Tell me "
                     "once it's done." % verb)
        else:
            intro = ("That reads as a question, so I didn't %s anything. If you want me to do it, "
                     "say it as an instruction." % verb)
        if batch_id and self.repo.get_batch(batch_id):
            state.current_batch = batch_id
            result = self.tools.batch_status(batch_id)
            return Reply("%s Here is what the record shows:\n%s" % (intro, responder.render(result)),
                         "batch_status", [result], source=parsed.source)
        return Reply(intro, parsed.intent, source=parsed.source)

    @staticmethod
    def _split_answer(asking: Optional[str], slots: Dict[str, Any], parsed: ParseResult,
                      reply_slots: Dict[str, Any]) -> None:
        """Sort a reply's locations into source and destinations for a split in progress."""
        p = parsed.slots
        reply_slots.pop("locations", None)
        reply_slots.pop("location", None)
        every = p.get("locations", [])
        if asking == "locations":
            # "from Rack A5" names the source even here; everything else is a destination.
            new = p.get("destinations", []) if p.get("direction_given") else \
                [loc for loc in every if loc != p.get("from_location")]
            source = p.get("source_location") if p.get("direction_given") else p.get("from_location")
            if source:
                reply_slots["location"] = source
            known = [] if RE_CORRECTION.search(parsed.text) else slots.get("locations", [])
            slots["locations"] = known + [loc for loc in new
                                          if loc.lower() not in {k.lower() for k in known}]
            return
        if p.get("direction_given") and p.get("destinations"):
            slots["locations"] = p["destinations"]
        if p.get("source_location"):
            reply_slots["location"] = p["source_location"]
        elif not p.get("direction_given") and every and asking == "batch_id":
            reply_slots["location"] = every[0]

    @staticmethod
    def _free_text_problem(asking: str, text: str) -> Optional[str]:
        if RE_NON_ANSWER.match(text) or RE_YES.match(text):
            return "I need an actual answer here."
        if RE_REQUEST_LIKE.search(text):
            return "That reads like a question, not an answer."
        if asking == "resolution":
            # Lifting a hold needs a positive statement of what was done. Anything negated, or
            # anything that still reports the disease without saying what fixed it, is refused.
            if rules.RE_NEGATION.search(text.lower()) or re.search(r"\b(no longer|not yet)\b", text, re.I):
                return "That doesn't say what was done to fix it, so I won't mark it resolved."
            if RE_NOT_YET.search(text):
                return "That sounds like the fix hasn't been done yet, so I won't mark it resolved."
            if RE_ONGOING.search(text):
                return "That sounds like the problem is still there, so I won't mark it resolved."
            done = RE_CORRECTIVE_DONE.search(text) or (RE_RESOLVED_PAST.search(text) and RE_CORRECTIVE.search(text))
            if not done:
                return ("Please describe what was done, in the past tense, e.g. 'replaced the reservoir "
                        "and trimmed roots'.")
            reported, _ = rules.find_issues(text)
            if reported:
                lowered = text.lower()
                as_cause = all(re.search(r"\b(?:because of|due to|for|against|to treat|caused by|from)\s+(?:the\s+)?"
                                         + re.escape(term), lowered) for term in reported)
                if not as_cause or rules.RE_UNCERTAIN.search(lowered) or RE_STILL_THERE.search(text):
                    return ("That still mentions %s, so I won't mark it resolved. Describe only what "
                            "was done, or log the problem as an observation." % ", ".join(reported))
        return None

    def _selector_conflict(self, state: DialogueState, frame: Dict[str, Any],
                           reply_slots: Dict[str, Any]) -> Optional[Reply]:
        """The frame already holds a batch ID, but the reply describes a different batch."""
        slots = frame["slots"]
        if "batch_id" in reply_slots or not slots.get("batch_id"):
            return None
        crop, location = reply_slots.get("crop"), reply_slots.get("location")
        if not (crop or location) or frame["intent"] == "register_batch":
            return None
        batch = self.repo.get_batch(slots["batch_id"])
        if batch is None:
            return None
        if (not crop or batch["crop"] == crop) and (not location or batch["location"].lower() == location.lower()):
            return None
        old = slots.pop("batch_id")
        slots.pop("crop", None)
        slots.pop("location", None)
        matches = [b["batch_id"] for b in self.repo.find_batches(crop=crop, location=location,
                                                                  statuses=ACTIVE_LIKE)]
        state.choices = [old] + [m for m in matches if m != old]
        frame["asking"] = "batch_id"
        frame["strict"] = True
        state.frame = frame
        described = " ".join(x for x in (crop, location) if x)
        options = "\n".join("  %d. %s" % (i + 1, c) for i, c in enumerate(state.choices))
        return Reply("You named %s earlier (%s at %s), but now you mentioned %s. "
                     "Which batch do you mean?\n%s" % (old, batch["crop"], batch["location"],
                                                        described, options),
                     frame["intent"], asked="batch_id")

    def _progress(self, state: DialogueState, frame: Dict[str, Any], parsed: ParseResult,
                  notes: List[str]) -> Reply:
        intent = frame["intent"]
        slots = frame["slots"]

        mentioned = parsed.slots.get("batch_ids") or []
        racks = parsed.slots.get("locations") or []
        if len(racks) > 1 and intent not in ("split_batch", "register_batch", "list_batches") \
                and not parsed.slots.get("batch_id"):
            mentioned = racks
        named = parsed.slots.get("batch_id")
        if named and racks and intent not in ("split_batch", "register_batch", "list_batches"):
            batch = self.repo.get_batch(named)
            others = [r for r in racks if not batch or r.lower() != batch["location"].lower()]
            if others:
                mentioned = [named] + others
        if len(mentioned) > 1 and intent != "list_batches":
            state.frame, state.choices = None, []
            return self._finish(Reply(
                "That message mentions %s. Please send one batch per message so nothing is saved "
                "against the wrong batch." % " and ".join(mentioned), intent, source=parsed.source), notes)

        if intent in DATED_INTENTS and (slots.pop("multi_date", None) or parsed.slots.get("multi_date")):
            state.frame, state.choices = None, []
            return self._finish(Reply("That message has more than one date in it. Please send one message "
                                      "per date so each record gets the right day. Nothing was saved.",
                                      intent, source=parsed.source), notes)
        slots.pop("multi_date", None)
        if slots.get("reading_error") and intent == "log_observation":
            bad = slots.pop("reading_error")
            state.frame, state.choices = None, []
            return self._finish(Reply("I can't use %s. Nothing was saved." % bad, intent,
                                      source=parsed.source), notes)
        slots.pop("reading_error", None)
        if slots.pop("weight_note", None) and intent == "record_harvest":
            slots.pop("weight_kg", None)
            notes.append("(I saw more than one weight or a range in that message, so please give the exact total.)")

        if "date_error" in slots:
            bad = slots.pop("date_error")
            if intent in DATED_INTENTS:
                slots.pop("date", None)
                slots["needs_date"] = True
                frame["asking"] = "date"
                state.frame = frame
                return self._finish(Reply("I couldn't use the date '%s'. %s" % (bad, QUESTIONS["date"]),
                                          intent, asked="date", source=parsed.source), notes)

        if intent == "trace_lineage" and "harvest_id" not in slots and "batch_id" not in slots \
                and state.last_harvest and parsed.slots.get("reference"):
            slots["harvest_id"] = state.last_harvest
            notes.append("(Using harvest %s from earlier.)" % state.last_harvest)
        if intent == "print_label" and "harvest_id" not in slots and state.last_harvest \
                and parsed.slots.get("reference"):
            slots["harvest_id"] = state.last_harvest
            notes.append("(Using harvest %s from earlier.)" % state.last_harvest)

        needs_batch = "batch_id" in REQUIRED.get(intent, []) or (
            intent == "trace_lineage" and "harvest_id" not in slots)
        if needs_batch:
            problem = self._resolve_batch(state, frame, parsed, notes)
            if problem is not None:
                return self._finish(problem, notes)

        for slot in FREE_TEXT_SLOTS:
            if slots.get(slot) and self._free_text_problem(slot, slots[slot]):
                slots.pop(slot)
        missing = self._missing(intent, slots)
        if missing:
            frame["asking"] = missing
            state.frame = frame
            question = QUESTIONS[missing]
            if missing == "locations" and len(slots.get("locations", [])) == 1:
                question = "I only got %s. %s" % (slots["locations"][0], question)
            return self._finish(Reply(question, intent, asked=missing, source=parsed.source), notes)

        problem = self._write_problem(intent, parsed.text) if intent in WRITE_INTENTS else None
        if problem:
            return self._finish(self._refuse_write(state, intent, problem, parsed), notes)
        state.frame, state.choices = None, []
        reply = self._execute(state, intent, slots)
        reply.source = parsed.source
        return self._finish(reply, notes)

    @staticmethod
    def _missing(intent: str, slots: Dict[str, Any]) -> Optional[str]:
        if slots.get("needs_date") and not slots.get("date"):
            return "date"
        for slot in REQUIRED.get(intent, []):
            if slot == "measurement":
                if not any(slots.get(k) for k in ("readings", "issue", "clear_note", "observation_note")):
                    return slot
            elif slot == "target":
                if "harvest_id" not in slots and "batch_id" not in slots:
                    return slot
            elif slot == "locations":
                if len(slots.get("locations", [])) < 2:
                    return slot
            elif not slots.get(slot):
                return slot
        return None

    def _resolve_batch(self, state: DialogueState, frame: Dict[str, Any], parsed: ParseResult,
                       notes: List[str]) -> Optional[Reply]:
        """Fill slots['batch_id'] from an explicit ID, a crop/location description, or memory.

        Returns a Reply when the user must clarify, otherwise None. Memory is only used when the
        user gave no description at all and we haven't already asked. A description that
        matches nothing is never replaced by the remembered batch.
        """
        intent, slots = frame["intent"], frame["slots"]

        def ask(text: str) -> Reply:
            frame["asking"] = "batch_id"
            state.frame = frame
            return Reply(text, intent, asked="batch_id", source=parsed.source)

        batch_id = slots.get("batch_id")
        if batch_id:
            if self.repo.get_batch(batch_id) is None:
                slots.pop("batch_id")
                close = difflib.get_close_matches(batch_id, self.repo.all_batch_ids(), n=3, cutoff=0.6)
                hint = " Did you mean %s?" % " or ".join(close) if close else ""
                return ask("I can't find batch %s.%s" % (batch_id, hint))
            state.current_batch = batch_id
            frame.pop("strict", None)
            return None

        if frame.get("strict"):
            options = "\n".join("  %d. %s" % (i + 1, c) for i, c in enumerate(state.choices))
            return ask("Please choose one of these by number or batch ID:\n%s" % options)

        crop = slots.get("crop")
        location = slots.get("location")
        if crop or location:
            statuses = None if intent in ("batch_status", "trace_lineage") else ACTIVE_LIKE
            candidates = self.repo.find_batches(crop=crop, location=location, statuses=statuses)
            described = " ".join(x for x in (crop, "batch", "at " + location if location else "") if x)
            if len(candidates) == 1:
                slots["batch_id"] = candidates[0]["batch_id"]
                state.current_batch = slots["batch_id"]
                notes.append("(%s is the only matching batch, so I used it.)" % slots["batch_id"])
                return None
            if len(candidates) > 1:
                state.choices = [c["batch_id"] for c in candidates]
                options = "\n".join("  %d. %s at %s (%s, sown %s)" % (i + 1, c["batch_id"], c["location"],
                                                                     c["status"], c["sown_on"])
                                    for i, c in enumerate(candidates))
                return ask("There are %d matching %s batches:\n%s\nWhich one do you mean?"
                           % (len(candidates), crop or "", options))
            slots.pop("crop", None)
            slots.pop("location", None)
            return ask("I don't see a matching %s. Which batch ID do you mean?" % described)

        if frame.get("asking") == "batch_id":
            # We already asked which batch. Silence or "not sure" must not fall back to memory.
            return ask(QUESTIONS["batch_id"])
        if state.current_batch and (intent not in NO_IMPLICIT_BATCH or parsed.slots.get("reference")):
            slots["batch_id"] = state.current_batch
            notes.append("(Using %s from earlier in our conversation.)" % state.current_batch)
        return None

    # execution

    def _execute(self, state: DialogueState, intent: str, slots: Dict[str, Any]) -> Reply:
        t = self.tools
        results = []  # type: List[ActionResult]
        when = slots.get("date")

        if intent == "register_batch":
            results.append(t.register_batch(crop=slots["crop"], seed_lot=slots["seed_lot"],
                                            location=slots["location"], system=slots.get("system", ""),
                                            sown_on=when))
            if results[-1].ok:
                state.current_batch = results[-1].data["batch"]["batch_id"]
        elif intent == "log_observation":
            for kind, value in slots.get("readings", []):
                results.append(t.log_observation(slots["batch_id"], kind, value=value, observed_on=when))
            if slots.get("issue"):
                results.append(t.log_observation(slots["batch_id"], "issue", note=slots["issue"],
                                                 observed_on=when))
            if slots.get("clear_note"):
                results.append(t.log_observation(slots["batch_id"], "clear", note=slots["clear_note"],
                                                 observed_on=when))
            if not results and slots.get("observation_note"):
                results.append(t.log_observation(slots["batch_id"], "note",
                                                 note=slots["observation_note"], observed_on=when))
        elif intent == "record_harvest":
            results.append(t.record_harvest(slots["batch_id"], slots["weight_kg"], harvested_on=when))
            if results[-1].ok:
                state.last_harvest = results[-1].data["harvest_id"]
        elif intent == "harvest_readiness":
            results.append(t.harvest_readiness(slots["batch_id"]))
        elif intent == "trace_lineage":
            results.append(t.trace(harvest_id=slots.get("harvest_id"), batch_id=slots.get("batch_id")))
            if results[-1].ok:
                state.current_batch = results[-1].data["chain"][0]["batch_id"]
                if slots.get("harvest_id"):
                    state.last_harvest = slots["harvest_id"]
        elif intent == "batch_status":
            results.append(t.batch_status(slots["batch_id"], kind=slots.get("query_kind")))
        elif intent == "list_batches":
            results.append(t.list_batches(crop=slots.get("crop"), statuses=slots.get("statuses")))
        elif intent == "resolve_issue":
            result = t.request_resolution(slots["batch_id"], slots["resolution"])
            results.append(result)
            if result.status == Status.PENDING_APPROVAL:
                state.pending_approval = {"action": "resolve_issues", "batch_id": slots["batch_id"],
                                          "resolution": slots["resolution"],
                                          "obs_ids": result.data["obs_ids"]}
        elif intent == "split_batch":
            results.append(t.split_batch(slots["batch_id"], slots["locations"]))
        elif intent == "discard_batch":
            result = t.request_discard(slots["batch_id"], slots["reason"])
            results.append(result)
            if result.status == Status.PENDING_APPROVAL:
                state.pending_approval = {"action": "discard_batch", "batch_id": slots["batch_id"],
                                          "reason": slots["reason"]}
        elif intent == "notify":
            results.append(t.notify(slots.get("recipient") or "shift lead", slots["message"]))
        elif intent == "log_treatment":
            results.append(t.log_treatment(slots["batch_id"], slots["product"],
                                           withholding_days=slots.get("withholding_days", 0), applied_on=when))
        elif intent == "impact_query":
            results.append(t.impact_query(window_days=slots.get("window_days", 7), location=slots.get("location"),
                                          kind=slots.get("query_kind"), batch_id=slots.get("batch_id")))
        elif intent == "print_label":
            results.append(t.print_label(slots["harvest_id"]))

        text = "\n".join(responder.render(r) for r in results) or "Nothing to do."
        return Reply(text, intent, results)

    def _approve(self, state: DialogueState, parsed: ParseResult) -> Reply:
        pending = state.pending_approval
        state.pending_approval = None
        if pending["action"] == "resolve_issues":
            result = self.tools.resolve_issues(pending["batch_id"], pending["resolution"],
                                               obs_ids=pending.get("obs_ids", []))
        else:
            result = self.tools.confirm_discard(pending["batch_id"], pending["reason"])
        return Reply(responder.render(result), "confirm", [result], source=parsed.source)

    @staticmethod
    def _finish(reply: Reply, notes: List[str]) -> Reply:
        if notes:
            reply.text = "\n".join(notes + [reply.text])
        return reply

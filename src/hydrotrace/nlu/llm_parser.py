"""LLM-assisted intent parsing with the rule parser as gate and fallback.

Three ways to run it (HYDRO_NLU_BACKEND):

  rule     rules only, offline (always available, used by the automated tests)
  hybrid   rules decide when they are confident; the model is asked only when they are not
  openai / anthropic
           model first for every message, rules as fallback (used for comparison in the report)

Whatever the mode, the model only ever supplies the intent and free-text slots. Batch IDs,
harvest IDs, seed lots, readings, weights and dates come from the regex layer on the user's
own words, so a hallucinated ID or number can never reach the database.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from datetime import date
from typing import Any, Dict, Optional

from ..config import Settings
from .preprocess import extract_entities, normalize
from .rule_parser import INTENTS, ParseResult, RuleParser

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You classify messages sent to a hydroponic crop-batch traceability assistant.
Reply with one JSON object and nothing else:
{"intent": <one of %s>,
 "slots": {"note": str|null, "reason": str|null, "resolution": str|null,
           "message": str|null, "recipient": str|null, "product": str|null,
           "query_kind": "ph"|"ec"|"temp"|"humidity"|null}}

Intent guide:
- log_observation: a reading (pH, EC, temperature, humidity) or a pest/disease/visual problem
- log_treatment: a product was sprayed, dosed or applied to a batch (may name a withholding period)
- record_harvest: crop was harvested, picked or cut and a weight is given
- harvest_readiness: asking whether a batch may be harvested yet
- trace_lineage: where a harvest or batch came from, its seed lot or parent batch
- impact_query: which batches had readings out of range, excursions or problems in a period
- batch_status: details or history of one batch; list_batches: several batches
- resolve_issue: a problem was fixed or a hold should be lifted
- register_batch: a new batch was sown or planted
- split_batch, discard_batch, notify, print_label: as named
- confirm / deny: a yes or no answer; greet, help, unknown otherwise

Rules of thumb: a weight (kg, g, lb) that was taken, pulled, cut or picked is record_harvest, not an
observation. "How many batches" or "what is growing" is list_batches. Saying a batch is finished,
a goner or should be binned is discard_batch. Saying a problem is gone or sorted is resolve_issue.

Examples:
"took 2 kg off BAS-0001 today" -> record_harvest
"how many batches are on the go" -> list_batches
"what's the story with BAS-0002" -> batch_status
"SPI-0001 is a goner, bin it" -> discard_batch
"the aphids on LET-0001 are gone, we sprayed and cleaned up" -> resolve_issue
"did anything go off the rails this week" -> impact_query
"LET-0003 had its neem oil spray this morning" -> log_treatment (product "neem oil")
Never invent batch IDs, harvest IDs, seed lots or numbers. Leave a slot null if unsure.""" % ", ".join(INTENTS)

# Free-text slots the model may fill, and the only intent each one belongs to. A small model
# tends to fill every field with something, so a "product" on a status question is dropped.
FREE_TEXT_SLOTS = {"note": "log_observation", "reason": "discard_batch", "resolution": "resolve_issue",
                   "message": "notify", "recipient": "notify", "product": "log_treatment"}

# Hybrid gate. Rules decide alone when a command keyword matched (explicit), on yes/no, when the
# entities alone are strong evidence (a reading means a log), or when the message is too short
# for a model to add anything (an ID or "the second one" is an answer, not a request).
RULE_CONFIDENT = 0.7
MIN_WORDS_FOR_LLM = 4


class LLMError(RuntimeError):
    pass


def _post_json(url: str, payload: Dict[str, Any], headers: Dict[str, str], timeout: float) -> Dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers=dict(headers, **{"Content-Type": "application/json"}))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise LLMError(str(exc)) from exc


def _first_json_object(text: str) -> Dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise LLMError("model reply had no JSON object")
    try:
        data = json.loads(m.group(0))
    except ValueError as exc:
        raise LLMError("model reply was not valid JSON") from exc
    if not isinstance(data, dict):
        raise LLMError("model reply was not a JSON object")
    return data


def rules_confident(result: ParseResult) -> bool:
    """True when the rule parser's answer should be used without asking the model."""
    if result.explicit or result.intent in ("confirm", "deny"):
        return True
    if result.intent != "unknown" and result.confidence >= RULE_CONFIDENT:
        return True
    return len(result.text.split()) < MIN_WORDS_FOR_LLM


class LLMParser:
    """Asks an LLM for the intent and free-text slots, then hands IDs and numbers to the regex layer.

    With hybrid=True the model is consulted only when rules_confident() is False, so known
    phrasings keep the rule parser's exact, instant answer and only paraphrases pay the latency.
    Any network, auth or format problem drops back to RuleParser for that turn.
    """

    def __init__(self, settings: Settings, provider: str, fallback: Optional[RuleParser] = None,
                 hybrid: bool = False):
        if provider not in ("anthropic", "openai"):
            raise ValueError("provider must be 'anthropic' or 'openai'")
        if provider == "anthropic" and not settings.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is not set")
        self.settings = settings
        self.provider = provider
        self.hybrid = hybrid
        self.fallback = fallback or RuleParser()
        self.name = ("hybrid:" if hybrid else "llm:") + provider
        self.last_error = None  # type: Optional[str]
        self.last_latency_ms = 0.0
        self.llm_calls = 0

    @property
    def model(self) -> str:
        return self.settings.anthropic_model if self.provider == "anthropic" else self.settings.openai_model

    def ping(self, timeout: float = 3.0) -> bool:
        """Is the model server reachable? Used by the CLI banner; never raises."""
        if self.provider == "anthropic":
            return True
        try:
            with urllib.request.urlopen(self.settings.openai_base_url.rstrip("/") + "/models", timeout=timeout):
                return True
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _complete(self, text: str) -> str:
        s = self.settings
        if self.provider == "anthropic":
            body = _post_json(
                "https://api.anthropic.com/v1/messages",
                {"model": s.anthropic_model, "max_tokens": 300,
                 "system": SYSTEM_PROMPT, "messages": [{"role": "user", "content": text}]},
                {"x-api-key": s.anthropic_api_key, "anthropic-version": "2023-06-01"},
                s.llm_timeout_s)
            blocks = body.get("content") if isinstance(body, dict) else None
            if not isinstance(blocks, list):
                raise LLMError("unexpected messages response shape")
            return "".join(b["text"] for b in blocks if isinstance(b, dict)
                           and b.get("type") == "text" and isinstance(b.get("text"), str))
        # OpenAI-compatible chat completions (Ollama serves this at /v1). Temperature 0 and a
        # fixed seed make a CPU model as repeatable as it gets; max_tokens bounds the latency.
        body = _post_json(
            s.openai_base_url.rstrip("/") + "/chat/completions",
            {"model": s.openai_model, "temperature": 0, "seed": 7, "max_tokens": 200,
             "response_format": {"type": "json_object"},
             "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                          {"role": "user", "content": text}]},
            {"Authorization": "Bearer " + s.openai_api_key},
            s.llm_timeout_s)
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("unexpected chat completion shape") from exc
        if not isinstance(content, str):
            raise LLMError("chat completion had no text content")
        return content

    def parse(self, text: str, today: date) -> ParseResult:
        rule_result = self.fallback.parse(text, today)
        clean = normalize(text)
        if not clean:
            return rule_result
        if self.hybrid and rules_confident(rule_result):
            return rule_result
        started = time.perf_counter()
        try:
            data = _first_json_object(self._complete(clean))
        except Exception as exc:  # network edge: any surprise here means "use the rules"
            self.last_latency_ms = (time.perf_counter() - started) * 1000
            self.last_error = str(exc)
            log.warning("LLM parse failed, using rule parser: %s", exc)
            rule_result.source = "rule-fallback"
            return rule_result
        self.last_latency_ms = (time.perf_counter() - started) * 1000
        self.llm_calls += 1

        intent = data.get("intent")
        if intent not in INTENTS:
            rule_result.source = "rule-fallback"
            return rule_result
        if intent == "unknown" and rule_result.intent != "unknown":
            # The model could not judge either; the rule guess stays, labelled so the log shows it.
            rule_result.source = "rule(llm-unsure)"
            return rule_result

        slots = extract_entities(clean, today)
        llm_slots = data.get("slots")
        if not isinstance(llm_slots, dict):
            llm_slots = {}
        for key, owner in FREE_TEXT_SLOTS.items():
            value = llm_slots.get(key)
            if owner == intent and isinstance(value, str) and value.strip() and key not in slots:
                slots[key] = value.strip()[:80]
        kind = llm_slots.get("query_kind")
        if kind in ("ph", "ec", "temp", "humidity") and "query_kind" not in slots:
            slots["query_kind"] = kind
        if "note" in slots and "issue" not in slots and intent == "log_observation":
            slots["issue"] = slots.pop("note")
        # The regex layer is exact for yes/no and negated commands, so it overrides the model there.
        if rule_result.intent in ("confirm", "deny"):
            intent = rule_result.intent
            slots = rule_result.slots
        # The model counts as having spotted a command when it names a real intent the rules
        # missed. The dialogue manager still checks whether the message answers its question.
        explicit = rule_result.explicit or (intent not in ("unknown", rule_result.intent))
        source = "llm:" + self.provider
        if intent != rule_result.intent and rule_result.intent != "unknown":
            source += "(over-rule)"
        return ParseResult(intent, slots, 0.85, source, clean, explicit, rule_result.keyword_at)


def build_parser(settings: Settings):
    backend = settings.nlu_backend
    if backend == "hybrid":
        return LLMParser(settings, "openai", hybrid=True)
    if backend in ("anthropic", "openai"):
        try:
            return LLMParser(settings, backend)
        except ValueError as exc:
            log.warning("Cannot use %s backend (%s); falling back to rule parser", backend, exc)
    return RuleParser()

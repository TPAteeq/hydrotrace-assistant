"""Live check of the hybrid parser against a local Ollama server (owner: Kothalanka Suketh).

Skipped automatically when the server or the model is not available, so the offline suite
and CI stay green. Run it on a machine with Ollama to produce real evidence:

    ollama pull qwen2.5:3b
    python -m pytest tests/test_live_ollama.py -v
"""
import json
import urllib.request
from datetime import date

import pytest

from hydrotrace.config import get_settings
from hydrotrace.nlu import LLMParser, rules_confident

TODAY = date(2026, 12, 10)
settings = get_settings()


def _model_available() -> bool:
    try:
        with urllib.request.urlopen(settings.openai_base_url.rstrip("/") + "/models", timeout=3) as resp:
            names = [m.get("id") for m in json.loads(resp.read().decode("utf-8")).get("data", [])]
        return settings.openai_model in names
    except Exception:  # unreachable server, odd reply: either way there is nothing to test live
        return False


live = pytest.mark.skipif(not _model_available(), reason="Ollama with %s not reachable" % settings.openai_model)

# Phrasings the rule parser does not know. The model must get at least three of four, which
# leaves room for the small CPU model's run-to-run variation without hiding a broken backend.
PARAPHRASES = [
    ("we pulled 3.5 kg off LET-0001 this morning", "record_harvest"),
    ("is LET-0002 good to go for cutting?", "harvest_readiness"),
    ("how many batches do we have growing right now", "list_batches"),
    ("LET-0002 can go in the bin, it is beyond saving", "discard_batch"),
]


@live
def test_hybrid_parser_live():
    p = LLMParser(settings, "openai", hybrid=True)
    canonical = p.parse("pH 6.1 on LET-0001", TODAY)
    assert canonical.source == "rule" and p.llm_calls == 0

    hits = 0
    for text, intent in PARAPHRASES:
        result = p.parse(text, TODAY)
        assert not rules_confident(p.fallback.parse(text, TODAY))
        assert result.source != "rule-fallback", "model call failed: %s" % p.last_error
        hits += result.intent == intent
    assert p.llm_calls == len(PARAPHRASES)
    assert hits >= 3, "only %d of %d paraphrases understood" % (hits, len(PARAPHRASES))

    # IDs and numbers still come from the regex layer, whatever the model said.
    result = p.parse("we pulled 3.5 kg off LET-0001 this morning", TODAY)
    assert result.slots["batch_id"] == "LET-0001" and result.slots["weight_kg"] == 3.5

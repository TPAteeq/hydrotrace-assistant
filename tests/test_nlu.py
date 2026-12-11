"""Preprocessing, entity extraction and intent parsing (owner: Kothalanka Suketh)."""
from datetime import date

import pytest

from hydrotrace.config import Settings
from hydrotrace.nlu import LLMParser, RuleParser
from hydrotrace.nlu.preprocess import extract_entities, normalize

TODAY = date(2026, 12, 10)
parser = RuleParser()


@pytest.mark.parametrize("text,intent", [
    ("pH 6.8 and EC 1.1 on LET-0001", "log_observation"),
    ("spotted aphids on the basil in Rack B1", "log_observation"),
    ("harvested 4.2 kg from LET-0001", "record_harvest"),
    ("is LET-0002 ready to harvest?", "harvest_readiness"),
    ("where did H-LET-0004-01 come from?", "trace_lineage"),
    ("new kale batch from seed lot SL-1006 in Rack D1", "register_batch"),
    ("what about its EC?", "batch_status"),
    ("which batches are on hold", "list_batches"),
    ("resolved the issue on BAS-0001 by replacing the reservoir", "resolve_issue"),
    ("split LET-0005 into Rack E1 and Rack E2", "split_batch"),
    ("discard BAS-0002 because of root rot", "discard_batch"),
    ("notify the shift lead that BAS-0001 is on hold", "notify"),
    ("print label for H-LET-0004-01", "print_label"),
    ("yes", "confirm"),
    ("no, keep it", "deny"),
    ("asdfgh", "unknown"),
])
def test_intents(text, intent):
    assert parser.parse(text, TODAY).intent == intent


def test_typos_and_unicode_are_normalised():
    assert normalize("  letuce—batch   LET‑0001 ") == "lettuce-batch LET-0001"


def test_ids_are_canonicalised():
    s = extract_entities("check let 4 and sl1003, harvest h-let-4-1", TODAY)
    assert s["harvest_id"] == "H-LET-0004-01"
    assert s["batch_id"] == "LET-0004"
    assert s["seed_lot"] == "SL-1003"


def test_units_are_converted():
    s = extract_entities("picked 850 g, EC 1400 uS/cm, water temp 75F", TODAY)
    assert s["weight_kg"] == 0.85
    assert ("ec", 1.4) in s["readings"]
    assert ("temp", 23.9) in s["readings"]


def test_relative_dates():
    assert extract_entities("pH 6 yesterday", TODAY)["date"] == "2026-12-09"
    assert extract_entities("pH 6 3 days ago", TODAY)["date"] == "2026-12-07"


def _settings(**kw):
    base = dict(db_path=":memory:", nlu_backend="openai", anthropic_api_key="", anthropic_model="m",
                openai_base_url="http://127.0.0.1:9/v1", openai_api_key="x", openai_model="m",
                llm_timeout_s=0.5, label_printer_url="", log_path="/dev/null")
    base.update(kw)
    return Settings(**base)


def test_llm_parser_falls_back_when_server_is_down():
    result = LLMParser(_settings(), "openai").parse("pH 6.1 on LET-0001", TODAY)
    assert result.source == "rule-fallback"
    assert result.intent == "log_observation"


def test_llm_cannot_inject_ids(monkeypatch):
    p = LLMParser(_settings(), "openai")
    monkeypatch.setattr(p, "_complete", lambda text: '{"intent": "record_harvest", '
                        '"slots": {"batch_id": "LET-0999", "note": null}}')
    result = p.parse("harvested 3 kg from LET-0001", TODAY)
    assert result.intent == "record_harvest"
    assert result.slots["batch_id"] == "LET-0001"
    assert result.source == "llm:openai"


def test_llm_bad_intent_uses_rule_result(monkeypatch):
    p = LLMParser(_settings(), "openai")
    monkeypatch.setattr(p, "_complete", lambda text: '{"intent": "launch_rocket"}')
    assert p.parse("pH 6 on LET-0001", TODAY).source == "rule-fallback"


def test_anthropic_backend_requires_key():
    with pytest.raises(ValueError):
        LLMParser(_settings(nlu_backend="anthropic"), "anthropic")


# Regression tests for issues found in the Codex review.

def test_negated_command_is_not_an_action():
    r = parser.parse("please do not split LET-0005 into Rack E1 and Rack E2", TODAY)
    assert r.intent == "deny" and r.slots["negated"]


def test_every_reported_issue_is_kept():
    assert extract_entities("observed yellowing and mould on LET-0001", TODAY)["issue"] == "yellowing, mould"


def test_negated_issue_is_a_clear_finding():
    s = extract_entities("observed no aphids on LET-0001", TODAY)
    assert "issue" not in s and "aphid" in s["clear_note"]


def test_leading_decimal_and_number_boundaries():
    assert extract_entities("harvested .5 kg from LET-0001", TODAY)["weight_kg"] == 0.5
    assert extract_entities("EC .8 mS/cm on LET-0001", TODAY)["readings"] == [("ec", 0.8)]
    assert "weight_kg" not in extract_entities("1.2.3 kg", TODAY)


def test_invalid_or_unsupported_dates_are_flagged():
    assert extract_entities("harvested 2 kg on 2026-02-30", TODAY)["date_error"] == "2026-02-30"
    assert extract_entities("pH 6 on 12/05", TODAY)["date_error"] == "12/05"
    assert extract_entities("pH 6 tomorrow", TODAY)["date"] == "2026-12-11"


def test_micro_siemens_symbol():
    assert parser.parse("EC 1200 µS/cm on LET-0001", TODAY).slots["readings"] == [("ec", 1.2)]


def test_fahrenheit_with_degrees_word():
    assert ("temp", 0.0) in extract_entities("water temp 32 degrees F on LET-0001", TODAY)["readings"]


def test_ordinals_beyond_three():
    assert extract_entities("the fourth one", TODAY)["ordinal"] == 3
    assert extract_entities("4", TODAY)["ordinal"] == 3


def test_long_ids_are_recognised():
    s = extract_entities("print label for H-LET-0001-100", TODAY)
    assert s["harvest_id"] == "H-LET-0001-100"


@pytest.mark.parametrize("reply", ['{"intent":"log_observation","slots":"oops"}', "null", "[1,2]"])
def test_malformed_llm_replies_fall_back(monkeypatch, reply):
    p = LLMParser(_settings(), "openai")
    monkeypatch.setattr(p, "_complete", lambda text: reply)
    result = p.parse("pH 6.1 on LET-0001", TODAY)
    assert result.intent == "log_observation"


# Second review round.

@pytest.mark.parametrize("text", [
    "please do not divide LET-0005 into Rack E1 and Rack E2",
    "don't transplant LET-0005",
    "never discard anything without asking me",
])
def test_negated_aliases(text):
    assert parser.parse(text, TODAY).intent == "deny"


def test_answer_with_dont_is_not_a_cancel():
    assert parser.parse("I don't know the seed lot, it's SL-1006", TODAY).intent != "deny"


def test_scientific_and_grouped_numbers():
    assert "weight_kg" not in extract_entities("harvested 1e3 g from LET-0001", TODAY)
    assert extract_entities("harvested 1,200 g from LET-0001", TODAY)["weight_kg"] == 1.2


@pytest.mark.parametrize("text", ["on 2026-02-300", "on May 5", "on 5th of December", "last monday"])
def test_more_unreadable_dates(text):
    assert "date_error" in extract_entities("harvested 2 kg from LET-0001 " + text, TODAY)


def test_may_as_a_verb_is_not_a_date():
    assert "date_error" not in extract_entities("we may 2 kg short", TODAY)


def test_split_source_and_destinations():
    s = extract_entities("split the lettuce in Rack A5 into Rack E1 and Rack E2", TODAY)
    assert s["source_location"] == "Rack A5"
    assert s["destinations"] == ["Rack E1", "Rack E2"]


def test_anthropic_null_text_block(monkeypatch):
    import hydrotrace.nlu.llm_parser as lp
    p = LLMParser(_settings(nlu_backend="anthropic", anthropic_api_key="k"), "anthropic")
    monkeypatch.setattr(lp, "_post_json", lambda *a, **k: {"content": [{"type": "text", "text": None}]})
    assert p.parse("pH 6.1 on LET-0001", TODAY).source == "rule-fallback"


@pytest.mark.parametrize("text", ["harvested 1e+3 g from LET-0001", "harvested 1e-3 g from LET-0001"])
def test_signed_exponents_are_rejected(text):
    assert "weight_kg" not in extract_entities(text, TODAY)


def test_because_of_reason():
    assert extract_entities("discard BAS-0002 because of root rot", TODAY)["reason"] == "root rot"


@pytest.mark.parametrize("text", ["and EC 1.0 as well", "EC 1.0 on LET-0002", "EC 1.0 looks fine"])
def test_words_after_ec_are_not_units(text):
    assert ("ec", 1.0) in extract_entities(text, TODAY)["readings"]


# Treatments, impact queries and the hybrid rule/LLM gate.

@pytest.mark.parametrize("text,intent", [
    ("sprayed LET-0001 with neem oil today, 7 day withholding", "log_treatment"),
    ("applied potassium bicarbonate to BAS-0001 yesterday", "log_treatment"),
    ("dosed it", "log_treatment"),
    ("treated LET-0005 with neem oil, 7 day withholding", "log_treatment"),
    ("treated the aphids with neem oil", "resolve_issue"),
    ("applied the fix on BAS-0001", "batch_status"),
    ("which batches had readings out of range in the last 10 days?", "impact_query"),
    ("any pH excursions in Rack A3 this month?", "impact_query"),
    ("pH spiked to 7.4 on LET-0002", "log_observation"),
])
def test_treatment_and_impact_intents(text, intent):
    assert parser.parse(text, TODAY).intent == intent


def test_treatment_and_window_slots():
    s = extract_entities("sprayed LET-0001 with neem oil today, 7 day withholding", TODAY)
    assert s["product"] == "neem oil" and s["withholding_days"] == 7 and s["date"] == "2026-12-10"
    s = extract_entities("applied potassium bicarbonate to BAS-0001, withholding period of 3 days", TODAY)
    assert s["product"] == "potassium bicarbonate" and s["withholding_days"] == 3
    assert "product" not in extract_entities("treated the aphids with neem oil", TODAY)
    assert extract_entities("out of range in the last 10 days", TODAY)["window_days"] == 10
    assert extract_entities("excursions in the past two weeks", TODAY)["window_days"] == 14
    assert extract_entities("anything flagged this month", TODAY)["window_days"] == 30


def _hybrid(monkeypatch, reply=None):
    p = LLMParser(_settings(), "openai", hybrid=True)
    if reply is None:
        monkeypatch.setattr(p, "_complete", lambda text: (_ for _ in ()).throw(AssertionError("model must not be called")))
    else:
        monkeypatch.setattr(p, "_complete", lambda text: reply)
    return p


@pytest.mark.parametrize("text", ["pH 6.1 on LET-0001", "yes", "LET-0002", "the second one",
                                  "harvested 4.2 kg from LET-0001", "which batches are on hold"])
def test_hybrid_uses_rules_alone_when_they_are_confident(monkeypatch, text):
    result = _hybrid(monkeypatch).parse(text, TODAY)
    assert result.source == "rule"


def test_hybrid_asks_model_when_rules_are_unsure(monkeypatch):
    p = _hybrid(monkeypatch, '{"intent": "record_harvest", "slots": {"batch_id": "LET-0999"}}')
    result = p.parse("we pulled 3.5 kg off LET-0001 this morning", TODAY)
    assert result.intent == "record_harvest" and result.source == "llm:openai(over-rule)"
    assert result.slots["batch_id"] == "LET-0001" and result.slots["weight_kg"] == 3.5
    assert result.explicit and p.llm_calls == 1


def test_hybrid_keeps_rule_guess_when_model_is_unsure(monkeypatch):
    result = _hybrid(monkeypatch, '{"intent": "unknown"}').parse("give me the rundown on BAS-0001", TODAY)
    assert result.intent == "batch_status" and result.source == "rule(llm-unsure)"


def test_hybrid_server_down_falls_back_to_rules():
    p = LLMParser(_settings(), "openai", hybrid=True)
    result = p.parse("give me the rundown on BAS-0001", TODAY)
    assert result.source == "rule-fallback" and result.intent == "batch_status"
    assert p.last_error


def test_model_free_text_slots_only_for_their_own_intent(monkeypatch):
    reply = '{"intent": "batch_status", "slots": {"product": "lettuce", "message": "hi", "query_kind": "ec"}}'
    result = _hybrid(monkeypatch, reply).parse("give me the rundown on BAS-0001", TODAY)
    assert "product" not in result.slots and "message" not in result.slots
    assert result.slots["query_kind"] == "ec"
    reply = '{"intent": "log_treatment", "slots": {"product": "neem oil"}}'
    result = _hybrid(monkeypatch, reply).parse("gave BAS-0001 its neem oil this morning", TODAY)
    assert result.intent == "log_treatment" and result.slots["product"] == "neem oil"


def test_build_parser_modes(monkeypatch):
    from hydrotrace.nlu import build_parser
    assert build_parser(_settings(nlu_backend="rule")).name == "rule"
    assert build_parser(_settings(nlu_backend="hybrid")).name == "hybrid:openai"
    assert build_parser(_settings(nlu_backend="openai")).name == "llm:openai"

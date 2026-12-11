"""Dialogue state, clarification and context (owner: Mohammed Ateequddin)."""
import pytest

from hydrotrace.dialogue import DialogueManager


def test_slot_filling_asks_only_for_missing_slots(chat, app):
    r1 = chat("new kale batch from seed lot SL-1006")
    assert r1.asked == "location"
    r2 = chat("Rack D1")
    assert r2.statuses == ["SUCCESS"]
    assert "KAL-0001" in r2.text
    assert app.repo.get_batch("KAL-0001")["seed_lot"] == "SL-1006"


def test_context_carries_batch_across_turns(chat):
    chat("pH 6.1 on LET-0001")
    r = chat("what about its EC?")
    assert "LET-0001" in r.text and "EC" in r.text


def test_ambiguous_crop_triggers_clarification(chat):
    r1 = chat("log pH 6.2 for the lettuce")
    assert r1.asked == "batch_id" and "Which one" in r1.text
    r2 = chat("the second one")
    assert r2.statuses == ["SUCCESS"] and "LET-0002" in r2.text


def test_discard_confirmation_flow(chat, app):
    r1 = chat("discard BAS-0002 because the seed lot was recalled")
    assert r1.statuses == ["PENDING_APPROVAL"]
    assert app.repo.get_batch("BAS-0002")["status"] == "ACTIVE"
    r2 = chat("yes")
    assert r2.statuses == ["SUCCESS"]
    assert app.repo.get_batch("BAS-0002")["status"] == "DISCARDED"


def test_discard_denied_changes_nothing(chat, app):
    chat("discard BAS-0002 because of recall")
    r = chat("no")
    assert "did not discard" in r.text
    assert app.repo.get_batch("BAS-0002")["status"] == "ACTIVE"


def test_moving_on_cancels_pending_approval(chat, app):
    chat("discard BAS-0002 because of recall")
    r = chat("status of LET-0001")
    assert "cancelled" in r.text
    assert chat("yes").results == []
    assert app.repo.get_batch("BAS-0002")["status"] == "ACTIVE"


def test_unknown_batch_gets_suggestion(chat):
    r = chat("pH 6 on LET-0010")
    assert "can't find batch LET-0010" in r.text
    assert "Did you mean" in r.text
    assert r.results == []


def test_empty_and_too_long_input(chat):
    assert chat("   ").intent == "empty"
    assert chat("x" * 1200).intent == "too_long"


def test_cancel_mid_frame(chat):
    chat("new kale batch")
    r = chat("cancel")
    assert "Cancelled" in r.text
    assert chat("yes").results == []


def test_switching_intent_drops_old_frame(chat):
    chat("harvested from LET-0001")
    r = chat("where did H-LET-0004-01 come from?")
    assert "dropped the unfinished record harvest" in r.text
    assert "SL-1001" in r.text


def test_state_survives_new_manager(app):
    app.chat("s1", "pH 6.1 on LET-0001")
    fresh = DialogueManager(app.repo, app.tools, app.parser)
    assert fresh.load_state("s1").current_batch == "LET-0001"


def test_destructive_action_does_not_reuse_context_silently(chat):
    chat("pH 6.1 on BAS-0002")
    r = chat("discard because of recall")
    assert r.asked == "batch_id"


# Regression tests for issues found in the Codex review.

def test_negated_split_does_nothing(chat, app):
    r = chat("please do not split LET-0005 into Rack E1 and Rack E2")
    assert r.results == [] and "won't" in r.text
    assert app.repo.get_batch("LET-0005")["status"] == "ACTIVE"


def test_status_question_does_not_complete_a_harvest(chat, app):
    chat("harvested 2 kg")
    r = chat("status LET-0001")
    assert "dropped the unfinished record harvest" in r.text
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_status_question_does_not_become_a_resolution(chat, app):
    chat("resolve BAS-0001")
    r = chat("status BAS-0001")
    assert "dropped the unfinished resolve issue" in r.text
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


def test_long_resolution_with_keyword_is_still_an_answer(chat, app):
    chat("resolve BAS-0001")
    r = chat("replaced the reservoir, trimmed roots and checked the status")
    assert r.statuses == ["PENDING_APPROVAL"]
    assert chat("yes").statuses == ["SUCCESS"]
    assert app.repo.get_batch("BAS-0001")["status"] == "ACTIVE"


def test_unmatched_location_never_falls_back_to_memory(chat, app):
    chat("status LET-0001")
    r = chat("harvested 2 kg from Rack Z9")
    assert r.asked == "batch_id" and r.results == []
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_crop_and_location_are_applied_together(chat, app):
    before = len(app.repo.observations("LET-0001"))
    r = chat("pH 6.2 on basil in Rack A1")
    assert r.asked == "batch_id" and r.results == []
    assert len(app.repo.observations("LET-0001")) == before


def test_two_batches_in_one_message_is_refused(chat, app):
    before = len(app.repo.observations("LET-0001"))
    r = chat("pH 6 on LET-0001 and EC 1.4 on LET-0002")
    assert r.results == [] and "one batch per message" in r.text
    assert len(app.repo.observations("LET-0001")) == before


def test_invalid_date_is_asked_again_not_replaced(chat, app):
    r1 = chat("harvested 2 kg from LET-0001 on 2026-02-30")
    assert r1.asked == "date" and r1.results == []
    r2 = chat("yesterday")
    assert r2.statuses == ["SUCCESS"]
    assert app.repo.harvests_for_batch("LET-0001")[0]["harvested_on"] == "2026-12-09"


def test_tomorrow_is_never_recorded(chat, app):
    r = chat("harvested 2 kg from LET-0001 tomorrow")
    assert "SUCCESS" not in r.statuses or r.intent == "batch_status"
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_trace_updates_batch_context(chat, app):
    chat("status LET-0001")
    chat("trace H-LET-0004-01")
    r = chat("pH 6.2 on it")
    assert "LET-0004" in r.text
    assert app.repo.observations("LET-0004")[0]["value"] == 6.2


def test_split_keeps_earlier_destination(chat):
    chat("split LET-0005 into Rack E1")
    r = chat("and Rack E2")
    assert r.statuses == ["SUCCESS"]
    assert "Rack E1" in r.text and "Rack E2" in r.text


def test_fourth_choice_and_out_of_range_choice(chat):
    chat("log pH 6.2 for the lettuce")
    assert "pick a number from 1 to 4" in chat("7").text
    r = chat("the fourth one")
    assert r.statuses == ["SUCCESS"] and "LET-0005" in r.text


def test_query_filter_survives_clarification(chat):
    chat("show pH history")
    r = chat("LET-0001")
    assert "Latest pH readings" in r.text
    assert "EC" not in r.text and "temp" not in r.text


def test_label_never_uses_memory_without_a_reference(chat):
    chat("trace H-LET-0004-01")
    r = chat("print label for H-LET-0001-100")
    assert r.statuses == ["BLOCKED"] and "H-LET-0001-100" in r.text


def test_llm_parser_can_switch_intent(app, monkeypatch):
    from tests.test_nlu import _settings
    from hydrotrace.dialogue import DialogueManager
    from hydrotrace.nlu import LLMParser
    p = LLMParser(_settings(), "openai")
    monkeypatch.setattr(p, "_complete", lambda text: '{"intent": "%s"}' % (
        "trace_lineage" if "where" in text else "record_harvest"))
    dm = DialogueManager(app.repo, app.tools, p)
    dm.handle("llm", "harvested from LET-0001")
    r = dm.handle("llm", "where did H-LET-0004-01 come from?")
    assert r.intent == "trace_lineage" and "SL-1001" in r.text


def test_failed_turn_rolls_back_everything(app, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("session store down")
    monkeypatch.setattr(app.dialogue, "save_state", broken)
    import pytest
    with pytest.raises(RuntimeError):
        app.chat("x", "harvested 2 kg from LET-0001")
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_logging_failure_does_not_fail_the_turn(app, tmp_path):
    from pathlib import Path
    app.log_path = Path("/dev/null/turns.jsonl")
    r = app.chat("x", "harvested 2 kg from LET-0001")
    assert r.statuses == ["SUCCESS"]


def test_list_filters_by_status(chat):
    r = chat("which batches are on hold")
    assert "BAS-0001" in r.text and "LET-0001" not in r.text


# Second review round.

def test_reading_while_asked_for_batch_switches_to_logging(chat, app):
    chat("harvested 2 kg")
    r = chat("pH 6.2 on LET-0001")
    assert "dropped the unfinished record harvest" in r.text
    assert app.repo.harvests_for_batch("LET-0001") == []
    assert app.repo.observations("LET-0001")[0]["value"] == 6.2


def test_polite_question_is_not_a_resolution(chat, app):
    chat("resolve BAS-0001")
    chat("Could you please give me the status of BAS-0001")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


def test_conflicting_location_asks_instead_of_writing(chat, app):
    chat("harvested from LET-0001")
    r = chat("2 kg from Rack A3")
    assert r.asked == "batch_id" and "LET-0004" in r.text
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_not_sure_does_not_fall_back_to_memory(chat, app):
    chat("status LET-0001")
    chat("harvested 2 kg from Rack Z9")
    r = chat("not sure")
    assert r.asked == "batch_id"
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_cannot_rule_out_keeps_the_hold(chat, app):
    chat("observed cannot rule out root rot on LET-0005")
    assert app.repo.get_batch("LET-0005")["status"] == "ON_HOLD"


def test_root_rot_not_present_is_a_clear_finding(chat, app):
    chat("observed root rot is not present on LET-0005")
    assert app.repo.get_batch("LET-0005")["status"] == "ACTIVE"


def test_split_appends_multiple_later_destinations(chat, app):
    chat("split LET-0005 into Rack E1")
    r = chat("and Rack E2 and Rack E3")
    assert r.statuses == ["SUCCESS"]
    assert len(app.repo.children("LET-0005")) == 3


def test_split_source_location_is_not_a_destination(chat, app):
    r1 = chat("split the lettuce in Rack A5 into Rack E1 and Rack E2")
    assert r1.statuses == ["SUCCESS"]
    kids = app.repo.children("LET-0005")
    assert [k["location"] for k in kids] == ["Rack E1", "Rack E2"]


def test_question_with_batch_switches_even_for_rule_parser(chat, app):
    chat("harvested 2 kg")
    r = chat("How are things going for LET-0001?")
    assert "dropped the unfinished record harvest" in r.text
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_llm_question_switches_intent(app, monkeypatch):
    from tests.test_nlu import _settings
    from hydrotrace.dialogue import DialogueManager
    from hydrotrace.nlu import LLMParser
    p = LLMParser(_settings(), "openai")
    monkeypatch.setattr(p, "_complete", lambda text: '{"intent": "%s"}' % (
        "batch_status" if "going" in text else "record_harvest"))
    dm = DialogueManager(app.repo, app.tools, p)
    dm.handle("llm2", "harvested 2 kg")
    dm.handle("llm2", "How are things going for LET-0001?")
    assert app.repo.harvests_for_batch("LET-0001") == []


# Third review round.

def test_resolution_needs_confirmation(chat, app):
    r = chat("resolved the issue on BAS-0001 by replacing the reservoir")
    assert r.statuses == ["PENDING_APPROVAL"]
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"
    chat("no")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


def test_negated_resolution_statement(chat, app):
    chat("I have not cleared BAS-0001 after replacing the reservoir")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


@pytest.mark.parametrize("reply", ["not sure", "root rot is still present", "Have you resolved BAS-0001?"])
def test_non_answers_never_resolve(chat, app, reply):
    chat("resolve BAS-0001")
    chat(reply)
    chat("yes")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"
    assert app.repo.open_issues("BAS-0001")


def test_measurement_plus_corrective_action_is_a_resolution(chat, app):
    chat("resolve BAS-0001")
    r = chat("measured pH 6.1 and replaced the reservoir")
    assert r.statuses == ["PENDING_APPROVAL"]


def test_polite_answer_to_which_batch(chat, app):
    chat("harvested 2 kg")
    r = chat("Could you use LET-0001 please?")
    assert r.statuses == ["SUCCESS"]
    assert app.repo.harvests_for_batch("LET-0001")


@pytest.mark.parametrize("reply", ["not sure", "yes", "Rack A3"])
def test_conflict_requires_explicit_choice(chat, app, reply):
    chat("harvested from LET-0001")
    chat("2 kg from Rack A3")
    r = chat(reply)
    assert r.asked == "batch_id" and r.results == []
    assert len(app.repo.harvests_for_batch("LET-0004")) == 1  # only the seeded harvest
    r2 = chat("2")
    assert r2.statuses == ["SUCCESS"]
    assert len(app.repo.harvests_for_batch("LET-0004")) == 2


def test_split_source_given_then_destinations(chat, app):
    chat("split LET-0005 in Rack A5")
    r = chat("Rack E1 and Rack E2")
    assert r.statuses == ["SUCCESS"]
    assert [k["location"] for k in app.repo.children("LET-0005")] == ["Rack E1", "Rack E2"]


def test_split_want_to(chat, app):
    r = chat("I want to split LET-0005 in Rack A5 into Rack E1 and Rack E2")
    assert r.statuses == ["SUCCESS"]
    assert [k["location"] for k in app.repo.children("LET-0005")] == ["Rack E1", "Rack E2"]


def test_split_destinations_first_then_source(chat, app):
    chat("split into Rack E1 and Rack E2")
    r = chat("Rack A5")
    assert r.statuses == ["SUCCESS"]
    assert [k["location"] for k in app.repo.children("LET-0005")] == ["Rack E1", "Rack E2"]


def test_split_batch_and_destinations_in_answer(chat, app):
    chat("split")
    r = chat("LET-0005 into Rack E1 and Rack E2")
    assert r.statuses == ["SUCCESS"]


def test_uncertain_disease_wording_keeps_hold(chat, app):
    chat("observed cannot exclude root rot on LET-0005")
    assert app.repo.get_batch("LET-0005")["status"] == "ON_HOLD"


def test_ruled_out_is_clean(chat, app):
    chat("observed we ruled out root rot on LET-0005")
    assert app.repo.get_batch("LET-0005")["status"] == "ACTIVE"


def test_negated_write_off(chat, app):
    r = chat("please do not write-off BAS-0002 because of recall")
    assert r.results == []


# Fourth review round.

@pytest.mark.parametrize("replies", [
    ["not sure", "yes", "yes"],
    ["root rot is present", "yes"],
    ["the reservoir has not been replaced", "yes"],
])
def test_bad_corrective_actions_never_release(chat, app, replies):
    chat("resolve BAS-0001")
    for reply in replies:
        chat(reply)
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"
    assert app.repo.open_issues("BAS-0001")


def test_approval_only_covers_the_issues_it_showed(app):
    app.chat("a", "resolved BAS-0001 by replacing the reservoir")
    app.chat("b", "observed e. coli on BAS-0001")
    r = app.chat("a", "yes")
    assert r.statuses == ["SUCCESS"] and "stays ON HOLD" in r.text
    open_notes = [o["note"] for o in app.repo.open_issues("BAS-0001")]
    assert open_notes == ["e. coli"]
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


@pytest.mark.parametrize("text", [
    "Have you harvested 2 kg from LET-0001?",
    "Was LET-0005 split into Rack E1 and Rack E2?",
    "harvested 2 kg from LET-0001?",
])
def test_questions_never_write(chat, app, text):
    r = chat(text)
    assert all(s == "SUCCESS" for s in r.statuses)  # only the read-only status lookup
    assert app.repo.harvests_for_batch("LET-0001") == []
    assert app.repo.children("LET-0005") == []


def test_polite_request_still_writes(chat, app):
    r = chat("Could you record a harvest of 2 kg from LET-0001?")
    assert r.statuses == ["SUCCESS"] and app.repo.harvests_for_batch("LET-0001")


def test_from_location_is_never_a_destination(chat, app):
    chat("split LET-0005 into Rack E1")
    r = chat("from Rack A5")
    assert r.asked == "locations"
    assert app.repo.children("LET-0005") == []


def test_uncertain_id_is_not_a_choice(chat, app):
    chat("harvested from LET-0001")
    chat("2 kg from Rack A3")
    r = chat("I am not sure whether it was LET-0004")
    assert r.asked == "batch_id" and r.results == []
    assert len(app.repo.harvests_for_batch("LET-0004")) == 1


def test_have_not_ruled_out_keeps_hold(chat, app):
    chat("observed we have not ruled out root rot on LET-0005")
    assert app.repo.get_batch("LET-0005")["status"] == "ON_HOLD"


# Fifth review round.

@pytest.mark.parametrize("answer", ["I will replace the reservoir tomorrow",
                                    "root rot is present after replacing the reservoir"])
def test_unfinished_or_failed_fix_is_not_a_resolution(chat, app, answer):
    chat("resolve BAS-0001")
    chat(answer)
    chat("yes")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


def test_question_mid_frame_never_writes(chat, app):
    chat("harvested from LET-0001")
    chat("Have you harvested 2 kg from LET-0001?")
    assert app.repo.harvests_for_batch("LET-0001") == []
    chat("split LET-0005 into Rack E1")
    chat("Was LET-0005 split into Rack E1 and Rack E2?")
    assert app.repo.children("LET-0005") == []


def test_tell_me_whether_is_a_question(chat, app):
    chat("Can you tell me whether I harvested 2 kg from LET-0001?")
    assert app.repo.harvests_for_batch("LET-0001") == []


@pytest.mark.parametrize("turns", [
    ["split LET-0005 into Rack E1 and Rack E2 from Rack A5"],
    ["split LET-0005 into Rack E1", "in Rack A5"],
])
def test_source_rack_never_becomes_a_child(chat, app, turns):
    for t in turns:
        chat(t)
    assert "Rack A5" not in [k["location"] for k in app.repo.children("LET-0005")]


def test_uncertain_location_is_not_a_choice(chat, app):
    chat("harvested 2 kg")
    r = chat("I am not sure whether it was Rack A1")
    assert r.asked == "batch_id"
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_uncertain_selector_in_first_message(chat, app):
    r = chat("harvested 2 kg from LET-0001 or maybe LET-0004")
    assert "[SUCCESS]" not in r.text
    assert app.repo.harvests_for_batch("LET-0001") == []
    assert len(app.repo.harvests_for_batch("LET-0004")) == 1


@pytest.mark.parametrize("text", ["harvested ½ kg from LET-0001", "harvested 1/2 kg from LET-0001"])
def test_fractions_are_not_misread(chat, app, text):
    chat(text)
    assert app.repo.harvests_for_batch("LET-0001") == []


@pytest.mark.parametrize("text", ["I plan to harvest 2 kg from LET-0001",
                                  "we will harvest 2 kg from LET-0001",
                                  "going to log pH 6.2 on LET-0001 later"])
def test_plans_are_not_recorded(chat, app, text):
    r = chat(text)
    assert "hasn't happened yet" in r.text
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_instruction_to_split_still_works(chat, app):
    r = chat("I want to split LET-0005 into Rack E1 and Rack E2")
    assert r.statuses == ["SUCCESS"]


# Sixth review round.

@pytest.mark.parametrize("answer", ["I replaced the reservoir but root rot continues",
                                    "replaced the reservoir, the root rot has worsened"])
def test_continuing_disease_blocks_resolution(chat, app, answer):
    chat("resolve BAS-0001")
    chat(answer)
    chat("yes")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


def test_disease_as_cause_is_allowed(chat, app):
    chat("resolve BAS-0001")
    r = chat("replaced the reservoir because of root rot")
    assert r.statuses == ["PENDING_APPROVAL"]


@pytest.mark.parametrize("first", ["Can you tell me whether I harvested 2 kg from LET-0001?",
                                   "I plan to harvest 2 kg"])
def test_clarification_cannot_turn_question_into_write(chat, app, first):
    chat(first)
    chat("LET-0001")
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_future_split_plan(chat, app):
    r = chat("We will split LET-0005 into Rack E1 and Rack E2 tomorrow")
    assert "plan for later" in r.text
    assert app.repo.children("LET-0005") == []


def test_compound_weight_asks_for_total(chat, app):
    r = chat("harvested 2 kg 500 g from LET-0001")
    assert r.asked == "weight_kg" and "total" in r.text
    assert chat("2.5 kg").statuses == ["SUCCESS"]
    assert app.repo.harvests_for_batch("LET-0001")[0]["weight_kg"] == 2.5


@pytest.mark.parametrize("phrase,expected", [("the day before yesterday", "2026-12-08"),
                                             ("last night", "2026-12-09"),
                                             ("two days ago", "2026-12-08")])
def test_relative_dates(chat, app, phrase, expected):
    chat("harvested 2 kg from LET-0001 " + phrase)
    assert app.repo.harvests_for_batch("LET-0001")[0]["harvested_on"] == expected


def test_vague_dates_are_asked(chat, app):
    r = chat("harvested 2 kg from LET-0001 last week")
    assert r.asked == "date"
    assert app.repo.harvests_for_batch("LET-0001") == []


# Seventh review round.

def test_problem_still_there_without_disease_name(chat, app):
    chat("resolve BAS-0001")
    chat("I replaced the reservoir but the problem is still there")
    chat("yes")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


@pytest.mark.parametrize("text", ["Check that I harvested 2 kg from LET-0001",
                                  "I have yet to harvest 2 kg from LET-0001"])
def test_verification_and_unfinished_never_write(chat, app, text):
    chat(text)
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_tentative_split(chat, app):
    chat("We may split LET-0005 into Rack E1 and Rack E2")
    assert app.repo.children("LET-0005") == []


def test_weight_range_asks(chat, app):
    r = chat("harvested 2 to 3 kg from LET-0001")
    assert r.asked == "weight_kg"
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_two_dates_in_one_message(chat, app):
    before = len(app.repo.observations("LET-0001"))
    r = chat("pH 6.2 on LET-0001 yesterday and EC 1.1 today")
    assert "more than one date" in r.text
    assert len(app.repo.observations("LET-0001")) == before


def test_bare_weekday_is_asked(chat, app):
    r = chat("harvested 2 kg from LET-0001 Monday")
    assert r.asked == "date"


def test_fahrenheit_word(chat, app):
    chat("temperature 40 Fahrenheit on LET-0001")
    assert app.repo.observations("LET-0001", kind="temp")[0]["value"] == 4.4


def test_unknown_ec_unit_is_refused(chat, app):
    before = len(app.repo.observations("LET-0001"))
    r = chat("EC 1.1 S/m on LET-0001")
    assert "mS/cm" in r.text
    assert len(app.repo.observations("LET-0001")) == before


def test_ds_per_m_is_accepted(chat, app):
    chat("EC 1.1 dS/m on LET-0001")
    assert app.repo.observations("LET-0001", kind="ec")[0]["value"] == 1.1


# Eighth review round.

def test_failed_treatment_keeps_hold(chat, app):
    chat("resolve BAS-0001")
    chat("I replaced the reservoir but the treatment failed")
    chat("yes")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


def test_readings_for_two_racks_are_refused(chat, app):
    before = len(app.repo.observations("LET-0001"))
    r = chat("pH 6.2 on Rack A1 and EC 2.1 on Rack A2")
    assert "one batch per message" in r.text
    assert len(app.repo.observations("LET-0001")) == before


@pytest.mark.parametrize("text", ["Please check that I harvested 2 kg from LET-0001",
                                  "I was unable to harvest 2 kg from LET-0001",
                                  "We couldn't harvest 2 kg from LET-0001"])
def test_more_non_completed_harvests(chat, app, text):
    chat(text)
    assert app.repo.harvests_for_batch("LET-0001") == []


@pytest.mark.parametrize("text", ["We could split LET-0005 into Rack E1 and Rack E2",
                                  "If the roots look healthy, split LET-0005 into Rack E1 and Rack E2"])
def test_conditional_splits(chat, app, text):
    chat(text)
    assert app.repo.children("LET-0005") == []


def test_reading_range_is_refused(chat, app):
    before = len(app.repo.observations("LET-0001"))
    r = chat("pH 6.2 to 7.4 on LET-0001")
    assert "one exact reading" in r.text
    assert len(app.repo.observations("LET-0001")) == before


def test_mixed_date_formats(chat, app):
    before = len(app.repo.observations("LET-0001"))
    chat("pH 6.2 on LET-0001 on 2026-12-08 and EC 1.1 on Monday")
    assert len(app.repo.observations("LET-0001")) == before


def test_dotted_month(chat, app):
    r = chat("harvested 2 kg from LET-0001 on Dec. 8")
    assert r.asked == "date"
    assert app.repo.harvests_for_batch("LET-0001") == []


# Ninth review round.

@pytest.mark.parametrize("answer", ["The reservoir needs to be replaced",
                                    "I replaced the reservoir but the plants are dying"])
def test_needed_or_adverse_outcome_keeps_hold(chat, app, answer):
    chat("resolve BAS-0001")
    chat(answer)
    chat("yes")
    assert app.repo.get_batch("BAS-0001")["status"] == "ON_HOLD"


def test_polite_conditional_split(chat, app):
    chat("Please split LET-0005 into Rack E1 and Rack E2 if the roots look healthy")
    assert app.repo.children("LET-0005") == []


@pytest.mark.parametrize("text", ["Please record that I was unable to harvest 2 kg from LET-0001",
                                  "I need to check that I harvested 2 kg from LET-0001",
                                  "harvested 2 kg from LET-0001 on Tue",
                                  "harvested 2 kg from LET-0001 on the 8th"])
def test_round9_harvests_never_written_wrongly(chat, app, text):
    chat(text)
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_id_and_other_rack_refused(chat, app):
    before = len(app.repo.observations("LET-0001"))
    r = chat("pH 6.2 on LET-0001 and EC 2.1 on Rack A2")
    assert "one batch per message" in r.text
    assert len(app.repo.observations("LET-0001")) == before


def test_id_and_its_own_rack_is_fine(chat, app):
    assert chat("pH 6.2 on LET-0001 in Rack A1").statuses == ["SUCCESS"]


def test_corrected_reading_is_refused(chat, app):
    before = len(app.repo.observations("LET-0001"))
    r = chat("pH 6.2, sorry pH 7.4 on LET-0001")
    assert "two different pH values" in r.text
    assert len(app.repo.observations("LET-0001")) == before


def test_polite_plain_request_still_works(chat, app):
    assert chat("Could you split LET-0005 into Rack E1 and Rack E2?").statuses == ["SUCCESS"]


# Treatment frames and the impact query through the dialogue manager.

def test_treatment_asks_for_product_then_blocks_harvest(chat, app):
    r = chat("dosed LET-0001")
    assert r.asked == "product" and r.statuses == []
    r = chat("neem oil, 7 day withholding")
    assert r.statuses == ["SUCCESS"] and "neem oil" in r.text and "2026-12-17" in r.text
    t = app.repo.treatments_for_batch("LET-0001")
    assert len(t) == 1 and t[0]["product"] == "neem oil" and t[0]["withholding_days"] == 7
    r = chat("harvested 2 kg from it")
    assert r.statuses == ["BLOCKED"] and "neem oil" in r.text
    assert app.repo.harvests_for_batch("LET-0001") == []


def test_planned_treatment_is_not_recorded(chat, app):
    r = chat("we will spray LET-0002 with neem oil tomorrow")
    assert "hasn't happened yet" in r.text and "[SUCCESS]" not in r.text
    assert r.intent == "batch_status"  # answered from the record instead
    assert app.repo.treatments_for_batch("LET-0002") == []


def test_impact_query_reads_only(chat, app):
    before = len(app.repo.audit_entries())
    r = chat("which batches had readings out of range in the last 14 days?")
    assert r.statuses == ["SUCCESS"] and "LET-0004" in r.text and "BAS-0001" in r.text
    assert "[SUCCESS]" not in r.text  # read-only lookups carry no status tag
    assert len(app.repo.audit_entries()) == before


def test_model_label_does_not_drop_a_plain_slot_answer(app, monkeypatch):
    from tests.test_nlu import _settings
    from hydrotrace.dialogue import DialogueManager
    from hydrotrace.nlu import LLMParser
    p = LLMParser(_settings(), "openai", hybrid=True)
    monkeypatch.setattr(p, "_complete", lambda text: '{"intent": "batch_status"}')
    dm = DialogueManager(app.repo, app.tools, p)
    r = dm.handle("hy", "we sowed a new kale batch from seed lot SL-1006 today")
    assert r.asked == "location"
    r = dm.handle("hy", "Rack D1, NFT channel")
    assert r.statuses == ["SUCCESS"] and "KAL-0001" in r.text

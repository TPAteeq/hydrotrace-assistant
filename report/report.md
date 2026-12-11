[[cover]]

## Abstract

HydroTrace is a command-line conversational assistant that keeps the traceability record for a hydroponic grow room. Growers type what happened in ordinary language, for example "pH 7.4 on LET-0001", "picked 3.5 kg off LET-0001" or "where did H-LET-0004-01 come from?", and the assistant turns this into structured records in SQLite: crop batches, condition observations, harvests, batch splits and an audit log. Its main job is to refuse actions that would corrupt that record. A batch with an unresolved root-rot report cannot be harvested, a recalled seed lot cannot be planted, a pH of 25 is rejected as a typo, and discarding a batch or lifting a food-safety hold waits for an explicit yes.

The system is written in Python using only the standard library. Language understanding is hybrid: a deterministic rule-based parser handles every phrasing it knows, instantly and offline, and when it is unsure the message goes to a small local language model (`{{llm_model}}` on Ollama, CPU only) that proposes the intent. IDs and numbers always come from deterministic extraction, so the model cannot invent a batch ID, and an unreachable model makes the turn fall back to the rules. A frame-based dialogue manager handles multi-turn slot filling, clarification, context carry-over and approvals. Every tool call returns one of five statuses (SUCCESS, BLOCKED, FAILED, SIMULATED, PENDING_APPROVAL), and the reply always shows it.

We evaluated the system with {{pytest}} automated tests, {{scen_total}} scripted conversations replayed {{scen_repeats}} times on fresh databases ({{scen_passed}} of {{scen_total}} pass, {{false_success}} false success claims), and two labelled utterance sets for the parser: {{rule_canon_n}} canonical phrasings (rule parser intent accuracy {{nlu_acc}}, macro F1 {{nlu_f1}}) and {{rule_para_n}} paraphrases, on which the hybrid parser reaches {{hyb_para_acc}} against {{rule_para_acc}} for the rules alone and {{llm_para_acc}} for the model alone. We also ran several rounds of independent code review with a second AI tool and fixed every defect it reproduced.

## 1. Problem definition

### 1.1 Domain and problem

Small and mid-sized hydroponic farms grow leafy greens and herbs in short cycles, often several batches per rack per month. When something goes wrong, such as a root-rot outbreak, a recalled seed lot or a customer complaint, the farm has to answer two questions quickly. Which harvested lots came from the affected batch? And what happened to that batch before harvest? Food traceability rules like the US FDA Food Traceability Rule (21 CFR Part 1, Subpart S) expect exactly this kind of record of critical tracking events.

In practice the record is kept in spreadsheets and notebooks filled in at the end of a shift. Readings get typed into the wrong row, a harvest is logged against a batch that was supposed to be on hold, and splitting a batch across racks breaks the link back to the seed lot. The people who know what happened are standing in the grow room with wet gloves and don't want to fill in a form.

HydroTrace lets growers report events in short sentences. It keeps the lineage intact (harvest to batch to parent batch to seed lot) and enforces the rules that a spreadsheet can't.

### 1.2 Target users

The primary users are growers and shift technicians who log readings, problems and harvests during a shift. Shift leads or supervisors approve discards and lift holds. Quality staff answer trace-back questions ("where did this lot come from?").

### 1.3 Expected benefits

The record is written as events happen, in the same words the grower would use with a colleague. A batch with an open critical issue can't reach a harvest record. A recall can be traced from a harvest lot to its seed lot in one question. The audit log shows every attempted action, including the refused ones.

### 1.4 Scope and boundaries

In Phase I scope: batch registration, readings (pH, EC, temperature, humidity), pest and disease reports, automatic holds, treatments with pre-harvest withholding periods, harvest gating, batch splits with lineage, trace-back queries, an impact query over out-of-range observations, discards and issue resolution with approval, simulated notifications, a label-printer integration that fails honestly when unavailable, a hybrid rule/LLM parser, and a CLI with persistent sessions.

Out of scope for Phase I: sensor feeds, user accounts and roles, retrieval over growing guides, multi-user concurrency and a web interface. All data is synthetic. No real supplier, grower or customer data is used, and no credentials are stored.

### 1.5 Measurable objectives

| Objective | Metric | Target | Phase I result |
|---|---|---|---|
| Understand grower requests | Intent accuracy, canonical set (rule parser / hybrid) | at least 90% | {{nlu_acc}} / {{hyb_canon_acc}} |
| Understand phrasings we did not anticipate | Intent accuracy, paraphrase set (rules / hybrid / model-first) | hybrid at least 80% | {{rule_para_acc}} / {{hyb_para_acc}} / {{llm_para_acc}} |
| Extract the right batch and values | Slot exact-match accuracy (batch ID, weight) | at least 95% | {{slot_batch}} batch ID, {{slot_weight}} weight |
| Complete the use cases | Scripted scenarios passing on every repeat | 100% | {{scen_passed}} of {{scen_total}} |
| Never claim an action that didn't happen | False success claims across all repeats | 0 | {{false_success}} |
| Block unsafe writes | Harvest-rule and plausibility tests passing | 100% | all pass (section 6) |
| Respond fast enough for a CLI | Per-turn latency, rule parser, p95 | under 50 ms | {{lat_p95}} ms |
| Keep model latency off the common path | Share of canonical utterances that reach the model in hybrid mode | under 25% | {{hyb_canon_calls}} of {{hyb_canon_n}} |

### 1.6 Functional requirements

| ID | Requirement |
|---|---|
| FR1 | Register a batch with crop, seed lot and location; reject unknown or recalled seed lots, crop mismatch and occupied racks. |
| FR2 | Log numeric readings with unit conversion and grade them against the crop profile (OK, WARN, CRITICAL); reject physically implausible values. |
| FR3 | Log pest and disease reports, including negative findings ("no aphids"), and put the batch on hold for a critical one. |
| FR4 | Gate harvests on batch status, open critical issues, seed-lot recall, crop age, date, weight and the withholding period of any treatment. |
| FR4a | Log treatments (product, date, withholding period) against a batch. |
| FR4b | Answer which batches had WARN or CRITICAL observations in a look-back window, optionally by rack and reading kind, without writing anything. |
| FR5 | Trace a harvest or batch back through parent batches to the seed lot, listing flagged observations on the way. |
| FR6 | Split a batch into child batches that inherit seed lot and sowing date. |
| FR7 | Discard a batch or resolve critical issues only after explicit confirmation. |
| FR8 | Keep multi-turn context: ask only for missing information, resolve "it" to the batch under discussion, and disambiguate descriptions that match several batches. |
| FR9 | Label every action result as SUCCESS, BLOCKED, FAILED, SIMULATED or PENDING_APPROVAL, and never report success for something that didn't happen. |
| FR10 | Record every attempted write in an audit log, and persist session state across restarts. |
| FR11 | Understand paraphrases with a local language model without changing what the rules allow, with IDs and numbers always taken from the user's words and automatic fallback to the rules when the model is unavailable. |

## 2. Use cases

| ID | Scenario | Example input | Expected behaviour | Success criteria |
|---|---|---|---|---|
| UC1 | Register a batch | "We sowed a new kale batch from seed lot SL-1006 today" | Recognises crop and seed lot, asks only for the location, validates the lot and rack, creates KAL-0001 | Exactly one question; batch row with SL-1006 exists |
| UC2 | Log readings with automatic hold | "pH 7.4 and EC 1.1 on LET-0001", then "can I harvest it?" | Two observations, pH graded CRITICAL, batch ON HOLD; second turn resolves "it" to LET-0001 and explains why it can't be harvested | Two SUCCESS results; status ON_HOLD; no re-asking for the batch |
| UC3 | Ambiguous request and follow-up | "log pH 6.2 for the lettuce", "the second one", "and EC 1.0 as well", "what about its pH history?" | Lists the four lettuce batches, accepts the choice, reuses it for the next two turns | Reading stored on LET-0002; later turns use LET-0002 without asking |
| UC4 | Blocked harvest, resolution with approval, harvest | "harvested 2 kg of basil from BAS-0001", "resolved it by replacing the reservoir...", "yes", "now record a harvest of 2 kg from it" | First harvest BLOCKED with the root-rot reason; resolution waits for yes; harvest then succeeds | No harvest row after the block; one row after resolution |
| UC5 | Trace-back | "where did H-LET-0004-01 come from?" | Harvest, batch, parent batch, seed lot, flagged readings | Full chain shown, including the split parent LET-0003 |
| UC6 | Split with incomplete destinations | "split LET-0005 into Rack E1", then "and Rack E2" | Keeps Rack E1, asks for more, creates two children | Two children with parent LET-0005 |
| UC7 | Discard with approval | "discard BAS-0002", reason, "yes" | Asks for a reason, then PENDING APPROVAL, then DISCARDED | Status only changes after yes |
| UC8 | Treatment with withholding period | "harvested 1.5 kg from LET-0005", "sprayed LET-0001 with neem oil today, 7 day withholding", "can I harvest it?", "dosed it", "potassium bicarbonate, 3 day withholding" | The seeded neem-oil spray on LET-0005 blocks its harvest until 2026-12-14; the new treatment on LET-0001 blocks it until 2026-12-17; a bare product answer fills the open frame | No harvest row for LET-0005; two treatment rows on LET-0001 |
| UC9 | Impact query | "which batches had readings out of range in the last 14 days?", "any pH excursions in Rack A3 this month?" | Lists the WARN EC reading on LET-0004 and the CRITICAL root rot on BAS-0001; the narrowed query finds nothing | Nothing written, no audit row |

The negative and edge cases (NEG1 to NEG6) are in section 6.

## 3. Architecture and design

### 3.1 High-level architecture

[[diagram:architecture]]

The system has five layers, and each has one job. The interface layer (`cli.py`, `app.py`) reads input, calls `HydroTraceApp.chat(session_id, text)` and writes a JSON line per turn to the log. The dialogue layer (`dialogue.py`) decides what the user wants across turns and what to ask next. The language layer (`nlu/`) turns one message into an intent and slots. The tool layer (`tools.py` with `rules.py`) checks business rules and performs writes. The data layer (`repository.py`, `db.py`) holds all SQL and the transaction logic.

The key design decision is that the language layer never decides whether something is allowed. It only works out what the user means. All rules live in the tool layer. Swapping the rule parser for an LLM therefore changes how well the system understands people, not what it lets them do.

### 3.2 Module interfaces

| Module | Main interface | Input | Output |
|---|---|---|---|
| `app.py` | `HydroTraceApp.chat(session_id, text) -> Reply` | raw text | `Reply(text, intent, results, asked, source)` |
| `dialogue.py` | `DialogueManager.handle(session_id, text) -> Reply` | raw text, stored `DialogueState` | reply; updated state saved in the same transaction |
| `nlu/rule_parser.py` | `RuleParser.parse(text, today) -> ParseResult` | text, reference date | `ParseResult(intent, slots, confidence, source, explicit, keyword_at)` |
| `nlu/llm_parser.py` | `LLMParser.parse(text, today) -> ParseResult` | text | same shape; falls back to `RuleParser` on any error |
| `nlu/preprocess.py` | `normalize(text)`, `extract_entities(text, today)` | text | normalised text; slot dictionary |
| `tools.py` | `Coordinator.register_batch`, `log_observation`, `record_harvest`, `harvest_readiness`, `trace`, `batch_status`, `list_batches`, `request_resolution`, `resolve_issues`, `split_batch`, `request_discard`, `confirm_discard`, `notify`, `print_label` | validated slots | `ActionResult(status, action, message, data, reasons)` |
| `rules.py` | `classify_reading`, `find_issues`, `classify_issue`, `harvest_violations`, `split_violations` | batch, readings, text | severity and explanation; list of violations |
| `repository.py` | `transaction()`, CRUD methods, `lineage(batch_id)`, `log_audit`, `save_session` | plain values | plain dicts |
| `responder.py` | `render(ActionResult) -> str` | result | reply text with status tag |

### 3.3 User-to-response pipeline

[[diagram:pipeline]]

A turn goes through these steps.

1. Input guard. Empty input and messages over 1,000 characters get a fixed reply without parsing.
2. Preprocessing. `normalize` applies Unicode NFKC, folds the micro sign, unifies quotes and dashes, collapses whitespace and fixes common typos ("letuce", "harvst").
3. Entity extraction. Regular expressions pull out harvest IDs first (so H-LET-0004-01 is not also read as batch LET-0004), then batch IDs, seed lots, crop, locations with source and destination roles, readings with unit conversion, weight, date, pest and disease terms with negation handling, references such as "it", ordinals and free-text tails for reasons and messages.
4. Intent classification. The rule parser checks yes/no first, then negated commands ("do not split ..."), then an ordered list of keyword patterns. If nothing matches, it falls back on what the entities imply (a reading means logging, a harvest ID means tracing). In hybrid mode the result is used as it stands when the rules are confident; otherwise the message goes to the model, which returns the intent and free-text slots (section 3.7).
5. Dialogue management. A pending approval is answered or cancelled. An unfinished frame is continued if the message answers its question, or dropped with a note if the user started something else. A question about a write ("Have you harvested ...?") is answered from the record and never executed. Then the batch is resolved from an explicit ID, a crop and location description, or the remembered batch, and the manager asks for any missing slot.
6. Tool execution. The `Coordinator` runs the call inside a savepoint, checks the rules, writes and audits.
7. Response. `responder.render` produces the reply with its status tag. Any notes ("Using LET-0001 from earlier") are prepended so the user can see which context was used.
8. Commit and log. Session state is saved in the same transaction as the writes, the turn commits, and a JSON line is appended to `logs/turns.jsonl`.

### 3.4 Data model and data flow

[[diagram:er]]

`seed_lots` holds supplier lots and their recall status. `batches` references a seed lot and, after a split, its parent batch. `observations` holds readings, issues and negative findings with a severity, plus the resolution text and date once a critical issue is resolved. `treatments` holds each product applied to a batch with its date and withholding period in days. `harvests` references the batch, and harvest IDs encode the batch (`H-LET-0004-01`). `audit_log` records every attempted write with its status, including BLOCKED and FAILED attempts. `sessions` stores the JSON-serialised dialogue state per session ID.

Data flows one way for writes: text to slots to a tool call to a repository method to SQLite. Reads for trace-back go the other way: `lineage()` walks `parent_batch_id` upward, and the tool attaches the seed lot and every WARN or CRITICAL observation along the chain.

### 3.5 Dialogue state and context design

[[diagram:states]]

`DialogueState` holds the current batch (for "it" and follow-ups), the last harvest (for "print a label for it"), the open frame (`intent`, filled `slots`, the slot being `asking`ed for), candidate batches when a description is ambiguous, a pending approval and the last ten turns. It is stored as JSON in the `sessions` table at the end of every turn, inside the same transaction as the turn's writes.

The design follows the frame-based approach that goes back to GUS (Bobrow et al., 1977) and is described in Jurafsky and Martin's chapter on dialogue systems. Each intent has a frame with required slots, and the system asks for the first missing one. Several refinements came out of testing:

- Answers merge into the frame, so the user never repeats what they already said. Saying "cancel" or "no" drops the frame.
- A reply counts as a new request rather than an answer when it carries data that belongs to another intent (a pH reading while we are waiting for a harvest batch), matches an explicit command keyword, or is phrased as a question that doesn't answer the slot.
- Remembered context is used only when the user gave no description at all and we haven't already asked. A description that matches nothing ("Rack Z9") is never silently replaced by the remembered batch. Uncertain choices ("not sure whether it was LET-0004") are not accepted.
- Discard and issue resolution are two-step. The approval stores the exact observation IDs shown to the user, so a problem reported between the request and the yes stays open and keeps the hold.

### 3.6 Technology decisions

| Decision | Chosen | Alternatives considered | Reason and trade-off |
|---|---|---|---|
| Language | Python 3.9+, standard library only | Python with Rasa, LangChain | Runs on BITS Prayogshala or any laptop with no install step. We write more code ourselves, which suits an assignment that assesses original code. |
| Storage | SQLite with foreign keys, CHECK constraints, savepoints | JSON files, PostgreSQL | Real transactions and constraints with zero setup. Single writer per file, which is fine for a CLI and is a Phase II limit. |
| Interface | CLI (REPL plus `--once`) and a Python API | Streamlit, FastAPI | Matches the suggested stack for Group 52. Easy to script for tests and demos. No GUI. |
| Rule NLU | Hand-written rules and regexes | spaCy NER, fine-tuned classifier | Deterministic, explainable, offline and fast (sub-millisecond). Limited to phrasings we anticipated. |
| Hybrid NLU (default) | Rules gate; local LLM (`{{llm_model}}` on Ollama, CPU) only for messages the rules are unsure about; IDs and numbers from the rules | Rules only; model for every message; hosted API | Keeps the rule parser's accuracy and latency on known phrasings, extends coverage to paraphrases, no key and no data leaves the machine. A 3B model on a CPU adds seconds on the turns that reach it and is not fully deterministic. |
| Model-first NLU (comparison) | Same model for every message, same validation and fallback | - | Measured side by side with the hybrid (section 6.5): a few more paraphrases understood, but slower on every turn and less accurate on known phrasings. Kept as a switch for the report, not used by default. |
| Response generation | Templates per action | LLM-written replies | The reply must state exactly what happened and with which status. Templates can't hallucinate a success. They read less naturally. |
| Safety model | Rules in the tool layer; two-step approvals; status taxonomy | Prompt instructions to an LLM | Rules in code are testable and can't be talked around. |

### 3.7 How the hybrid parser works

`LLMParser` always runs the rule parser first. In hybrid mode (`HYDRO_NLU_BACKEND=hybrid`, the default) the rule result is final when `rules_confident()` holds: a command keyword matched, the message is a yes or no, a reading or problem was found (which implies logging), or the message has fewer than four words (an ID or "the second one" is an answer to a question, not a new request). Only the remaining messages are sent to the model, with a short system prompt that lists the intents, gives one-line rules of thumb and seven worked examples, and asks for one JSON object. For a local Ollama it calls `POST /v1/chat/completions` with `response_format` set to `json_object`, temperature 0, a fixed seed and a 200-token limit; for Anthropic it calls the Messages API. Both use `urllib`, so there is no SDK dependency. `openai` and `anthropic` as backend values skip the gate and ask the model for every message; they exist so the modes can be compared.

The model's reply is used for the intent and for free-text slots only (reason, resolution, notification text, product), and each free-text slot is kept only for the intent it belongs to, because a small model fills every field with something. Batch IDs, harvest IDs, seed lots, readings, weights and dates are taken from `extract_entities` on the user's own words. Yes/no answers and negated commands are always taken from the rule parser. If the model answers `unknown`, the rule guess is kept. Any network error, timeout, non-JSON reply, unknown intent or unexpected response shape makes that turn fall back to the rule parser, and the turn log records the parser source (`rule`, `llm:openai`, `llm:openai(over-rule)`, `rule(llm-unsure)`, `rule-fallback`). The gate and the fallbacks are covered by tests with mocked replies; `tests/test_live_ollama.py` exercises the real model and skips itself where there is none.

## 4. Implementation

### 4.1 Repository layout and startup

```text
hydrotrace-assistant/
  src/hydrotrace/      app.py cli.py config.py db.py dialogue.py repository.py
                       responder.py rules.py seed.py tools.py
    nlu/               preprocess.py rule_parser.py llm_parser.py
  tests/               test_repository.py test_nlu.py test_rules_tools.py test_dialogue.py test_live_ollama.py
  scripts/             run_scenarios.py evaluate_nlu.py build_report.py
  data/scenarios/      scenarios.json        data/eval/   nlu_eval.jsonl nlu_paraphrases.jsonl
  evidence/            transcripts/ screenshots/ scenario_results.* nlu_eval.*
  docs/  report/  README.md  CONTRIBUTIONS.md  STREAM_LINK.txt  requirements.txt  .env.example
```

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip && pip install -r requirements.txt && pip install -e .
ollama pull qwen2.5:3b             # once; the hybrid parser needs a local Ollama
python -m hydrotrace --seed        # load the synthetic farm and start chatting
python -m pytest                   # run the test suite (the live Ollama test skips itself without a model)
python scripts/run_scenarios.py --repeats 5
python scripts/evaluate_nlu.py --backends rule,hybrid,openai
```

The brief asks for development and testing on BITS Prayogshala. It was not available when we produced the final evidence, so the commands below were run on a team member's laptop (macOS, Python 3.9, Ollama with qwen2.5:3b). The terminal images are rendered from the commands' real output, with the typed inputs shown after each `you>` prompt. Kanakala Vighnesh's segment of the video (02:07 to 05:34) runs the repository tests and the scenario runner in JupyterLab on BITS Prayogshala.

[[screenshot:startup.png|Application startup on a team member's laptop (`python -m hydrotrace --seed`, hybrid parser with qwen2.5:3b)]]

**Runs on BITS Prayogshala.** Kanakala Vighnesh cloned the repository into a Prayogshala JupyterLab workspace (Linux, Python 3.12.3), installed `requirements.txt` and ran the data-layer tests, a trace-back, the scenario runner and a direct constraint check. These screenshots were taken at 19:05 on 11 December 2026, before commit 44b2827 (19:13) added dialogue support for treatments and the impact query. At that point UC8 and UC9 failed in the scenario runner (13 of 15 passing), and the runner counted 5 turns where an expected SUCCESS was missing. The same runner on the final commit passes 15 of 15 with no false success claims (section 6.2).

[[screenshot:prayogshala_tests_trace.png|BITS Prayogshala: setup, `tests/test_repository.py` (20 passed) and a trace-back from H-LET-0004-01 to its seed lot]]

[[screenshot:prayogshala_scenarios_early.png|BITS Prayogshala at 19:05, on the commit before UC8/UC9 dialogue support: trace-back, a blocked split and the scenario runner (13 of 15)]]

[[screenshot:prayogshala_db_schema.png|BITS Prayogshala: `db.py` schema (audit log, sessions, indexes) and `connect()` with foreign keys on]]

[[screenshot:prayogshala_repository.png|BITS Prayogshala: `Repository.transaction()` with nested savepoints and rollback]]

[[screenshot:prayogshala_scenarios_json.png|BITS Prayogshala: `data/scenarios/scenarios.json`, the 15 scripted scenarios]]

### 4.2 Synthetic demo farm

`seed.py` loads six seed lots (one recalled), eight batches and a handful of readings, relative to the current date, so the demo behaves the same on any day. The cases it sets up are a mature lettuce batch (LET-0001), a young one (LET-0002), a split parent LET-0003 with children LET-0004 and LET-0005 (LET-0005 sprayed with neem oil three days ago, so inside its seven-day withholding period), a basil batch on hold for root rot (BAS-0001), a basil batch from the recalled lot (BAS-0002) and a closed spinach batch. `HYDRO_TODAY` pins the date for reproducible transcripts.

### 4.3 Notable implementation details

Rules (`rules.py`). Crop profiles give pH, EC and temperature bands and the minimum days to harvest for six crops. A reading outside its band is WARN, and beyond a margin it is CRITICAL. Values outside physical limits (pH 0 to 14, for example) are rejected. `harvest_violations` also checks every treatment on the batch: if the harvest date is before the application date plus the withholding period, the harvest is refused and the reply names the product and the first allowed date. `find_issues` separates reported pest and disease terms from ruled-out ones. A term counts as ruled out only with explicit absence wording ("no aphids", "ruled out root rot", "root rot is not present"). Hedged or uncertain wording ("cannot exclude", "possible", "still") is treated as a sighting, because for a food-safety hold a false alarm is cheaper than a missed problem.

Tools (`tools.py`). The `_guarded` decorator runs each tool call inside a savepoint. A database error rolls the call back and returns FAILED with "nothing was saved". If an external system had already acted (the printer accepted a label), the reply says so and tells the user not to repeat it.

Transactions (`repository.py`). The connection runs in autocommit mode. `transaction()` opens `BEGIN` at depth 0 and `SAVEPOINT spN` below it. COMMIT and RELEASE happen inside the `try`, so a failure while finalising also rolls back, and a failed rollback escalates past the per-tool handler so the whole turn is undone.

Error handling. No path in the CLI can crash the session. Bad input gets a fixed reply, tool errors become FAILED results, and an unexpected exception is caught at the REPL, where the turn has already been rolled back.

[[screenshot:tests.png|Test suite run on a team member's laptop, live model test included]]

## 5. Conversation transcripts

These transcripts are generated by `scripts/run_scenarios.py` on a fresh database with the date pinned to 2026-12-10. They are copied verbatim from `evidence/transcripts/`.

[[transcripts:UC1,UC2,UC3,UC4,UC5,UC6,UC7,UC8,UC9]]

[[screenshot:demo_session.png|Live session on a team member's laptop showing UC3, UC4 and part of UC8]]

## 6. Testing and evaluation

### 6.1 Metrics and why we chose them

| Metric | Definition | Why it matters here |
|---|---|---|
| Scenario pass rate | A scripted conversation passes only if every turn has the expected status tags, the expected question, the expected reply fragments, and the database matches afterwards, on every one of {{scen_repeats}} repeats | Tests whole use cases, including multi-turn context, not single utterances |
| False success claims | Replies that say [SUCCESS] without a successful tool call, plus runs where a turn reported SUCCESS but the database check failed | The assignment requires that success is never claimed falsely. Any non-zero value is a defect. |
| Intent accuracy and macro F1 | On {{rule_canon_n}} canonical utterances written with the patterns, and {{rule_para_n}} paraphrases written to be unlike them; each parser mode is scored on both | Shows how well each mode understands known and unanticipated phrasing. Macro F1 weights rare intents equally. |
| Model calls and latency per mode | How many utterances reached the model, and p50/p90 parse latency, per mode and set | Shows what the hybrid gate buys: model latency only on the turns that need it |
| Slot exact-match accuracy | Batch ID, seed lot, weight and readings compared exactly | A wrong number or ID is worse than a missed one, so partial credit makes no sense |
| Per-turn latency | Wall-clock time of `chat()`, p50/p95/max over {{lat_samples}} turns | A grower is waiting at the terminal |

### 6.2 Scenario tests (expected vs actual)

[[table:scenarios]]

Result: {{scen_passed}} of {{scen_total}} scenarios passed on every repeat, {{scen_turns}} turns in total, {{false_success}} false success claims. Per-turn latency with the rule parser was p50 {{lat_p50}} ms, p95 {{lat_p95}} ms, max {{lat_max}} ms ({{python}}, {{platform_short}}).

The six negative and edge cases cover the cases the assignment asks for. NEG1 is an invalid input (pH 25 rejected, nothing stored). NEG2 is incomplete or wrong information (an unknown batch ID, then recovery on the next turn without losing the weight). NEG3 is an unavailable tool (the label printer reports FAILED and never "printed"). NEG4 is an operation refused by a rule (recalled seed lot). NEG5 is empty and nonsense input. NEG6 is a simulated action, clearly labelled.

[[screenshot:scenarios.png|Scenario runner output on a team member's laptop]]

### 6.3 Conversational quality

| Quality | How it is handled | Evidence |
|---|---|---|
| Ambiguous requests | A description that matches several batches gets a numbered list. An uncertain answer is not accepted. | UC3; `test_ambiguous_crop_triggers_clarification`, `test_uncertain_id_is_not_a_choice` |
| Appropriate clarification | Only the first missing slot is asked for, with an example. Split asks for more destinations and says what it already has. | UC1, UC6 |
| Context retention | "it", "its" and follow-ups use the current batch and say which one ("Using LET-0002 from earlier"). Context updates after a trace. | UC2, UC3; `test_trace_updates_batch_context` |
| Not re-asking supplied information | Answers merge into the open frame. A conflicting description asks which batch rather than overwriting. | UC1, NEG2; `test_conflicting_location_asks_instead_of_writing` |
| Responding when it can't help | BLOCKED lists every reason, FAILED says nothing was saved, unknown input gets examples, and a question about an action is answered from the record instead of being executed. | NEG1 to NEG6; `test_questions_never_write` |

### 6.4 Unit and integration tests

The suite has {{pytest}} tests split by module owner: repository and transactions, NLU, rules and tools, and dialogue. Besides the normal cases, it includes a regression test for every defect found in review (section 6.6). Examples are audit failures rolling back a harvest, a failed COMMIT leaving the connection usable, negated commands, numbers like ".5 kg" and "1e3 g", and approvals that don't cover issues reported later.

### 6.5 NLU evaluation

[[table:nlu_intents]]

[[table:nlu_slots]]

The tables above are the rule parser on the canonical set. Its only misclassified utterance is "Morning pH check on LET-0004 came back 6.0". The value sits too far from the word "pH" for the pattern, so the parser reads it as a status request. The failure is safe, because the assistant shows the batch instead of storing a wrong value, but the reading is lost. The canonical set was written by the same team that wrote the patterns, so these figures are optimistic for real growers' phrasing. That is why the paraphrase set exists.

Parser modes compared (`evidence/nlu_eval_modes.md`, model `{{llm_model}}` on a CPU, date pinned):

| Mode | Canonical ({{rule_canon_n}}): intent acc | Paraphrases ({{rule_para_n}}): intent acc | Paraphrases: p50 latency | Model calls (canonical + paraphrases) |
|---|---|---|---|---|
| rule | {{rule_canon_acc}} | {{rule_para_acc}} | {{rule_para_p50}} ms | 0 |
| hybrid | {{hyb_canon_acc}} | {{hyb_para_acc}} | {{hyb_para_p50}} ms | {{hyb_canon_calls}} + {{hyb_para_calls}} |
| model-first | {{llm_canon_acc}} | {{llm_para_acc}} | {{llm_para_p50}} ms | {{llm_canon_calls}} + {{llm_para_calls}} |

The hybrid keeps the rule parser's result on the canonical set, because the rules decide every utterance they are confident about, and recovers most of the paraphrases the rules miss while sending only a minority of messages to the model. Model-first understands a few more paraphrases, but it pays the model's latency on every turn and loses accuracy on the canonical set, because a 3B model occasionally relabels an exact phrasing the rules get right ("latest readings for SPI-0001" became a new reading). For a grower typing mostly known phrasings, the hybrid is the better trade. The remaining hybrid misses are sentences where an explicit keyword matched with another meaning ("readings gone bad" is read as a readings request), which the gate trusts by design, and genuinely ambiguous paraphrases. A 3B model on a CPU is not fully deterministic between runs even at temperature 0 with a fixed seed; the paraphrase figures move by a sentence or two from run to run. A larger set collected from other people is planned for Phase II.

### 6.6 Independent code review

We used OpenAI's Codex CLI (read-only mode) as a second reviewer that had not seen our design reasoning. We asked it to find correctness bugs and to reproduce each one with a concrete input before reporting it. {{review_summary}} Each finding became a regression test before it was fixed. The most important fixes were these:

- Each tool call and its audit row became one savepoint, so "nothing was saved" is always true when it is said.
- Lifting a hold became a two-step approval tied to specific observation IDs.
- A question about a write is never executed.
- Number extraction only accepts whole numeric tokens.
- Clean findings need explicit absence wording.
- Remembered context is never used once the user has given a description or been asked which batch.

## 7. Limitations and known defects

The rule parser only knows the phrasings and units we wrote patterns for. Readings with the value far from their label are missed (see 6.5). Dates must be ISO, "today", "yesterday", "last night", "the day before yesterday" or "N days ago"; weekdays, month names and "last week" are asked again. EC is accepted in mS/cm, uS/cm, dS/m and mmho/cm, and other units such as ppm are refused. These refusals are safe but cost the grower an extra turn.

The model has only been evaluated on our own two small sets, and its answers vary slightly between runs on a CPU. In hybrid mode an explicit rule match is trusted even when the sentence meant something else ("keep off harvest for a week" is read as a harvest request); the model closes part of the paraphrase gap, not all of it. Withholding periods are whatever the grower states; the assistant does not know product labels.

Crop target ranges are approximate textbook values (Resh, 2012), not an agronomist's profile for a specific farm.

There is no authentication. Anyone at the terminal can approve a discard or lift a hold. Approvals are per session, not per role.

One SQLite file supports one writer at a time. This suits a CLI, not a shared server.

Notifications are simulated. The label printer integration posts JSON to a configured URL, and there is no real printer in the test setup.

Several decisions rest on hand-written heuristics rather than a model. These include whether a reply answers the question or starts a new request, whether a message reports something done or only planned or asked about, and whether a disease is present or ruled out. Each review round in 6.6 found new phrasings that slipped past them, and we fixed every one, but we can't claim the list is complete. The design choice that limits the damage is that every uncertain case falls back to asking again or doing nothing, and that lifting a hold or discarding a batch always needs an explicit yes.

## 8. Phase II plan

Following the Group 52 brief, Phase II will add simulated sensor feeds (pH, EC and temperature streams with drift and alerts, feeding the same observation and impact-query path), batch analytics (yield per seed lot, time-to-harvest, issue and treatment rates), retrieval over growing and disease-management guides with cited answers (including product withholding periods), and real notification tools with role-based approval for discards and hold releases. We also plan to measure the hybrid parser on a larger, externally written evaluation set and to let the model propose clarification questions when the rules and the model disagree.

## 9. Individual contributions

[[table:contributions]]

Each member's files, functions, design choices, challenge and resolution are described in `CONTRIBUTIONS.md` in the repository. The fourth registered member, Pradhumn Singh, did not take part in the assignment; the business rules and tools originally allocated to him were taken over by Kothalanka Suketh, and the scenario runner by Kanakala Vighnesh.

### Individual contribution declaration

We declare that the identified contributions are accurate, code and evaluation evidence are authentic, AI assistance is disclosed, and every member can explain and reproduce their own work. Each member below has confirmed this declaration.

| Member | Registration no. | Owned source files / tasks | Commit IDs / evidence | Signature / date |
|---|---|---|---|---|
| Kothalanka Suketh | 2025aa05204 | `nlu/`, `responder.py`, `rules.py`, `tools.py`, `config.py`, `scripts/evaluate_nlu.py`, `data/eval/`, NLU and rules tests | 6171748, 170649b, 66a7427, 217fa8b, 5358b79 (PR #1); video 05:34-11:26 | Kothalanka Suketh, 11 December 2026 |
| Kanakala Vighnesh | 2025ab05037 | `db.py`, `repository.py`, `seed.py`, `scripts/run_scenarios.py`, `data/scenarios/`, CI, repository tests | 724ee80, 51db035, d581bd5, e69a71f, 01f833d, 4e7c9c7, c25d5b8; video 02:07-05:34 | Kanakala Vighnesh, 11 December 2026 |
| Mohammed Ateequddin (coordinator) | 2025ab05144 | `dialogue.py`, `app.py`, `cli.py`, `scripts/build_report.py`, report, evidence, dialogue tests | 6ece34a, 412525b, 44b2827, d28e727, 4e4f0ee, 5067c25; video 00:00-02:07, 11:26-15:06 | Mohammed Ateequddin, 11 December 2026 |
| Pradhumn Singh | - | No contribution received | - | - |

## 10. Use of AI tools

We used Claude Code (Anthropic) to generate the first version of the source code, tests, scenario scripts, README and this report from our design brief for the Group 52 topic. Two first versions were written independently by two members; the team compared them and merged the stronger parts: the dialogue manager, transaction handling, rules gate and evidence pipeline from one, and the hybrid rule/LLM parser, the treatment and withholding rule, the impact query, the paraphrase evaluation and the CI workflow from the other. We used OpenAI Codex CLI as an independent code reviewer over several rounds (section 6.6). The local language model used at runtime is `{{llm_model}}` through Ollama; it classifies intents and never writes data. Each member has reviewed, run and tested the module they are credited with, and can explain and modify it. Changes members made after the AI-generated first version are visible in the commit history. Design decisions, the scope and the evaluation targets are the team's own.

## 11. Links

GitHub repository (tag `assignment-1`): [[link:github]]

Microsoft Stream recording: [[link:stream]]

## 12. References

1. Resh, H. M. (2012). *Hydroponic Food Production* (7th ed.). CRC Press.
2. U.S. Food and Drug Administration. *Requirements for Additional Traceability Records for Certain Foods* (Food Traceability Rule), 21 CFR Part 1, Subpart S.
3. Bobrow, D. G., Kaplan, R. M., Kay, M., Norman, D. A., Thompson, H., and Winograd, T. (1977). GUS, a frame-driven dialog system. *Artificial Intelligence*, 8(2), 155-173.
4. Jurafsky, D., and Martin, J. H. *Speech and Language Processing* (3rd ed. draft), chapter on chatbots and dialogue systems. https://web.stanford.edu/~jurafsky/slp3/
5. SQLite documentation: SAVEPOINT, RELEASE and ROLLBACK TO. https://www.sqlite.org/lang_savepoint.html
6. Python documentation: `sqlite3`, transaction control. https://docs.python.org/3/library/sqlite3.html
7. Anthropic. Messages API reference. https://docs.anthropic.com/en/api/messages
8. Ollama. OpenAI compatibility. https://github.com/ollama/ollama/blob/main/docs/openai.md
9. Qwen Team (2024). Qwen2.5 Technical Report. https://arxiv.org/abs/2412.15115

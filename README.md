# HydroTrace: hydroponic crop-batch traceability assistant

BITS Pilani WILP, Conversational AI (S1-26_AIMLCZG521), Assignment 1 Phase I, Group 52.

HydroTrace is a chat assistant for the people who run a hydroponic grow room. Growers tell it what happened in plain English ("pH 7.4 on LET-0001", "picked 3.5 kg off LET-0001", "sprayed LET-0001 with neem oil, 7 day withholding", "where did H-LET-0004-01 come from?") and it keeps the traceability record in SQLite. It also refuses things that would break that record. A batch with an open root-rot report can't be harvested, neither can one still inside a spray's withholding period, a recalled seed lot can't be planted, and discarding a batch or lifting a hold waits for an explicit yes. Questions and plans ("have we harvested LET-0001?", "I'll harvest it tomorrow") are answered from the record and never written.

Language understanding is hybrid. A deterministic rule parser handles every phrasing it knows, instantly and offline. When it is unsure, the message goes to a small local language model (`qwen2.5:3b` on [Ollama](https://ollama.com), CPU only, no key, no data leaving the machine), which proposes the intent. IDs and numbers always come from the rules, so the model can never invent a batch ID, and if the model is down the rules carry on alone.

All data in this repository is synthetic. There are no real suppliers, growers or customers.

## What it does

| Use case | Example input | What happens |
|---|---|---|
| UC1 Register a batch | `new kale batch from seed lot SL-1006` | Asks only for what's missing (location), checks the seed lot and rack, creates `KAL-0001` |
| UC2 Log readings and problems | `pH 7.4 and EC 1.1 on LET-0001` | Grades each reading against the crop profile; a CRITICAL reading puts the batch ON HOLD |
| UC3 Ask about a batch | `log pH 6.2 for the lettuce` then `the second one` | Asks which lettuce batch, remembers the answer for later turns ("what about its pH?") |
| UC4 Record a harvest | `harvested 2 kg from BAS-0001` | Checks status, open issues, crop age, seed-lot recall and withholding periods before saving; otherwise `[BLOCKED]` with reasons. Lifting the hold (`resolved it by replacing the reservoir`) needs a `yes` |
| UC5 Trace lineage | `where did H-LET-0004-01 come from?` | Harvest to batch to parent batch to seed lot, with every WARN/CRITICAL reading on the way |
| UC6 Split a batch | `split LET-0005 into Rack E1 and Rack E2` | Children keep the parent's seed lot and sowing date |
| UC7 Discard a batch | `discard BAS-0002` | Asks for a reason, then waits for `yes` (`[PENDING APPROVAL]`) |
| UC8 Log a treatment | `sprayed LET-0001 with neem oil, 7 day withholding` | Records the product and its pre-harvest interval; harvests of that batch are `[BLOCKED]` until the interval has passed |
| UC9 Impact query | `which batches had readings out of range in the last 14 days?` | Lists every WARN/CRITICAL observation in the window with its batch and rack, optionally narrowed to a rack or a reading kind |

Every action reply starts with one of five tags, and the assistant never claims something happened when it didn't:

`[SUCCESS]` saved. `[BLOCKED]` a business rule refused it and nothing was saved. `[FAILED]` something broke (database error, printer offline) and nothing was saved. `[SIMULATED]` there is no real integration in Phase I (notifications). `[PENDING APPROVAL]` waiting for the user's yes or no.

## Architecture

```
user text
   │
   ▼
cli.py / app.py ── HydroTraceApp.chat(session_id, text) -> Reply      (turn log: logs/turns.jsonl)
   │
   ▼
dialogue.py  DialogueManager ── loads/saves DialogueState (sessions table)
   │   slot filling, clarification questions, context carry-over,
   │   disambiguation, pending approvals, question-vs-write guard
   ├──► nlu/  RuleParser always runs first (preprocess.py: normalise, fix typos, extract IDs,
   │          readings, weights, dates, products, windows). LLMParser in hybrid mode asks the
   │          model (Ollama / Claude) only when the rules are unsure; IDs and numbers stay regex-only.
   │
   ├──► tools.py  Coordinator ── every write goes through here and returns an ActionResult
   │        │      (SUCCESS / BLOCKED / FAILED / SIMULATED / PENDING_APPROVAL), all audited
   │        └──► rules.py  crop profiles, severity bands, harvest gate incl. withholding periods
   │
   ├──► repository.py ── all SQL; lineage walk; flagged-observation window; audit log; sessions
   │        └──► db.py  SQLite schema with foreign keys and CHECK constraints
   │
   └──► responder.py ── turns ActionResults into the reply text with status tags
```

The language layer (NLU) works out what the user means. It never decides whether something is allowed. Rules live in `rules.py` and `tools.py`, so swapping the rule parser for an LLM changes how well we understand people but not what the system lets them do. The LLM never supplies IDs or numbers either. Those come only from regexes run on the user's own words, so a hallucinated batch ID can't reach the database.

More detail, with diagrams, is in [`docs/architecture.md`](docs/architecture.md) and the report.

### NLU: why hybrid

| Mode (`HYDRO_NLU_BACKEND`) | What decides | Strength | Weakness |
|---|---|---|---|
| `rule` | Regex patterns only | Exact on known phrasings, sub-millisecond, offline, reproducible | Misses paraphrases the patterns were not written for |
| `hybrid` (default) | Rules when confident (a command keyword matched, a yes/no, a reading present, or a message too short to be a new request); otherwise the model | Keeps the rule parser's accuracy and speed on known phrasings, extends coverage to paraphrases, pays model latency only on those turns | Trusts an explicit rule match even when the sentence meant something else |
| `openai` / `anthropic` | Model for every message, rules as fallback | Best coverage of unusual phrasing | Slower on every turn; a 3B model occasionally relabels an exact phrasing |

Whatever the model says, the regex layer wins for yes/no and negated commands, free-text slots are only kept for the intent they belong to, and tools still verify that every ID exists. A model that is unreachable, times out or returns bad JSON makes that one turn fall back to the rules, and the turn log records it (`parser=rule-fallback`).

## Prerequisites

Python 3.9 or newer. The app uses only the standard library; `pytest` is needed for the tests and `reportlab` to rebuild the report PDF.

For the hybrid parser (the default) you need [Ollama](https://ollama.com) running locally with the model pulled:

```bash
ollama pull qwen2.5:3b
```

Without Ollama the assistant still works: the banner says the model is unreachable and every turn uses the rule parser. `HYDRO_NLU_BACKEND=rule` turns the model off explicitly. An Anthropic key (`anthropic` backend) is optional and was not used for the Phase I evidence.

## Setup

```bash
git clone https://github.com/TPAteeq/hydrotrace-assistant.git
cd hydrotrace-assistant
python3 -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
pip install -e .            # makes `hydrotrace` and `python -m hydrotrace` available
cp .env.example .env        # optional, only needed to change backend, model or paths
```

## Run

```bash
python -m hydrotrace --seed           # reset to the synthetic demo farm and start chatting (hybrid parser)
python -m hydrotrace                  # continue with the existing database
python -m hydrotrace --backend rule   # rules only, no model
python -m hydrotrace --backend openai # model first for every message (Ollama)
python -m hydrotrace --session demo1  # reuse a session ID to resume a conversation
python -m hydrotrace --once "where did H-LET-0004-01 come from?"
```

Without `pip install -e .`, prefix commands with `PYTHONPATH=src`.

Inside the chat, `help` lists examples, `:state` prints the dialogue state, `:reset` clears it and `:quit` exits. Set `HYDRO_TODAY=2026-12-10` to pin the date, which makes replies match the recorded transcripts exactly. The first model call after Ollama starts loads the model and takes 30 to 60 seconds on a CPU; later calls take a few seconds. Warm it up before a demo with `python -m hydrotrace --once "is LET-0001 ready to harvest"`.

### Example session

```text
you> pH 7.4 and EC 1.1 on LET-0001
bot> [SUCCESS] Logged pH 7.4 on LET-0001 (observation #14). Severity CRITICAL: above target 5.5-6.5 by 0.90.
     LET-0001 is now ON HOLD. Harvests are blocked until the issue is resolved.
     [SUCCESS] Logged EC 1.1 mS/cm on LET-0001 (observation #15). Severity OK: within target 0.8-1.2.
you> can I harvest it?
bot> (Using LET-0001 from earlier in our conversation.)
     LET-0001 is not ready to harvest:
       - batch status is ON_HOLD, only ACTIVE batches can be harvested
       - unresolved critical observation(s): #14 pH 7.4
you> we pulled 3.5 kg off LET-0002 this morning          <- no pattern for "pulled off": the model decides
bot> [BLOCKED] Harvest NOT recorded.
       - batch is 18 days old, lettuce needs at least 30
```

## Tests and evaluation

```bash
python -m pytest                                        # unit, integration and regression tests (+1 live test, skipped without Ollama)
python scripts/run_scenarios.py --repeats 5             # 15 scripted conversations -> evidence/
python scripts/evaluate_nlu.py                          # rule parser on the 66 canonical utterances -> evidence/nlu_eval.*
python scripts/evaluate_nlu.py --backends rule,hybrid,openai   # all three modes on both sets -> evidence/nlu_eval_modes.*
```

`run_scenarios.py` replays each conversation on a fresh in-memory database, checks the reply text, the status tags and the database afterwards, and writes a transcript per scenario to `evidence/transcripts/`. `evaluate_nlu.py` scores intent accuracy, macro F1, slot exact-match and latency on two labelled sets: 66 canonical utterances written with the patterns, and 24 paraphrases written to be unlike them.

Current results (Python 3.9, Ollama on an Apple Silicon laptop, date pinned to 2026-12-10):

| Check | Result |
|---|---|
| `python -m pytest` | 248 offline tests pass; the live Ollama test passes when the model is reachable |
| Scenarios | 15 of 15 pass on all five repeats, 0 false success claims |
| Rule parser, canonical set | 65 of 66 intents (98.5%), macro F1 0.993, batch IDs 100% (`evidence/nlu_eval.md`) |

| NLU mode | Canonical (66): intent acc | Paraphrases (24): intent acc | p50 latency on paraphrases | Model calls (66 + 24) |
|---|---|---|---|---|
| `rule` | 0.985 | 0.417 | 0 ms | 0 |
| `hybrid` (default) | 0.985 | 0.792 | 0.34 s | 1 + 13 |
| `openai` (model-first) | 0.894 | 0.875 | 0.71 s | 66 + 24 |

Full tables, per-mode sources and every misclassified sentence are in `evidence/nlu_eval_modes.md`.

The three-mode table is the argument for the hybrid design: the hybrid keeps the rule parser's result on the canonical set, understands 19 of the 24 paraphrases where the rules alone get 10, and calls the model on 14 of 90 messages. Model-first catches two more paraphrases but waits on the model for every turn and drops to 0.894 on the canonical set, because the small model occasionally relabels an exact phrasing ("latest readings for SPI-0001" became a new reading). A 3B model on a CPU is not fully deterministic between runs even at temperature 0, so the paraphrase figures move by a sentence or two from run to run. An earlier run on a slower CPU-only machine scored 0.833 (hybrid) and 0.917 (model-first) on the paraphrases, with p50 latencies of 4.5 s and 6.9 s.

The code was also reviewed over several rounds with OpenAI's Codex CLI acting as an independent reviewer. Every defect it reproduced has a regression test in `tests/`; the review outputs are in `evidence/code_review/`.

`python scripts/build_report.py` rebuilds the report PDF from `report/report.md`, pulling every number from the evidence files.

## Data layer, scenario runner and CI

### Demo data (`seed.py`)

`python -m hydrotrace --seed` resets the database and loads a synthetic demo farm: seed lots (one of them recalled), batches in several racks, a split batch, readings, an open root-rot issue, two harvests and one treatment (LET-0005, neem oil, 7-day withholding). `seed_demo(repo, today)` loads it into an existing repository, `reset_demo` wipes and reloads, and `python -m hydrotrace.seed [--db PATH]` does the same from the command line. Dates are relative to `today`, so the scenarios can pin the date and get the same result every run.

### Scenario runner (`scripts/run_scenarios.py`)

```bash
python scripts/run_scenarios.py                      # 5 repeats, rule parser (default)
python scripts/run_scenarios.py --repeats 1          # quick check, as CI runs it
python scripts/run_scenarios.py --backend settings   # use HYDRO_NLU_BACKEND instead of the rule parser
```

| Option | Default | Meaning |
|---|---|---|
| `--repeats N` | 5 | Replays the whole suite N times. A scenario passes only if it passed on every repeat; the extra repeats also give the latency samples. |
| `--backend rule\|settings` | `rule` | `rule` forces the offline rule parser so results do not depend on a model. `settings` builds the parser from `.env` (hybrid or model-first, needs Ollama). |

Each scenario runs on a fresh in-memory database seeded with the demo farm and the date pinned to 2026-12-10. After every turn the runner checks the status tags, the clarification slot that was asked for, and the text fragments the reply must contain. It flags any reply that says `[SUCCESS]` when no tool succeeded. After the last turn it runs SQL checks against the database. The exit code is 0 when every scenario passes and 1 otherwise, which is what CI relies on.

Outputs (written under `evidence/`, created on first run):

| File | Content |
|---|---|
| `evidence/scenario_results.md` / `.json` | Pass/fail table, false-success count, latency p50/p95/max, and the failure reasons |
| `evidence/transcripts/<ID>.md` | Full conversation per scenario, with intent, status tags and parser for each turn |

**Adding a scenario.** Append an object to `data/scenarios/scenarios.json`:

```json
{
  "id": "UC10", "type": "scenario", "title": "Short title", "goal": "What it proves",
  "turns": [
    {"user": "pH 7.4 on LET-0001", "status": ["SUCCESS"], "contains": ["LET-0001"]},
    {"user": "dosed it", "asked": "product", "status": []}
  ],
  "checks": [{"sql": "SELECT COUNT(*) FROM observations WHERE batch_id='LET-0001'", "equals": 3}]
}
```

`status` is the list of status tags the turn must produce (`SUCCESS`, `BLOCKED`, `FAILED`, `SIMULATED`, `PENDING_APPROVAL`; `[]` for a turn that only asks a question). `asked` (optional) is the slot the assistant must ask for. `contains` (optional) lists fragments that must appear in the reply. `checks` (optional) are `SELECT` statements whose first value must equal `equals`.

### Data-layer tests

```bash
python -m pytest tests/test_repository.py -v
```

These cover the schema constraints, lineage (including a cycle guard), the flagged-observation query, input validation, and the savepoint transactions with injected failures (audit insert fails, `RELEASE` fails, `COMMIT` fails). Each failure must leave the database unchanged and the connection usable.

### Continuous integration (`.github/workflows/ci.yml`)

On every push and pull request, on Ubuntu 24.04 with Python 3.9 and 3.12, CI runs `pip install -r requirements.txt`, `python -m pytest`, `python scripts/run_scenarios.py --repeats 1` and `python scripts/evaluate_nlu.py --backends rule`. The live Ollama test skips itself there, so everything runs offline. The runner is pinned because `ubuntu-latest` no longer provides Python 3.9.

## Repository layout

```
src/hydrotrace/      application code (one module per owner, see CONTRIBUTIONS.md)
  nlu/               preprocessing, rule parser, hybrid/LLM parser
tests/               pytest suites, split by module owner (+ test_live_ollama.py)
scripts/             scenario runner, NLU evaluation, report builder
data/scenarios/      scripted conversations used as acceptance tests
data/eval/           labelled utterances: canonical set and paraphrase set
evidence/            generated transcripts and results, screenshots
docs/                architecture notes, submission checklist
report/              report source and PDF
.github/workflows/   CI: tests, scenarios and rule-parser evaluation on Python 3.9 and 3.12
```

## Limitations

The rule parser only knows the phrasings and units we wrote patterns for, and in hybrid mode an explicit keyword match is trusted even when the sentence meant something else ("keep off harvest for a week" is read as a harvest). The model closes part of that gap, not all of it, and adds a few seconds of latency on the turns that reach it.

The model has only been evaluated on our own two small sets. Its answers vary slightly between runs on a CPU.

Crop target ranges are approximate textbook values, not an agronomist's profile. Withholding periods are whatever the grower states; the assistant does not know product labels.

There is no authentication. Anyone at the terminal can approve a discard or lift a hold. Role-based approval is planned for Phase II.

Notifications are simulated and say so in their replies. Label printing posts a small JSON payload to `HYDRO_LABEL_PRINTER_URL` when one is set, and reports `[SUCCESS]` only if that service answers with a 2xx status. With no URL (the default) it reports `[FAILED]`, which is how the unavailable-tool test works.

The tool handles one user at a time per SQLite file. That suits a CLI, not a shared server.

## Team

| Member | Module |
|---|---|
| Kothalanka Suketh | Language layer and rules: `nlu/`, `responder.py`, `rules.py`, `tools.py`, `scripts/evaluate_nlu.py`, `data/eval/` |
| Kanakala Vighnesh | Data layer, scenarios and CI: `db.py`, `repository.py`, `seed.py`, `scripts/run_scenarios.py`, `data/scenarios/`, `.github/` |
| Mohammed Ateequddin (coordinator) | Dialogue layer and report: `dialogue.py`, `app.py`, `cli.py`, `scripts/build_report.py`, `report/` |
| Pradhumn Singh | No contribution received |

See `CONTRIBUTIONS.md` for files, functions and commits, and `STREAM_LINK.txt` for the demo video.

## Use of AI tools

The first version of the code, tests, scripts and documents was generated with Claude Code (Anthropic) from the team's design brief, and reviewed with OpenAI Codex CLI. Each member has read, run, tested and modified the module credited to them. Section 10 of the report gives the details.

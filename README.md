# HydroTrace: hydroponic crop-batch traceability assistant

BITS Pilani WILP, Conversational AI (S1-26_AIMLCZG521), Assignment 1 Phase I, Group 52.

HydroTrace is a chat assistant for the people who run a hydroponic grow room. Growers tell it what happened in plain English ("pH 7.4 on LET-0001", "picked 3.5 kg off LET-0001", "where did H-LET-0004-01 come from?") and it keeps the traceability record in SQLite. It also refuses things that would break that record. A batch with an open root-rot report can't be harvested, a recalled seed lot can't be planted, and discarding a batch or lifting a hold waits for an explicit yes. Questions and plans ("have we harvested LET-0001?", "I'll harvest it tomorrow") are answered from the record and never written.

All data in this repository is synthetic. There are no real suppliers, growers or customers.

## What it does

| Use case | Example input | What happens |
|---|---|---|
| UC1 Register a batch | `new kale batch from seed lot SL-1006` | Asks only for what's missing (location), checks the seed lot and rack, creates `KAL-0001` |
| UC2 Log readings and problems | `pH 7.4 and EC 1.1 on LET-0001` | Grades each reading against the crop profile; a CRITICAL reading puts the batch ON HOLD |
| UC3 Ask about a batch | `log pH 6.2 for the lettuce` then `the second one` | Asks which lettuce batch, remembers the answer for later turns ("what about its pH?") |
| UC4 Record a harvest | `harvested 2 kg from BAS-0001` | Checks status, open issues, crop age and seed-lot recall before saving; otherwise `[BLOCKED]` with reasons. Lifting the hold (`resolved it by replacing the reservoir`) needs a `yes` |
| UC5 Trace lineage | `where did H-LET-0004-01 come from?` | Harvest to batch to parent batch to seed lot, with every WARN/CRITICAL reading on the way |
| UC6 Split a batch | `split LET-0005 into Rack E1 and Rack E2` | Children keep the parent's seed lot and sowing date |
| UC7 Discard a batch | `discard BAS-0002` | Asks for a reason, then waits for `yes` (`[PENDING APPROVAL]`) |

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
   │   disambiguation, pending approvals
   ├──► nlu/  RuleParser (default) or LLMParser (Claude / OpenAI-compatible / Ollama)
   │          preprocess.py: normalise text, fix typos, extract IDs, readings, weights, dates
   │
   ├──► tools.py  Coordinator ── every write goes through here and returns an ActionResult
   │        │      (SUCCESS / BLOCKED / FAILED / SIMULATED / PENDING_APPROVAL), all audited
   │        └──► rules.py  crop profiles, severity bands, harvest/split preconditions
   │
   ├──► repository.py ── all SQL; lineage walk; audit log; session store
   │        └──► db.py  SQLite schema with foreign keys and CHECK constraints
   │
   └──► responder.py ── turns ActionResults into the reply text with status tags
```

The language layer (NLU) works out what the user means. It never decides whether something is allowed. Rules live in `rules.py` and `tools.py`, so swapping the rule parser for an LLM changes how well we understand people but not what the system lets them do. The LLM parser never supplies IDs or numbers either. Those come only from regexes run on the user's own words, so a hallucinated batch ID can't reach the database.

More detail, with diagrams, is in [`docs/architecture.md`](docs/architecture.md) and the report.

## Prerequisites

Python 3.9 or newer. The app uses only the standard library; `pytest` is needed for the tests. No API key is needed for the default rule-based parser.

An LLM backend is optional. For one, you need either an Anthropic API key or an OpenAI-compatible server such as [Ollama](https://ollama.com) running `llama3.2:3b` locally.

## Setup

```bash
git clone <repo-url> hydrotrace-assistant
cd hydrotrace-assistant
python3 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install -e .            # makes `hydrotrace` and `python -m hydrotrace` available
cp .env.example .env        # optional, only needed to change backend or paths
```

## Run

```bash
python -m hydrotrace --seed           # reset to the synthetic demo farm and start chatting
python -m hydrotrace                  # continue with the existing database
python -m hydrotrace --session demo1  # reuse a session ID to resume a conversation
python -m hydrotrace --once "where did H-LET-0004-01 come from?"
python -m hydrotrace --backend anthropic   # needs ANTHROPIC_API_KEY in .env
python -m hydrotrace --backend openai      # Ollama or any OpenAI-compatible endpoint
```

Without `pip install -e .`, prefix commands with `PYTHONPATH=src`.

Inside the chat, `help` lists examples, `:state` prints the dialogue state, `:reset` clears it and `:quit` exits. Set `HYDRO_TODAY=2026-12-10` to pin the date, which makes replies match the recorded transcripts exactly.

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
```

## Tests and evaluation

```bash
python -m pytest                           # unit, integration and regression tests
python scripts/run_scenarios.py --repeats 5   # 13 scripted conversations -> evidence/
python scripts/evaluate_nlu.py             # intent/slot accuracy on 60 labelled utterances
```

`run_scenarios.py` replays each conversation on a fresh in-memory database, checks the reply text, the status tags and the database afterwards, and writes a transcript per scenario to `evidence/transcripts/`. Current results: 13 of 13 scenarios pass on all five repeats, with zero false success claims. On the evaluation set the rule parser gets 59 of 60 intents right (macro F1 0.993). See `evidence/scenario_results.md` and `evidence/nlu_eval.md`.

The code was also reviewed over several rounds with OpenAI's Codex CLI acting as an independent reviewer. Every defect it reproduced has a regression test in `tests/`; the review outputs are in `evidence/code_review/`.

`python scripts/build_report.py` rebuilds the report PDF from `report/report.md`, pulling every number from the evidence files.

## Repository layout

```
src/hydrotrace/      application code (one module per owner, see CONTRIBUTIONS.md)
  nlu/               preprocessing, rule parser, optional LLM parser
tests/               pytest suites, split by module owner
scripts/             scenario runner, NLU evaluation, report builder
data/scenarios/      scripted conversations used as acceptance tests
data/eval/           labelled utterances for NLU evaluation
evidence/            generated transcripts and results, screenshots
docs/                architecture notes, submission checklist
report/              report source and PDF
```

## Limitations

The rule parser only knows the phrasings and units we wrote patterns for. It misses a reading when the number is far from its label ("pH check came back 6.0"). The LLM backend handles more phrasing but has only been tested with mocked replies in the automated suite.

Crop target ranges are approximate textbook values, not an agronomist's profile.

There is no authentication. Anyone at the terminal can approve a discard or lift a hold. Role-based approval is planned for Phase II.

Deciding whether a reply answers the assistant's question or starts a new request is done with rules. When unsure, the assistant asks again or does nothing, which is safe but can cost an extra turn.

Notifications are simulated and say so in their replies. Label printing posts a small JSON payload to `HYDRO_LABEL_PRINTER_URL` when one is set, and reports `[SUCCESS]` only if that service answers with a 2xx status. With no URL (the default) it reports `[FAILED]`, which is how the unavailable-tool test works.

The tool handles one user at a time per SQLite file. That suits a CLI, not a shared server.

## Team

| Member | Module |
|---|---|
| Kanakala Vighnesh | Data layer: `db.py`, `repository.py`, `seed.py` |
| Kothalanka Suketh | Language layer: `nlu/`, `responder.py` |
| Mohammed Ateequddin | Dialogue layer: `dialogue.py`, `app.py`, `cli.py` |
| Pradhumn Singh | Rules and tools: `rules.py`, `tools.py`, scenario and evaluation scripts |

See `CONTRIBUTIONS.md` for files, functions and commits, and `STREAM_LINK.txt` for the demo video.

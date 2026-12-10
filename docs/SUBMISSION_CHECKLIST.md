# What the team still has to do

The code, tests, evidence generators and report draft are in this repository. These steps need the four of you.

## 1. Read and own your module

Each member reads their files listed in `CONTRIBUTIONS.md`, runs their own test file (for example `python -m pytest tests/test_dialogue.py -v`) and is ready to explain the design choices and the challenge described there. Faculty may ask for a live walkthrough. Change anything you would have done differently; your own edits make the ownership real.

## 2. Put it on GitHub with honest history

The repository is https://github.com/TPAteeq/hydrotrace-assistant. The brief prohibits falsified commits, so each member commits their own files from their own account.

`main` holds the project skeleton (config, docs, data) and the dialogue manager, committed by Mohammed. The `starter` branch holds the full working project. Ask Mohammed to add you as a collaborator, then clone and take your files from `starter`:

```bash
git clone https://github.com/TPAteeq/hydrotrace-assistant.git && cd hydrotrace-assistant
git fetch origin starter
git checkout origin/starter -- <your files from the table>
python -m pytest tests/<your test file> -v
git commit -m "<what you built>" && git pull --rebase && git push
```

| Member | Files |
|---|---|
| Kanakala Vighnesh | `src/hydrotrace/db.py src/hydrotrace/repository.py src/hydrotrace/seed.py tests/test_repository.py tests/conftest.py` |
| Kothalanka Suketh | `src/hydrotrace/nlu/ src/hydrotrace/responder.py tests/test_nlu.py scripts/evaluate_nlu.py data/eval/` |
| Pradhumn Singh | `src/hydrotrace/rules.py src/hydrotrace/tools.py tests/test_rules_tools.py scripts/run_scenarios.py data/scenarios/` |
| Mohammed Ateequddin | already on `main`: `src/hydrotrace/dialogue.py src/hydrotrace/app.py src/hydrotrace/cli.py tests/test_dialogue.py tests/__init__.py` |

A member's test file may need the others' modules before it passes, so run the full suite once everyone has pushed. If you change your module, commit the change on `main` too.

Last, Mohammed adds `evidence/`, `report/`, `scripts/build_report.py`, `CONTRIBUTIONS.md` and `STREAM_LINK.txt` from `starter`, checks that `main` now matches it (`git diff origin/starter --stat` should list only your own edits), deletes the `starter` branch and tags the submission:

```bash
git push origin --delete starter
git tag -a assignment-1 -m "Phase I submission" && git push origin assignment-1
```

Copy each member's commit IDs into `CONTRIBUTIONS.md` and `report/meta.json`.

## 3. Run it on BITS Prayogshala and take screenshots

Save these in `evidence/screenshots/` with exactly these names, and the report picks them up:

| File | What to show |
|---|---|
| `startup.png` | `python -m hydrotrace --seed` starting, with the banner |
| `tests.png` | `python -m pytest` with the pass count |
| `demo_session.png` | a live chat running UC3 and UC4 |
| `scenarios.png` | `python scripts/run_scenarios.py --repeats 5` output |

## 4. Record the video (12 to 20 minutes, all four members)

Suggested running order:

| Segment | Who | Content |
|---|---|---|
| 0:00 to 2:00 | Coordinator | Problem, users, repository structure, startup |
| 2:00 to 6:00 | Kanakala Vighnesh | Schema, `Repository.transaction()` savepoints, lineage trace (UC5), the audit-rollback challenge, run `tests/test_repository.py` |
| 6:00 to 10:00 | Kothalanka Suketh | Entity extraction and units, rule vs LLM parser, number-parsing challenge, run `scripts/evaluate_nlu.py` |
| 10:00 to 14:00 | Mohammed Ateequddin | Frames, clarification and context (UC1, UC3), approvals (UC7), the answer-or-new-request challenge, run `tests/test_dialogue.py` |
| 14:00 to 18:00 | Pradhumn Singh | Harvest gate and status taxonomy (UC4, NEG3, NEG4), the false-success challenge, run `scripts/run_scenarios.py` |

Each person says their name, shows their own files and runs their own code. Upload to Microsoft Stream, check that faculty can open it, and put the link in `STREAM_LINK.txt` and `report/meta.json` with the real timestamps.

## 5. Finish the report

Fill in `report/meta.json` (registration numbers, coordinator, links, date, timestamps, commit IDs), read `report/report.md` and adjust anything that doesn't match what you did, especially section 10 on AI use. Then rebuild:

```bash
pip install reportlab
python scripts/build_report.py      # writes report/Group_52_A1_PhaseI_Report.pdf
```

Upload the PDF, the GitHub URL and the Stream URL to the LMS before the deadline.

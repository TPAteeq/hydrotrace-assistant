# What the team still has to do

The code, tests, evidence generators and report draft are in this repository. These steps need the three of you. Pradhumn Singh has not taken part; his row in `CONTRIBUTIONS.md` and `report/meta.json` says so, and his modules were reassigned (see the table below).

## 1. Read and own your module

Each member reads their files listed in `CONTRIBUTIONS.md`, runs their own test file (for example `python -m pytest tests/test_dialogue.py -v`) and is ready to explain the design choices and the challenge described there. Faculty may ask for a live walkthrough. Change anything you would have done differently; your own edits make the ownership real.

## 2. Put it on GitHub with honest history

The repository is https://github.com/TPAteeq/hydrotrace-assistant. The brief prohibits falsified commits, so each member commits their own files from their own account.

`main` holds the project skeleton (config, docs, data) and the first dialogue manager, committed by Mohammed. The `integration` branch holds the full working project, including the hybrid LLM parser, treatments with withholding periods and the impact query. Ask Mohammed to add you as a collaborator, then clone and take your files from `integration`:

```bash
git clone https://github.com/TPAteeq/hydrotrace-assistant.git && cd hydrotrace-assistant
git fetch origin integration
git checkout origin/integration -- <your files from the table>
python -m pytest tests/<your test file> -v
git add -A && git commit -m "<what you built>" && git pull --rebase && git push
```

Before your first commit, check that git uses the email linked to your GitHub account (`git config user.email`), otherwise GitHub will not attribute the commit to you.

| Member | Files to commit from `integration` |
|---|---|
| Kothalanka Suketh | `src/hydrotrace/nlu/ src/hydrotrace/responder.py src/hydrotrace/rules.py src/hydrotrace/tools.py src/hydrotrace/config.py scripts/evaluate_nlu.py data/eval/ tests/test_nlu.py tests/test_rules_tools.py tests/test_live_ollama.py .env.example README.md CONTRIBUTIONS.md docs/SUBMISSION_CHECKLIST.md` |
| Kanakala Vighnesh | `src/hydrotrace/db.py src/hydrotrace/repository.py src/hydrotrace/seed.py scripts/run_scenarios.py data/scenarios/ .github/workflows/ci.yml tests/test_repository.py tests/conftest.py` |
| Mohammed Ateequddin | `src/hydrotrace/dialogue.py src/hydrotrace/app.py src/hydrotrace/cli.py tests/test_dialogue.py tests/__init__.py scripts/build_report.py report/ docs/architecture.md evidence/ STREAM_LINK.txt` |

Suggested order: Suketh, then Vighnesh, then Mohammed, so that each push leaves `main` closer to passing. A member's test file may need the others' modules before it passes, so run the full suite once everyone has pushed. If you change your module, commit the change on `main` too.

Last, Mohammed checks that `main` now matches `integration` (`git diff origin/integration --stat` should list only your own later edits), regenerates the evidence on `main` (`python scripts/run_scenarios.py --repeats 5`, `python scripts/evaluate_nlu.py --backends rule,hybrid,openai` with Ollama running, `python scripts/build_report.py --run-tests`), deletes the `integration` and `starter` branches and tags the submission:

```bash
git push origin --delete integration starter
git tag -a assignment-1 -m "Phase I submission" && git push origin assignment-1
```

Copy each member's commit IDs into `CONTRIBUTIONS.md` and `report/meta.json`.

## 3. Run it on BITS Prayogshala and take screenshots

Done on a team member's laptop because Prayogshala was not available; the report says so next to the images. If Prayogshala comes back before submission, retake them there with the same names, remove that note from `report/report.md` and rebuild.

Save these in `evidence/screenshots/` with exactly these names, and the report picks them up:

| File | What to show |
|---|---|
| `startup.png` | `python -m hydrotrace --seed` starting, with the banner (the parser line shows the hybrid mode and the model) |
| `tests.png` | `python -m pytest` with the pass count |
| `demo_session.png` | a live chat running UC3, UC4 and UC8 |
| `scenarios.png` | `python scripts/run_scenarios.py --repeats 5` output |

If Prayogshala has no Ollama, the banner says the model is unreachable and every turn uses the rule parser; say so in the video and show the hybrid mode on a laptop instead.

## 4. Record the video (12 to 20 minutes, all three members)

Warm the model up before recording (`python -m hydrotrace --once "is LET-0001 ready to harvest"`), because the first call after Ollama starts loads the model and takes 30 to 60 seconds.

| Segment | Who | Content |
|---|---|---|
| 0:00 to 2:00 | Mohammed Ateequddin (coordinator) | Problem, users, repository structure, startup banner, the four-member situation |
| 2:00 to 6:00 | Kanakala Vighnesh | Schema incl. treatments, `Repository.transaction()` savepoints, lineage trace (UC5), the audit-rollback challenge, run `tests/test_repository.py` and `scripts/run_scenarios.py` |
| 6:00 to 12:00 | Kothalanka Suketh | Entity extraction and units, rule vs hybrid vs model-first parser live (show `parser=rule` on a canonical sentence and `llm:openai` on a paraphrase, then stop Ollama and show the fallback), run `scripts/evaluate_nlu.py`, the harvest gate with withholding (UC8), impact query (UC9), the number-parsing and accuracy challenges |
| 12:00 to 17:00 | Mohammed Ateequddin | Frames, clarification and context (UC1, UC3), approvals (UC7), question-vs-write guard, the answer-or-new-request challenge, run `tests/test_dialogue.py`, report builder |
| 17:00 to 18:00 | Suketh | Limitations, Phase II, AI-use disclosure |

Each person says their name, shows their own files and runs their own code. Upload to Microsoft Stream, check that faculty can open it, and put the link in `STREAM_LINK.txt` and `report/meta.json` with the real timestamps.

## 5. Finish the report

Fill in `report/meta.json` (registration numbers, coordinator, links, date, timestamps, commit IDs), read `report/report.md` and adjust anything that doesn't match what you did, especially section 10 on AI use. Then rebuild:

```bash
pip install reportlab
python scripts/build_report.py      # writes report/Group_52_A1_PhaseI_Report.pdf
```

Upload the PDF, the GitHub URL and the Stream URL to the LMS before the deadline (11 December 2026, 23:59).

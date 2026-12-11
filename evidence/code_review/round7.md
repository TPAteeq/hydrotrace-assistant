The requested regressions and normal flows passed on fresh `:memory:` databases with `RuleParser`, logging disabled, and `HYDRO_TODAY=2026-12-10`. No files were changed or `scripts/*.py` run.

Pytest: **172 passed; 1 setup error** because `test_logging_failure_does_not_fail_the_turn` requires a temporary directory unavailable under read-only restrictions.

| Round-6 check | Result | Database evidence |
|---|---|---|
| 1. Resolve → replacement but continuing root rot → yes | PASS | BAS-0001 remains `ON_HOLD`; critical issue remains open. |
| 2. Harvest question / harvest plan → LET-0001 | PASS, both | No harvest or other business-data changes. |
| 3. Tomorrow’s split plan | PASS | LET-0005 remains `ACTIVE`; no children created. |
| 4. `2 kg 500 g` | PASS | Asks for total weight; no harvest saved. |
| 5. Relative dates | PASS, both | “the day before yesterday” saves `2026-12-08`; “last night” saves `2026-12-09`. |

| Normal instruction | Result |
|---|---|
| `harvested 4.2 kg from LET-0001` | PASS: saves 4.2 kg. |
| `pH 6.8 and EC 1.1 on LET-0001` | PASS: saves both readings, WARN and OK respectively. |
| `resolved the issue on BAS-0001 by replacing the reservoir` → `yes` | PASS: waits for approval, then resolves the issue and releases the hold. |
| `I want to split LET-0005 into Rack E1 and Rack E2` | PASS: creates LET-0006/E1 and LET-0007/E2 with inherited lineage. |
| `Could you record a harvest of 2 kg from LET-0001?` | PASS: saves 2 kg. |
| `new kale batch from seed lot SL-1006` → `Rack D1` | PASS: creates KAL-0001 with the specified lot and rack. |
| `discard BAS-0002 because the seed lot was recalled` → `yes` | PASS: waits for approval, then records discard and reason. |
| `where did H-LET-0004-01 come from?` | PASS: returns harvest → LET-0004 → LET-0003 → SL-1001, including flagged observations. |

New **HIGH-severity** findings, verified against saved SQLite rows:

1. **An unresolved problem releases the hold when the reply omits its disease name.**  
   [dialogue.py:446](<src/hydrotrace/dialogue.py:446>)  
   **Trigger:** `resolve BAS-0001` → `I replaced the reservoir but the problem is still there` → `yes`.  
   **Actual:** Closes root-rot observation #13 and changes BAS-0001 to `ACTIVE`. The ongoing-problem check runs only when `find_issues()` recognizes a disease name.  
   **Fix:** Check unresolved or failed outcomes independently of disease extraction, using the pending issue as context.

2. **A verification request creates an unrequested harvest.**  
   [rule_parser.py:50](<src/hydrotrace/nlu/rule_parser.py:50>), [dialogue.py:366](<src/hydrotrace/dialogue.py:366>)  
   **Trigger:** `Check that I harvested 2 kg from LET-0001`.  
   **Actual:** Returns `[SUCCESS]` and inserts `H-LET-0001-01`, weighing 2 kg.  
   **Fix:** Recognize verification requests such as “check that” before interpreting embedded action verbs as write instructions.

3. **Tentative and explicitly unfinished operations still execute.**  
   [dialogue.py:110](<src/hydrotrace/dialogue.py:110>)  
   **Triggers, independently:**  
   `We may split LET-0005 into Rack E1 and Rack E2` immediately creates both children and marks the parent `SPLIT`.  
   `I have yet to harvest 2 kg from LET-0001` inserts a successful 2 kg harvest.  
   **Fix:** Reject tentative action statements and unfinished-event wording before creating or completing write frames; cover “may” and “have yet to” while preserving explicit instructions.

4. **A weight range silently becomes its upper endpoint.**  
   [preprocess.py:188](<src/hydrotrace/nlu/preprocess.py:188>)  
   **Trigger:** `harvested 2 to 3 kg from LET-0001`.  
   **Actual:** Saves exactly `3.0` kg with `[SUCCESS]`. Only `3 kg` matches, bypassing the multiple-weight guard.  
   **Fix:** Detect range expressions before scalar extraction and request an exact total.

5. **Different observation dates collapse into one date.**  
   [dialogue.py:639](<src/hydrotrace/dialogue.py:639>)  
   **Trigger:** `pH 6.2 on LET-0001 yesterday and EC 1.1 today`.  
   **Actual:** Saves both observations on `2026-12-09`; the EC reading belongs on `2026-12-10`. Both receive success replies.  
   **Fix:** Associate dates with individual observations, or ask for separate messages when multiple dates occur.

6. **A bare weekday is silently replaced with today.**  
   [preprocess.py:62](<src/hydrotrace/nlu/preprocess.py:62>)  
   **Trigger:** `harvested 2 kg from LET-0001 Monday`.  
   **Actual:** Saves `2026-12-10`, a Thursday, instead of recognizing Monday or requesting clarification.  
   **Fix:** Detect weekday names without requiring “on/last/next/this”; resolve or clarify them before applying today’s default.

7. **Explicit units are discarded and default units stored.**  
   [preprocess.py:30](<src/hydrotrace/nlu/preprocess.py:30>), [preprocess.py:41](<src/hydrotrace/nlu/preprocess.py:41>)  
   **Triggers, independently:**  
   `temperature 40 Fahrenheit on LET-0001` saves **40°C**, rather than approximately **4.4°C**.  
   `EC 1.1 S/m on LET-0001` saves **1.1 mS/cm, OK**; the supplied value converts to **11 mS/cm**, exceeding the application’s plausibility limit.  
   **Fix:** Parse complete explicit units and convert supported forms; ask for clarification on unsupported units instead of defaulting.

**Verdict: FAIL — all requested checks pass, but new paths still release a safety hold, execute unrequested operations, and save incorrect data.**
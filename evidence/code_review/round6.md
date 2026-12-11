All exact round-5 checks pass, but **five new HIGH-severity defects reproduce**.

The requested pytest command produced **161 passes and one setup error**: `test_logging_failure_does_not_fail_the_turn` requires a writable temporary directory. Direct checks used fresh `:memory:` databases, `RuleParser`, logging disabled, and `HYDRO_TODAY=2026-12-10`. No files were changed or `scripts/*.py` executed.

“No writes” below means no changes to batches, observations, or harvests.

| Check | Result | Verified outcome |
|---|---|---|
| 1. `resolve BAS-0001` → either specified future/ongoing-disease answer → `yes` | PASS | Both retain `ON_HOLD` and the open critical issue. |
| 2. Both specified mid-frame harvest/split questions | PASS | No writes. |
| 3. `Can you tell me whether I harvested 2 kg from LET-0001?` | PASS for this turn | Asks which batch; no writes. Follow-up defect below. |
| 4. Split with trailing `from Rack A5`; partial split → `in Rack A5` | PASS | First creates E1/E2 only; second is blocked. Neither creates an A5 child. |
| 5. `harvested 2 kg` → `I am not sure whether it was Rack A1` | PASS | Asks again; no writes. |
| 6. Harvest with `½ kg` or `1/2 kg` | PASS | Neither creates a harvest or stores 2 kg. |
| 7. `I plan to harvest 2 kg from LET-0001` | PASS | No writes. |
| Normal: `harvested 4.2 kg from LET-0001` | PASS | Stores 4.2 kg dated December 10. |
| Normal: `pH 6.8 and EC 1.1 on LET-0001` | PASS | Stores both readings correctly. |
| Normal: `resolved the issue on BAS-0001 by replacing the reservoir` → `yes` | PASS | Requires confirmation, then resolves the issue and releases the hold. |
| Normal: `I want to split LET-0005 into Rack E1 and Rack E2` | PASS | Creates exactly E1/E2 children. |
| Normal: `Could you record a harvest of 2 kg from LET-0001?` | PASS | Stores 2 kg. |

1. **HIGH — Ongoing root rot can still release the hold.**  
   Location: [dialogue.py:431](<src/hydrotrace/dialogue.py:431>).  
   Exact trigger: `resolve BAS-0001` → `I replaced the reservoir but root rot continues` → `yes`.  
   Actual: closes critical observation #13, changes BAS-0001 to `ACTIVE`, and claims the hold is lifted. A subsequent `harvested 1 kg from BAS-0001` succeeds. The persistence-word check misses “continues”; “the root rot has worsened” also reproduces this.  
   **Fix:** Reject resolution when a clause reports continuing or worsening disease. A completed treatment must not override an explicitly unsuccessful outcome.

2. **HIGH — Clarification converts a question or plan into an unrequested harvest.**  
   Locations: [dialogue.py:248](<src/hydrotrace/dialogue.py:248>), [dialogue.py:515](<src/hydrotrace/dialogue.py:515>).  
   Exact trigger: `Can you tell me whether I harvested 2 kg from LET-0001?` → `LET-0001`.  
   Actual: asks for the batch, then inserts a 2 kg harvest and reports success. Also reproduced with `I plan to harvest 2 kg` → `LET-0001`. The write guard runs after missing-slot handling and examines only the latest reply.  
   **Fix:** Classify questions/plans before creating or updating executable frames. Preserve that classification across clarification; a batch identifier alone cannot authorize recording an event.

3. **HIGH — A future split plan executes immediately.**  
   Location: [dialogue.py:361](<src/hydrotrace/dialogue.py:361>).  
   Exact trigger: `We will split LET-0005 into Rack E1 and Rack E2 tomorrow`.  
   Actual: immediately marks LET-0005 `SPLIT` and creates active children LET-0006/E1 and LET-0007/E2. Future-tense protection applies only to event intents.  
   **Fix:** Apply explicit future-plan protection to split and other action intents, while preserving immediate instructions such as `I want to split …`.

4. **HIGH — Compound weights are silently truncated.**  
   Location: [preprocess.py:174](<src/hydrotrace/nlu/preprocess.py:174>).  
   Exact trigger: `harvested 2 kg 500 g from LET-0001`.  
   Actual: stores **2.0 kg**, rather than **2.5 kg**, and reports success. `_weight_kg()` consumes only the first weight match.  
   **Fix:** Combine unambiguous compound quantities after unit conversion, or ask for one total weight when multiple quantities appear.

5. **HIGH — Relative dates produce incorrect harvest records.**  
   Locations: [preprocess.py:130](<src/hydrotrace/nlu/preprocess.py:130>), [preprocess.py:136](<src/hydrotrace/nlu/preprocess.py:136>).  
   Exact trigger: `harvested 2 kg from LET-0001 the day before yesterday`.  
   Actual: stores **2026-12-09**, instead of **2026-12-08**. Also, `harvested 2 kg from LET-0001 last night` stores **2026-12-10**, instead of **2026-12-09**. Both report success.  
   **Fix:** Match complete relative-date phrases before shorter substrings; request clarification for unsupported temporal expressions instead of defaulting to today.

Verdict: The exact round-5 regressions pass, but five newly reproduced HIGH-severity defects remain.
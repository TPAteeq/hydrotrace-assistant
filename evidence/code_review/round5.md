All six **exact regression flows pass**. The requested pytest run had **147 passes and one setup error**: the logging test requires a writable temporary directory, unavailable in this read-only sandbox. Reproductions used fresh seeded `:memory:` databases, `RuleParser`, and date `2026-12-10`.

| Item | Status | Database evidence |
|---|---|---|
| 1 | FIXED | All three sequences leave BAS-0001 `ON_HOLD`, with root-rot observation #13 unresolved. |
| 2 | FIXED | A’s approval resolves only #13. B’s e. coli observation #14 remains unresolved; BAS-0001 stays `ON_HOLD`. |
| 3 | FIXED | Both standalone questions return status information. No harvest or split children are created. |
| 4 | FIXED | After `from Rack A5`, it requests another destination. LET-0005 remains `ACTIVE`, with no children. |
| 5 | FIXED | The uncertain LET-0004 answer requests clarification. LET-0001 retains zero harvests; LET-0004 retains only its seeded harvest. |
| 6 | FIXED | Creates a `CRITICAL` root-rot observation and sets LET-0005 to `ON_HOLD`. |

The following **new HIGH defects** were reproduced; arrows indicate consecutive turns in one session.

1. **Uncompleted corrective actions can release a safety hold.**  
   Location: [src/hydrotrace/dialogue.py:379](<src/hydrotrace/dialogue.py:379>).  
   Trigger: `resolve BAS-0001` → `I will replace the reservoir tomorrow` → `yes`.  
   Result: observation #13 is resolved immediately and BAS-0001 becomes `ACTIVE`. The same release occurs with `root rot is present after replacing the reservoir` as the corrective-action answer.  
   **Fix:** Require an affirmative statement of completed remediation; reject future actions and explicit ongoing disease. A corrective-action keyword alone must not establish resolution.

2. **Questions bypass the write guard during slot filling.**  
   Location: [src/hydrotrace/dialogue.py:195](<src/hydrotrace/dialogue.py:195>).  
   Triggers:
   - `harvested from LET-0001` → `Have you harvested 2 kg from LET-0001?`
   - `split LET-0005 into Rack E1` → `Was LET-0005 split into Rack E1 and Rack E2?`

   Result: the first creates `H-LET-0001-01` for 2 kg; the second creates two children and marks LET-0005 `SPLIT`. Frame continuation executes before the question guard.  
   **Fix:** Apply question detection before merging answers into write frames, while preserving explicit slot-selection requests.

3. **Polite information questions execute writes.**  
   Location: [src/hydrotrace/dialogue.py:327](<src/hydrotrace/dialogue.py:327>).  
   Trigger: `Can you tell me whether I harvested 2 kg from LET-0001?`  
   Result: creates `H-LET-0001-01`, storing 2 kg. The blanket polite-request exemption classifies this information request as authorization.  
   **Fix:** Distinguish requests to tell/check/show information from explicit requests to record an action.

4. **Split source locations still become unintended destinations.**  
   Locations: [src/hydrotrace/nlu/preprocess.py:239](<src/hydrotrace/nlu/preprocess.py:239>), [src/hydrotrace/dialogue.py:357](<src/hydrotrace/dialogue.py:357>).  
   Trigger: `split LET-0005 into Rack E1 and Rack E2 from Rack A5`.  
   Result: creates **three** children, including LET-0008 at source Rack A5. Also reproduced with `split LET-0005 into Rack E1` → `in Rack A5`, which creates an unintended child at A5.  
   **Fix:** Preserve source/destination roles per location. Explicit source qualifiers must override position after `into`, including during follow-up answers.

5. **Uncertain location answers select a batch and write.**  
   Location: [src/hydrotrace/dialogue.py:298](<src/hydrotrace/dialogue.py:298>).  
   Trigger: `harvested 2 kg` → `I am not sure whether it was Rack A1`.  
   Result: resolves Rack A1 to LET-0001 and creates a 2 kg harvest. The uncertainty guard covers IDs and ordinals but excludes locations.  
   **Fix:** Apply uncertainty rejection to every batch selector, including locations and crop descriptions, before merging or resolving it.

6. **A fractional weight is silently recorded as four times its value.**  
   Location: [src/hydrotrace/nlu/preprocess.py:171](<src/hydrotrace/nlu/preprocess.py:171>).  
   Trigger: `harvested ½ kg from LET-0001`.  
   Result: creates a harvest with `weight_kg = 2.0`, rather than `0.5`. Normalization produces `1⁄2`, and numeric extraction accepts the denominator.  
   **Fix:** Parse fractions correctly or reject the complete unsupported numeric token; never extract a numeric suffix from it.

7. **A future plan is recorded as a completed harvest.**  
   Location: [src/hydrotrace/nlu/rule_parser.py:50](<src/hydrotrace/nlu/rule_parser.py:50>).  
   Trigger: `I plan to harvest 2 kg from LET-0001`.  
   Result: creates `H-LET-0001-01`, dated `2026-12-10`, despite no completed harvest or explicit recording request.  
   **Fix:** Distinguish plans and hypothetical actions from completed-action reports and explicit write requests; clarify before recording.

**Verdict: All six specified regressions are fixed, but seven reproduced HIGH defects remain.**
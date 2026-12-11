All eight round-8 cases and all ten normal flows passed. **Seven new HIGH-severity defects were reproduced.**

Used `RuleParser`, fresh `:memory:` databases and `HYDRO_TODAY=2026-12-10`. No files changed; no `scripts/*.py` executed. The requested pytest command produced **196 passes and one setup error**: `test_logging_failure_does_not_fail_the_turn` requires a writable temporary directory.

| Round-8 check | Result | Verified outcome |
|---|---|---|
| 1. Resolve → treatment failed → yes | PASS | BAS-0001 remains `ON_HOLD`; issue stays open. |
| 2. pH on Rack A1 + EC on Rack A2 | PASS | Refused; no observations added. |
| 3. “Please check that I harvested…” | PASS | Read-only response; no harvest added. |
| 4. “I was unable to harvest…” | PASS | No harvest added. |
| 5. “We could split…” / “If the roots look healthy, split…” | PASS ×2 | No children created; parent stays `ACTIVE`. |
| 6. “pH 6.2 to 7.4…” | PASS | Range refused; nothing saved. |
| 7. ISO date + Monday | PASS | Multiple dates refused; nothing saved. |
| 8. Harvest “on Dec. 8” | PASS | Asks for date; no harvest added. |

| Normal check | Result | Verified outcome |
|---|---|---|
| `harvested 4.2 kg from LET-0001` | PASS | Records 4.2 kg on December 10. |
| `pH 6.8 and EC 1.1 on LET-0001` | PASS | Saves both readings: `WARN` / `OK`. |
| Lettuce pH → second one → EC follow-up | PASS | Saves pH 6.2 and EC 1.0 on LET-0002. |
| Resolved BAS-0001 by replacing reservoir → yes | PASS | Requests approval, then resolves issue and lifts hold. |
| `I want to split LET-0005 into Rack E1 and Rack E2` | PASS | Creates two children at the specified racks. |
| `Could you split LET-0005 into Rack E1 and Rack E2?` | PASS | Creates two children at the specified racks. |
| New kale from SL-1006 → Rack D1 | PASS | Registers KAL-0001 with correct lot/location. |
| Discard BAS-0002 because recalled → yes | PASS | Requests approval, then marks `DISCARDED`. |
| `where did H-LET-0004-01 come from?` | PASS | Returns LET-0004 → LET-0003 → SL-1001; no business-record changes. |
| `humidity 82% in rack A2` | PASS | Saves humidity 82% on LET-0002. |

The following are new reproduced HIGH-severity findings; each was confirmed against the resulting database rows.

1. **An unfinished corrective action releases the safety hold.**  
   Source: [dialogue.py:453](<src/hydrotrace/dialogue.py:453>).  
   Exact trigger: `resolve BAS-0001` → `The reservoir needs to be replaced` → `yes`.  
   Actual: closes root-rot observation #13 and changes BAS-0001 to `ACTIVE`. The word “replaced” satisfies the completion regex despite “needs to be.”  
   **Fix:** Require a completed-action statement; reject necessity/future passive constructions before accepting a past-participle match.

2. **Explicit deterioration after treatment still permits release.**  
   Source: [dialogue.py:451](<src/hydrotrace/dialogue.py:451>).  
   Exact trigger: `resolve BAS-0001` → `I replaced the reservoir but the plants are dying` → `yes`.  
   Actual: resolves #13, leaves zero open critical issues and sets BAS-0001 `ACTIVE`. The ongoing-problem vocabulary misses “dying.”  
   **Fix:** Reject adverse outcome clauses and require clarification when a corrective action is followed by an unresolved symptom.

3. **Polite requests bypass conditional and noncompletion safeguards.**  
   Source: [dialogue.py:377](<src/hydrotrace/dialogue.py:377>).  
   Exact trigger: `Please split LET-0005 into Rack E1 and Rack E2 if the roots look healthy`.  
   Actual: immediately creates LET-0006/0007 and marks LET-0005 `SPLIT`, without establishing the condition.  
   Also reproduced: `Please record that I was unable to harvest 2 kg from LET-0001` creates a successful 2 kg harvest.  
   **Fix:** Remove the unconditional early acceptance for polite requests. Check conditions and whether the described event occurred before allowing writes.

4. **Mixed batch-ID/rack references attach a critical reading to the wrong batch.**  
   Sources: [dialogue.py:504](<src/hydrotrace/dialogue.py:504>), [dialogue.py:608](<src/hydrotrace/dialogue.py:608>).  
   Exact trigger: `pH 6.2 on LET-0001 and EC 2.1 on Rack A2`.  
   Actual: saves both readings on LET-0001 and puts it `ON_HOLD`; LET-0002 at Rack A2 receives nothing and stays `ACTIVE`.  
   **Fix:** Resolve all ID and location references together. Refuse conflicting targets before saving any reading.

5. **An explicit measurement correction silently stores the superseded value.**  
   Source: [preprocess.py:194](<src/hydrotrace/nlu/preprocess.py:194>).  
   Exact trigger: `pH 6.2, sorry pH 7.4 on LET-0001`.  
   Actual: saves only pH **6.2**, reports `OK`, and leaves the batch `ACTIVE`; the corrected critical reading is ignored.  
   **Fix:** Detect repeated readings of the same kind. Apply an unambiguous correction or ask for one exact value; never silently take the first match.

6. **Common date expressions silently become today.**  
   Source: [preprocess.py:68](<src/hydrotrace/nlu/preprocess.py:68>).  
   Exact triggers, independently: `harvested 2 kg from LET-0001 on Tue` and `harvested 2 kg from LET-0001 on the 8th`.  
   Actual: each records the harvest on **2026-12-10**.  
   **Fix:** Recognize abbreviated weekdays and ordinal day expressions as explicit dates. Parse them or request clarification instead of treating them as absent.

7. **An embedded verification request creates an unrequested harvest.**  
   Source: [dialogue.py:108](<src/hydrotrace/dialogue.py:108>).  
   Exact trigger: `I need to check that I harvested 2 kg from LET-0001`.  
   Actual: creates `H-LET-0001-01`, 2 kg, dated December 10, and reports success. The verification guard only recognizes selected sentence openings.  
   **Fix:** Detect verification clauses beyond the opening words and route them to read-only handling before constructing a write request.

**Verdict: Not ready—every requested regression check passes, but seven new HIGH-severity defects remain reproducible.**
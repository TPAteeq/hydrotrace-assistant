The supplied examples mostly pass, but several fixes remain incomplete.

Read-only validation: **116 tests passed**. Default pytest capture was blocked by the sandbox; `--capture=sys` worked except for one `tmp_path` fixture. That test’s logging-failure behavior passed a separate mocked check. All reproductions used fresh `:memory:` databases dated 2026-12-10. No files were changed, and neither writing script was executed.

“NOT FIXED” includes partial fixes that still fail a reproduced equivalent case.

| Item | Status | Reproduced evidence |
|---|---|---|
| **1. Negated aliases** | **NOT FIXED** | `do not divide` is rejected. However, `please do not write-off BAS-0002 because of recall` requests discard approval; `I have not cleared BAS-0001 after replacing the reservoir` actually releases its hold. |
| **2. New requests completing unfinished writes** | **NOT FIXED** | Both supplied sequences switch correctly. But `resolve BAS-0001` → `Have you resolved BAS-0001?` resolves the issue and releases the hold. |
| **3. Conflicting crop/location after chosen ID** | **NOT FIXED** | The supplied location conflict asks for clarification. Following that prompt with `not sure` nevertheless records 2 kg against LET-0004. |
| **8. Numeric suffixes** | **NOT FIXED** | `1e3 g` asks for weight; `1,200 g` correctly records 1.2 kg. Both `1e+3 g` and `1e-3 g` incorrectly record **0.003 kg**. |
| **9. Unsupported/invalid dates** | **FIXED** | Both `2026-02-300` and `May 5` ask for a date; neither creates a harvest. |
| **11. `root rot is not present`** | **FIXED** | Creates an INFO negative finding; LET-0005 remains ACTIVE. |
| **14. LLM-classified questions switching intent** | **FIXED** | Mocked LLM classification of `How are things going for LET-0001?` abandons the unfinished harvest and returns status; no harvest created. |
| **15. Anthropic null text block** | **FIXED** | Mocked `{"type":"text","text":null}` falls back to the rule parser without crashing. |
| **16. Additional split destinations replacing earlier ones** | **FIXED** | Rack E1 followed by `and Rack E2 and Rack E3` creates children at all three destinations. |
| **20. Printer `InvalidURL`** | **FIXED** | Bad-port and space-containing URLs return FAILED without escaping exceptions. |
| **COMMIT/RELEASE failures** | **FIXED** | Injected failures roll back the harvest, restore depth to zero and leave the connection usable. Also checked BEGIN/SAVEPOINT failures and nested rollback escalation. |
| **`not sure` after failed selector falling back to memory** | **FIXED** | Remember LET-0001 → harvest from Rack Z9 → `not sure` continues asking for a batch; no harvest. The conflict-prompt variant above remains broken. |
| **`cannot rule out root rot` becoming clean** | **FIXED** | Records CRITICAL and puts LET-0005 ON_HOLD. Equivalent uncertainty wording still fails below. |
| **Split source becoming destination** | **NOT FIXED** | The tested `split the lettuce in Rack A5 into…` works. `split LET-0005 in Rack A5` → `Rack E1 and Rack E2` creates **three** children, including Rack A5. |
| **False-success metric ignoring later repeats** | **FIXED** | Executed only the extracted aggregation block: a database mismatch or text/tool mismatch introduced in repeat two each increments the metric to 1. |

Additional reproduced failures, including the variants behind the incomplete fixes:

1. **HIGH — Negated resolution statements release holds.**  
   [rule_parser.py:61](<src/hydrotrace/nlu/rule_parser.py:61>)  
   **Trigger:** `I have not cleared BAS-0001 after replacing the reservoir`.  
   **Result:** SUCCESS; BAS-0001 becomes ACTIVE with its critical observation resolved. The negation grammar misses this construction; the positive intent grammar accepts `cleared`.  
   **Fix:** Apply negation to the same aliases and inflections accepted by action detection, including completed-action statements and `write-off`.

2. **HIGH — Conflict clarification can be bypassed by a non-answer.**  
   [dialogue.py:290](<src/hydrotrace/dialogue.py:290>), [dialogue.py:423](<src/hydrotrace/dialogue.py:423>)  
   **Trigger:** `harvested from LET-0001` → `2 kg from Rack A3` → `not sure` or `yes`.  
   **Result:** Records a new 2 kg harvest on LET-0004 without choosing either offered batch. Conflicting selectors are copied back into the frame and automatically resolved before the “already asked” guard runs.  
   **Fix:** Keep the conflict pending until the current reply supplies an explicit selection; do not resolve stale conflicting selectors automatically.

3. **HIGH — Signed exponents still produce silently incorrect weights.**  
   [preprocess.py:26](<src/hydrotrace/nlu/preprocess.py:26>)  
   **Trigger:** `harvested 1e+3 g from LET-0001`, or `1e-3 g`.  
   **Result:** Both store 0.003 kg by extracting the final `3`.  
   **Fix:** Recognize complete numeric tokens, then either parse scientific notation or reject the entire token, including exponent signs.

4. **HIGH — Source racks still enter split destination lists.**  
   [dialogue.py:199](<src/hydrotrace/dialogue.py:199>), [preprocess.py:232](<src/hydrotrace/nlu/preprocess.py:232>)  
   **Triggers:** The two-turn source-rack example in the table; also `I want to split LET-0005 in Rack A5 into Rack E1 and Rack E2`.  
   **Result:** Children at A5, E1 and E2. In the latter case, the first direction match is the `to` in `want to`.  
   **Fix:** Separate source and destination clauses explicitly; populate destinations only from destination wording.

5. **HIGH — Questions, uncertainty and ongoing disease satisfy “corrective action.”**  
   [dialogue.py:225](<src/hydrotrace/dialogue.py:225>), [dialogue.py:270](<src/hydrotrace/dialogue.py:270>)  
   **Trigger:** After `resolve BAS-0001`, reply with `not sure`, `root rot is still present`, or `Have you resolved BAS-0001?`.  
   **Result:** Each resolves the critical observation and releases the hold. Same-intent classification bypasses command-switch checks, and arbitrary text satisfies the resolution slot.  
   **Fix:** Reject non-answers and ongoing-issue reports as resolutions; route questions to queries even when classified under the pending intent.

6. **HIGH — Negation still turns unresolved disease into a clean finding.**  
   [rules.py:74](<src/hydrotrace/rules.py:74>)  
   **Trigger:** `observed cannot exclude root rot on LET-0005` or `observed no improvement in root rot on LET-0005`.  
   **Result:** INFO “no root rot found”; a subsequent 2 kg harvest succeeds. Conversely, `observed we ruled out root rot on LET-0005` incorrectly creates a CRITICAL hold.  
   **Fix:** Determine what the negation applies to. Require affirmative evidence of absence for clean findings; distinguish inability to exclude disease from successfully ruling it out.

7. **MEDIUM — Legitimate answers are discarded as new commands.**  
   [dialogue.py:223](<src/hydrotrace/dialogue.py:223>)  
   **Triggers:** `harvested 2 kg` → `Could you use LET-0001 please?`; `resolve BAS-0001` → `measured pH 6.1 and replaced the reservoir`.  
   **Result:** The first abandons the harvest for status; the second abandons resolution and logs pH instead.  
   **Fix:** Evaluate whether the reply answers the requested slot before treating politeness, sentence length or an early keyword as a new command.

8. **MEDIUM — Split clarification drops valid source/destination answers.**  
   [dialogue.py:261](<src/hydrotrace/dialogue.py:261>)  
   **Triggers:** `split into Rack E1 and Rack E2` → `Rack A5`; `split` → `LET-0005 into Rack E1 and Rack E2`.  
   **Result:** The first keeps asking for a batch; the second asks for destinations already supplied.  
   **Fix:** Interpret a location answer as a source when selecting the batch, and preserve explicit destinations regardless of which slot was being requested.

9. **MEDIUM — Printer acceptance can be reported as “nothing changed; retry.”**  
   [tools.py:270](<src/hydrotrace/tools.py:270>), [tools.py:52](<src/hydrotrace/tools.py:52>)  
   **Trigger:** Mock printer accepts one request with HTTP 200, then audit persistence raises `sqlite3.OperationalError`.  
   **Result:** FAILED response says “Nothing was changed” and invites retry, despite the accepted submission. SQLite rollback cannot undo that external action.  
   **Fix:** Track printer jobs durably with idempotency keys and distinguish accepted submissions from database failures; avoid unconditional retry advice.

**Verdict: Not ready—reproduced paths still corrupt traceability records and release unresolved safety holds.**
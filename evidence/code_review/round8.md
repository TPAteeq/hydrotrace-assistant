All requested regressions and normal flows passed. Pytest: **186 passed, 1 setup error** because `tmp_path` requires a filesystem write blocked by the read-only environment. Probes used `RuleParser`, fresh seeded `:memory:` databases, and `HYDRO_TODAY=2026-12-10`. No files were modified or `scripts/*.py` run.

| Round-7 check | Result |
|---|---|
| 1. Resolve → reservoir replaced but problem persists → yes | **PASS:** BAS-0001 remains ON_HOLD; issue remains open. |
| 2. “Check that I harvested…” | **PASS:** no harvest written. |
| 3. “We may split…” / “I have yet to harvest…” | **PASS:** no split or harvest written. |
| 4. Harvest “2 to 3 kg” | **PASS:** requests exact weight; writes nothing. |
| 5. pH yesterday and EC today | **PASS:** refuses multiple dates; neither observation saved. |
| 6. Harvest Monday | **PASS:** requests a date; no harvest saved. |
| 7. Fahrenheit / S/m | **PASS:** stores 4.4 C; refuses EC in S/m without writing. |

| Normal check | Result |
|---|---|
| `harvested 4.2 kg from LET-0001` | **PASS:** records 4.2 kg dated 2026-12-10. |
| `pH 6.8 and EC 1.1 on LET-0001` | **PASS:** records both, respectively WARN and OK. |
| `log pH 6.2 for the lettuce` → `the second one` → `and EC 1.0 as well` | **PASS:** both readings belong to LET-0002. |
| `resolved the issue on BAS-0001 by replacing the reservoir` → `yes` | **PASS:** confirmation resolves the issue and releases the hold. |
| `I want to split LET-0005 into Rack E1 and Rack E2` | **PASS:** creates LET-0006/0007 at those racks, preserving lineage. |
| `new kale batch from seed lot SL-1006` → `Rack D1` | **PASS:** creates KAL-0001 with the correct lot and rack. |
| `discard BAS-0002 because the seed lot was recalled` → `yes` | **PASS:** confirmation marks it DISCARDED and records the reason. |
| `where did H-LET-0004-01 come from?` | **PASS:** returns LET-0004 → LET-0003 → SL-1001; no business records changed. |

Additional **HIGH-severity defects**, reproduced with ordinary grower messages:

1. **Failed treatment still releases a safety hold.**  
   [dialogue.py:448](<src/hydrotrace/dialogue.py:448>)  
   **Trigger:** `resolve BAS-0001` → `I replaced the reservoir but the treatment failed` → `yes`.  
   **Observed:** root-rot observation #13 becomes resolved and BAS-0001 becomes ACTIVE. The failure wording passes the completed-action check.  
   **Fix:** reject explicit unsuccessful outcomes before offering resolution approval; retain the hold when treatment failed.

2. **Readings for different racks are assigned to the first batch.**  
   [preprocess.py:264](<src/hydrotrace/nlu/preprocess.py:264>)  
   **Trigger:** `pH 6.2 on Rack A1 and EC 2.1 on Rack A2`.  
   **Observed:** both readings are saved on LET-0001. Its hold activates incorrectly; LET-0002 at Rack A2 receives no reading and stays ACTIVE.  
   **Fix:** detect multiple observation targets, including locations, and require separate messages unless each reading can be reliably associated with its batch.

3. **Adding “Please” turns a verification into a harvest write.**  
   [dialogue.py:107](<src/hydrotrace/dialogue.py:107>)  
   **Trigger:** `Please check that I harvested 2 kg from LET-0001`.  
   **Observed:** creates H-LET-0001-01 for 2 kg. Following an actual harvest entry, the same verification creates a duplicate H-LET-0001-02.  
   **Fix:** recognize polite prefixes before verification phrases and classify the outer request before embedded action verbs.

4. **An inability to harvest is recorded as a completed harvest.**  
   [rule_parser.py:85](<src/hydrotrace/nlu/rule_parser.py:85>)  
   **Trigger:** `I was unable to harvest 2 kg from LET-0001`.  
   **Observed:** records a successful 2 kg harvest dated today.  
   **Fix:** treat inability and failed-attempt wording as noncompletion before extracting an executable harvest intent.

5. **Tentative or conditional splits execute immediately.**  
   [dialogue.py:114](<src/hydrotrace/dialogue.py:114>)  
   **Triggers, independently:** `We could split LET-0005 into Rack E1 and Rack E2`; `If the roots look healthy, split LET-0005 into Rack E1 and Rack E2`.  
   **Observed:** each creates two children and marks LET-0005 SPLIT without establishing an unconditional instruction or checking the stated condition.  
   **Fix:** reject speculative and unresolved conditional actions while preserving explicit requests such as “I want to split”.

6. **A measurement range becomes a misleading safe reading.**  
   [preprocess.py:185](<src/hydrotrace/nlu/preprocess.py:185>)  
   **Trigger:** `pH 6.2 to 7.4 on LET-0001`.  
   **Observed:** stores only pH 6.2, classified OK; discards the critical upper endpoint and leaves the batch ACTIVE.  
   **Fix:** detect measurement ranges before scalar extraction and request an exact reading or explicitly support ranges.

7. **Mixed date formats still collapse distinct observation dates.**  
   [preprocess.py:321](<src/hydrotrace/nlu/preprocess.py:321>)  
   **Trigger:** `pH 6.2 on LET-0001 on 2026-12-08 and EC 1.1 on Monday`.  
   **Observed:** saves both observations on December 8, although Monday is December 7. The date counter excludes weekdays, and ISO parsing returns before checking them.  
   **Fix:** collect all date expressions, including unsupported ones, before choosing a date; refuse unresolved multiple-date messages.

8. **A conventional abbreviated date silently becomes today.**  
   [preprocess.py:68](<src/hydrotrace/nlu/preprocess.py:68>)  
   **Trigger:** `harvested 2 kg from LET-0001 on Dec. 8`.  
   **Observed:** stores `harvested_on=2026-12-10` instead of December 8.  
   **Fix:** recognize dotted month abbreviations, or flag them for clarification instead of falling back to today.

**Verdict: FAIL — all requested checks pass, but eight additional HIGH-severity defects remain reproducible.**
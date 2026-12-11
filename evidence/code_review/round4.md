Read-only checks completed using Python 3.9 and seeded `:memory:` databases. Tests: **136 passed; one fixture error** because `tmp_path` could not create a directory. No files were written or `scripts/*.py` run.

“FIXED” below refers to the exact round-3 triggers.

| Round-3 item | Result | Reproduced evidence |
|---|---|---|
| `I have not cleared BAS-0001 after replacing the reservoir` | FIXED | No action; batch remains `ON_HOLD`, including after `yes`. |
| `please do not write-off BAS-0002 because of recall` | FIXED | No approval created; batch remains `ACTIVE`. |
| `resolve BAS-0001` → question / `not sure` / `root rot is still present` | FIXED | Each answer is rejected; hold remains. Subsequent confirmation handling has a new bypass below. |
| Harvest conflict → `not sure` / `yes` / `Rack A3` | FIXED | Continues asking; no harvest added. Explicit `2` records against `LET-0004`. |
| `harvested 1e+3 g from LET-0001` | FIXED | Asks for weight; no harvest added. |
| `split LET-0005 in Rack A5` → `Rack E1 and Rack E2` | FIXED | Exactly two children, at E1 and E2. |
| `I want to split LET-0005 in Rack A5 into Rack E1 and Rack E2` | FIXED | Exactly the requested destinations. |
| `cannot exclude root rot`; `no improvement in root rot` | FIXED | Both create `CRITICAL` observations and apply `ON_HOLD`. |
| `observed we ruled out root rot on LET-0005` | FIXED | Creates an `INFO` negative finding; batch remains `ACTIVE`. |
| `harvested 2 kg` → `Could you use LET-0001 please?` | FIXED | Records exactly 2 kg against `LET-0001`. |
| Resolution: `measured pH 6.1 and replaced the reservoir` | FIXED | Returns `PENDING_APPROVAL`; only subsequent `yes` releases hold. |
| Split clarification answers | FIXED | Destinations-first → `Rack A5`, `split` → batch plus destinations, and appended destinations all produce correct children. |
| Printer accepts, then audit fails | FIXED | Mocked HTTP 200 followed by SQLite audit failure returns `FAILED`, `external_done=True`, acceptance warning and “Do not repeat”; no “Nothing was changed.” |

**Newly reproduced HIGH findings**

1. **Invalid corrective-action text can still release a safety hold.**  
   Location: [dialogue.py:330](<src/hydrotrace/dialogue.py:330>).  
   Exact trigger: `resolve BAS-0001` → `not sure` → `yes` → `yes`. The first `yes` becomes the corrective action; the second resolves the critical observation and changes `ON_HOLD` to `ACTIVE`, storing resolution `"yes"`. Independently, `resolve BAS-0001` → `root rot is present` → `yes`, and the same sequence with `the reservoir has not been replaced`, also release the hold.  
   **Fix:** Reject confirmation-only answers as resolution text, reject ongoing-disease assertions without requiring an uncertainty keyword, and validate negation of corrective actions before creating approval.

2. **Confirmation resolves critical issues that were never presented for approval.**  
   Locations: [dialogue.py:553](<src/hydrotrace/dialogue.py:553>), [repository.py:194](<src/hydrotrace/repository.py:194>).  
   Exact trigger: session A sends `resolved BAS-0001 by replacing the reservoir`; session B sends `observed e. coli on BAS-0001`; session A sends `yes`. Approval originally listed only root rot #13. Confirmation closes **both #13 and new E. coli #14**, assigns both the reservoir resolution, and releases the hold.  
   **Fix:** Bind approval to specific observation IDs or a revision. Revalidate on confirmation; newly reported critical observations must remain unresolved and retain the hold.

3. **Questions execute harvests and splits immediately.**  
   Location: [nlu/rule_parser.py:90](<src/hydrotrace/nlu/rule_parser.py:90>).  
   Exact triggers, independently: `Have you harvested 2 kg from LET-0001?` inserts `H-LET-0001-01` with 2 kg; `Was LET-0005 split into Rack E1 and Rack E2?` creates two children and marks the parent `SPLIT`. Both return `SUCCESS`.  
   **Fix:** Distinguish questions about completed actions from instructions or reports before dispatching writes. Route these questions to history/status or clarification.

4. **A source-only clarification becomes an unauthorized split destination.**  
   Location: [dialogue.py:315](<src/hydrotrace/dialogue.py:315>).  
   Exact trigger: `split LET-0005 into Rack E1` → `from Rack A5`. The assistant creates children at **E1 and A5** and marks the parent `SPLIT`, despite receiving only one destination. `_split_answer` uses every location when no direction word appears, overriding the parser’s source classification.  
   **Fix:** Preserve `source_location` during clarification, exclude it from destinations, and continue asking until two actual destinations exist.

5. **An uncertain ID mention bypasses strict conflict selection.**  
   Locations: [dialogue.py:299](<src/hydrotrace/dialogue.py:299>), [dialogue.py:463](<src/hydrotrace/dialogue.py:463>).  
   Exact trigger: `harvested from LET-0001` → `2 kg from Rack A3` → `I am not sure whether it was LET-0004`. This inserts `H-LET-0004-02` with 2 kg and reports success. Merely extracting an ID clears `strict`, despite explicit uncertainty.  
   **Fix:** Require an affirmative selection in strict mode; uncertain or conditional mentions must leave the conflict pending.

6. **Negating “ruled out” records a false clean finding.**  
   Location: [rules.py:80](<src/hydrotrace/rules.py:80>).  
   Exact trigger: `observed we have not ruled out root rot on LET-0005`. The stored observation is `clear / INFO / checked, no root rot found`; the batch remains `ACTIVE`. The absence matcher recognizes the suffix `ruled out` without accounting for its negation.  
   **Fix:** Validate negation scope around absence expressions. “Have not ruled out” must produce a critical suspected finding and apply the hold.

Verdict: **NOT READY: six reproduced HIGH-severity defects remain despite the exact round-3 regressions passing.**
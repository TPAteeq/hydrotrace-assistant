**The test suite passes, but several reported defects remain reproducible.** I ran all 90 tests on Python 3.9.6 with file writes blocked, bytecode/cache writes disabled, memory-only capture, and the unused `tmp_path` fixture replaced. All 13 scenarios also passed through `run_one()` on fresh `:memory:` databases; I did **not** run the file-writing scenario entry point. No files were modified.

“NOT FIXED” includes partial fixes where another input reproduces the reported failure.

| # | Reported defect | Status | Verification |
|---|---|---|---|
| 1 | Negated commands execute | **NOT FIXED** | `please do not divide LET-0005 into Rack E1 and Rack E2` actually splits it. Negation detection omits supported aliases such as `divide`, `transplant`, and `sow`. |
| 2 | New commands complete unfinished writes | **NOT FIXED** | `harvested 2 kg` → `pH 6.2 on LET-0001` records the harvest. Also, `resolve BAS-0001` → `Could you please give me the status of BAS-0001` resolves its issues. |
| 3 | Explicit crop/location selectors lose to context | **NOT FIXED** | `harvested from LET-0001` → `2 kg from Rack A3` saves against LET-0001, although Rack A3 contains LET-0004. Failed selectors also fall back to memory on subsequent replies; see finding 2. |
| 4 | Multiple batch IDs in one message | **FIXED** | Multiple distinct explicit batch IDs are rejected before writes. Regression test passes. |
| 5 | Operation and audit are not atomic | **FIXED** | Operation, status changes, and audit share a transaction/savepoint; audit and DML failures roll back together. Transaction **finalization** has a separate defect below. |
| 6 | Logging/session failures misreport saves | **FIXED** | Logging `OSError` is nonfatal; session-save exceptions roll back business writes. Both regression tests pass. |
| 7 | Only the first issue is retained | **FIXED** | `yellowing and mould` retains both and receives CRITICAL severity. |
| 8 | Numeric suffix matching | **NOT FIXED** | `.5 kg` is corrected, but `harvested 1e3 g from LET-0001` saves **0.003 kg**, extracting the suffix `3`. `1,200 g` becomes 0.2 kg. |
| 9 | Invalid dates become today | **NOT FIXED** | `harvested 2 kg from LET-0001 on 2026-02-300` saves with today’s date. `May 5` is also silently ignored. |
| 10 | Stale batch context after tracing | **FIXED** | Successful harvest tracing updates `current_batch`; the subsequent observation targets the traced batch. |
| 11 | Negated issues become disease reports | **NOT FIXED** | `observed root rot is not present on LET-0005` records CRITICAL root rot and applies a hold. Only preceding negators are examined. |
| 12 | Micro sign in conductivity units | **FIXED** | Normalization handles both µ and μ; `EC 1200 µS/cm` becomes 1.2 mS/cm. |
| 13 | Fahrenheit with “degrees” | **FIXED** | `water temp 32 degrees F` becomes 0°C. |
| 14 | LLM confidence prevents intent switching | **NOT FIXED** | The confidence cutoff is gone, but switching now depends on rule-parser keywords. With a mocked correct LLM `batch_status` result, `harvested 2 kg` → `How are things going for LET-0001?` still records a harvest. |
| 15 | Malformed LLM JSON crashes | **NOT FIXED** | Model JSON and slot-shape cases are handled, but an Anthropic response containing `{"content":[{"type":"text","text":null}]}` raises uncaught `TypeError` during joining. |
| 16 | Split destinations forgotten during clarification | **NOT FIXED** | `split LET-0005 into Rack E1` → `and Rack E2 and Rack E3` creates children only at E2/E3. Two incoming locations replace the earlier list. |
| 17 | Ordinals beyond third | **FIXED** | Fourth–tenth word forms and numeric selections through 50 work; out-of-range choices are checked. |
| 18 | Longer IDs | **FIXED** | Recognition now accommodates six-digit batch numbers and four-digit harvest suffixes, including `H-LET-0001-100`. |
| 19 | FAILED readiness rendering crashes | **FIXED** | FAILED/BLOCKED results render before action-specific renderers access data. Regression passes. |
| 20 | Malformed printer URL crashes | **NOT FIXED** | `http://127.0.0.1:badport` and `http://local host/` raise uncaught `http.client.InvalidURL`. The exception handler does not cover it. |
| 21 | Later scenario-repeat failures ignored | **FIXED** | The aggregation loop marks the scenario failed when a later repeat fails. A separate reporting-metric defect remains below. |
| 22 | `--db :memory: --seed` loses data | **FIXED** | Seeding uses the application’s connection. A CLI smoke check successfully queried the seeded batch. |
| 23 | Query filter lost after clarification | **FIXED** | `show pH history` → `LET-0001` retains the pH filter. |
| 24 | README printer wording | **FIXED** | README correctly describes configured HTTP printing, 2xx acceptance, and failure when unconfigured. |

Additional defects in the fixes:

1. **High — COMMIT/RELEASE errors bypass rollback.**  
   Location: [repository.py:55](<src/hydrotrace/repository.py:55>).

   **Trigger:** Run `harvested 2 kg from LET-0001` while a SQLite authorizer rejects the first `RELEASE sp1`. The reply says FAILED and “nothing was saved,” yet the harvest commits with both SUCCESS and FAILED audit rows. Rejecting COMMIT instead leaves `_depth == 0` while `conn.in_transaction` remains true; subsequent turns fail with “cannot start a transaction within a transaction.” A real deferred-foreign-key COMMIT failure reproduces that stranded connection.

   **Suggested fix:** Include COMMIT/RELEASE inside exception handling, roll back the appropriate scope on finalization failure, and restore depth in `finally`. Confirm rollback before returning “nothing was saved.”

2. **High — Failed batch clarification removes the constraint and permits a wrong-batch write.**  
   Location: [dialogue.py:362](<src/hydrotrace/dialogue.py:362>), with inherited-ID precedence at [dialogue.py:333](<src/hydrotrace/dialogue.py:333>).

   **Trigger:** `status LET-0001` → `harvested 2 kg from Rack Z9` → `not sure`. The final reply successfully records a harvest against LET-0001. The unmatched selector was deleted, allowing memory fallback.

   **Suggested fix:** Preserve an unresolved-target constraint and require an actual selection before proceeding. When a clarification supplies a new crop/location, re-resolve or explicitly reconcile it with the frame’s existing batch ID.

3. **High — Negation handling converts uncertainty into a false clean finding.**  
   Location: [rules.py:67](<src/hydrotrace/rules.py:67>).

   **Trigger:** `observed cannot rule out root rot on LET-0005` stores “checked, no root rot found” as INFO. A subsequent harvest succeeds.

   **Suggested fix:** Interpret negation scope and uncertainty phrases before classifying absence. “Cannot rule out” must remain uncertain or prompt clarification; it must not generate a definitive clean finding.

4. **High — Split source locations become extra destinations.**  
   Locations: [dialogue.py:344](<src/hydrotrace/dialogue.py:344>) and [preprocess.py:211](<src/hydrotrace/nlu/preprocess.py:211>).

   **Trigger:** `split the lettuce in Rack A5 into Rack E1 and Rack E2` → `LET-0005`. The assistant creates **three** children: at A5, E1, and E2.

   **Suggested fix:** Extract source and destination locations separately. Use the source location to resolve the parent, and pass only destinations to `split_batch()`.

5. **Medium — Later-repeat database failures disappear from the false-success metric.**  
   Location: [run_scenarios.py:122](<scripts/run_scenarios.py:122>).

   **Trigger:** Repeat 1 passes; repeat 2 reports SUCCESS but fails a database check. Aggregation prefixes the failure with `repeat 2:`, while the metric requires `startswith("db check")`. The scenario correctly fails, but `false_success_turns` remains zero. I verified this by executing only the relevant AST statements in memory.

   **Suggested fix:** Retain structured failure types and per-repeat turns, then calculate the metric across every repeat.

**Verdict: Not ready—passing tests still miss unintended writes, incorrect traceability records, and transaction-finalization failures.**
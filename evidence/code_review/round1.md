Reviewed all requested files without modifying them. All **55 tests and 13 scenarios pass on Python 3.9.6**. The additional checks below used in-memory databases and mocked failures. Examples assume freshly seeded demo data dated `2026-12-10`.

1. **High — [nlu/rule_parser.py:68](<src/hydrotrace/nlu/rule_parser.py:68>): Negated commands can execute destructive actions.**  
   Input: `please do not split LET-0005 into Rack E1 and Rack E2`. The denial regex only matches at the beginning, so this splits the batch and returns `[SUCCESS]`.  
   **Fix:** Detect negation governing the action, including polite prefixes, before matching executable intents.

2. **High — [dialogue.py:182](<src/hydrotrace/dialogue.py:182>): New questions can complete unfinished writes.**  
   Input sequence: `harvested 2 kg` → `status LET-0001`. The status request supplies the missing batch and records a harvest. More seriously, `resolve BAS-0001` → `status BAS-0001` stores the status question as the corrective action and releases the root-rot hold.  
   **Fix:** Recognize explicit new commands before slot filling; do not treat every free-text reply as an answer.

3. **High — [dialogue.py:294](<src/hydrotrace/dialogue.py:294>): Explicit batch selectors are silently ignored.**  
   Input sequence: `status LET-0001` → `harvested 2 kg from Rack Z9`. Although Rack Z9 has no batch, the harvest is saved against remembered LET-0001. Separately, `pH 6.2 on basil in Rack A1` writes to lettuce LET-0001 because location takes precedence over crop.  
   **Fix:** Apply supplied selectors together and request clarification on conflicts or no matches. Do not substitute remembered context for an explicit unmatched selector.

4. **High — [nlu/preprocess.py:162](<src/hydrotrace/nlu/preprocess.py:162>): Measurements for multiple batches are assigned to the first batch.**  
   Input: `pH 6 on LET-0001 and EC 1.4 on LET-0002`. Both measurements are saved on LET-0001. Extraction notices multiple IDs, but execution ignores `batch_ids`.  
   **Fix:** Reject requests containing multiple distinct targets until measurements can be associated with their respective batches.

5. **High — [tools.py:163](<src/hydrotrace/tools.py:163>): Operations commit before auditing, then falsely report that nothing was saved.**  
   Trigger: make inserts into `audit_log` fail, then submit `harvested 2 kg from LET-0001`. The harvest exists, but the reply says `[FAILED] Database error, nothing was saved`. Likewise, failure while applying a hold leaves a committed critical observation on an ACTIVE batch. This contradicts README’s failure guarantee.  
   **Fix:** Make each business operation and its audit atomic. Move transaction ownership out of individually committing repository helpers.

6. **High — [app.py:35](<src/hydrotrace/app.py:35>): Logging or session-save failures hide completed writes and invite duplicates.**  
   Trigger: set `HYDRO_LOG_PATH=/dev/null/turns.jsonl`, then submit `harvested 2 kg from LET-0001`. The harvest commits before logging raises; the interactive CLI reports “Nothing was saved for this message.” A failure saving dialogue state has the same problem. Retrying creates another harvest.  
   **Fix:** Make turn logging best-effort, coordinate session persistence with business transactions, and never infer rollback from an arbitrary exception.

7. **High — [nlu/preprocess.py:196](<src/hydrotrace/nlu/preprocess.py:196>): Reporting multiple problems can drop the critical one.**  
   Input: `observed yellowing and mould on LET-0001`. Only `yellowing` is retained, producing WARN instead of the critical mould report. A subsequent `harvested 2 kg from LET-0001` succeeds.  
   **Fix:** Extract all reported problems, or retain the full observation and classify all relevant terms.

8. **High — [nlu/preprocess.py:36](<src/hydrotrace/nlu/preprocess.py:36>): Numeric regexes can match a suffix of the supplied number.**  
   Input: `harvested .5 kg from LET-0001` saves **5 kg**. `EC .8 mS/cm on LET-0001` saves **8 mS/cm**, applying a critical hold.  
   **Fix:** Support leading-decimal numbers and enforce complete numeric-token boundaries; reject unsupported numeric formats instead of matching their suffixes.

9. **Medium — [nlu/preprocess.py:85](<src/hydrotrace/nlu/preprocess.py:85>): Invalid or unsupported explicit dates become today.**  
   Input: `harvested 2 kg from LET-0001 on 2026-02-30` saves a harvest dated `2026-12-10`. Replacing the date with `tomorrow` also saves today, bypassing future-date validation.  
   **Fix:** Distinguish an absent date from an invalid/unrecognized supplied date. Reject or clarify the latter.

10. **Medium — [dialogue.py:361](<src/hydrotrace/dialogue.py:361>): Tracing a harvest leaves stale batch context.**  
    Input sequence: `status LET-0001` → `trace H-LET-0004-01` → `pH 6.2 on it`. The observation goes to LET-0001 even though the immediately preceding trace concerns LET-0004. Only `last_harvest` is updated.  
    **Fix:** Update batch context from a successful harvest trace, or clarify references when batch and harvest contexts disagree.

11. **Medium — [nlu/preprocess.py:196](<src/hydrotrace/nlu/preprocess.py:196>): Negated observations become positive disease reports.**  
    Input: `observed no aphids on LET-0001`. The assistant records aphids as CRITICAL and places the batch ON_HOLD.  
    **Fix:** Preserve negation when extracting problems; record absence as a note rather than an active issue.

12. **Medium — [nlu/preprocess.py:63](<src/hydrotrace/nlu/preprocess.py:63>): Unicode normalization breaks microSiemens conversion.**  
    Input: `EC 1.2 µS/cm on LET-0001` saves `1.2 mS/cm`. NFKC changes `µ` to Greek `μ`, which the unit regex and conversion check do not recognize. The conversion is lost by a factor of 1,000.  
    **Fix:** Canonicalize both micro characters to the same representation before unit parsing.

13. **Medium — [nlu/preprocess.py:113](<src/hydrotrace/nlu/preprocess.py:113>): Fahrenheit written with “degrees” is stored as Celsius.**  
    Input: `water temp 32 degrees F on LET-0001` saves `32 C`, rather than `0 C`. The label-based regex captures the number without its unit and prevents the fallback unit regex from running.  
    **Fix:** Parse the complete temperature/unit expression consistently across both patterns.

14. **Medium — [dialogue.py:183](<src/hydrotrace/dialogue.py:183>): Successful LLM parses cannot switch an unfinished intent.**  
    The switching threshold is `0.9`, but LLMParser always returns `0.85`. With mocked valid LLM classifications, `harvested from LET-0001` → `where did H-LET-0004-01 come from?` keeps asking for harvest weight.  
    **Fix:** Use consistent confidence semantics across parsers, or identify explicit intent changes independently of that threshold.

15. **Medium — [nlu/llm_parser.py:123](<src/hydrotrace/nlu/llm_parser.py:123>): Malformed model response shapes crash instead of falling back.**  
    Trigger: for `pH 6.1 on LET-0001`, return `{"intent":"log_observation","slots":"oops"}` from the model. Parsing raises `AttributeError`. A null completion raises `TypeError` before fallback.  
    **Fix:** Validate completion text and JSON field types, and convert schema failures into `LLMError`.

16. **Medium — [dialogue.py:203](<src/hydrotrace/dialogue.py:203>): Split slot filling forgets previously supplied destinations.**  
    Input sequence: `split LET-0005 into Rack E1` → `and Rack E2`. The second reply replaces the destination list, so the assistant now says it only has Rack E2. The UC6 scenario claims to test retaining the first destination but repeats both destinations instead.  
    **Fix:** Accumulate destination answers while filling that slot, with explicit handling for corrections.

17. **Medium — [nlu/preprocess.py:49](<src/hydrotrace/nlu/preprocess.py:49>): Disambiguation offers choices the parser cannot select.**  
    Input sequence: `log pH 6.2 for lettuce` → `4`. Four batches are offered, but only ordinals one through three are recognized. `the fourth one` also fails.  
    **Fix:** Accept arbitrary numeric selections and validate them against the displayed choices.

18. **Medium — [nlu/preprocess.py:28](<src/hydrotrace/nlu/preprocess.py:28>): Generated harvest IDs eventually exceed the parser’s accepted format.**  
    After creating 100 harvests for LET-0001, submit `trace H-LET-0001-99`, then `print label for H-LET-0001-100`. The three-digit suffix is not recognized, so label printing silently targets remembered harvest **99**. Batch IDs have a similar four-digit limit.  
    **Fix:** Match the unbounded numeric identifiers the repository generates; never substitute context when an explicit identifier is malformed.

19. **Medium — [responder.py:59](<src/hydrotrace/responder.py:59>): Failed readiness checks crash during rendering.**  
    Trigger: make `get_seed_lot` raise `sqlite3.OperationalError`, then ask `can I harvest LET-0001?`. The coordinator returns FAILED, but rendering excludes readiness from generic failure handling and accesses missing `data["batch"]`, raising `KeyError`.  
    **Fix:** Render BLOCKED/FAILED readiness results before calling the success-data renderer.

20. **Medium — [tools.py:256](<src/hydrotrace/tools.py:256>): Malformed printer URLs escape error handling.**  
    Trigger: configure `HYDRO_LABEL_PRINTER_URL=not-a-url`, then submit `print label for H-LET-0004-01`. Constructing `urllib.request.Request` raises `ValueError` outside the `try`; `--once` consequently exits with an exception.  
    **Fix:** Include request construction in the guarded block and validate the configured URL.

21. **Medium — [scripts/run_scenarios.py:110](<scripts/run_scenarios.py:110>): Failures in later repetitions still produce a passing report and exit status.**  
    Trigger: run with `--repeats 2` where a scenario passes the first execution and fails the second, as can happen with the optional LLM backend. This emits a warning but retains the first result and exits `0`; confirmed with mocked alternating results.  
    **Fix:** Aggregate failures across every repetition and return nonzero if any execution fails.

22. **Medium — [cli.py:32](<src/hydrotrace/cli.py:32>): CLI seeding loses an in-memory database.**  
    Input: `--db :memory: --seed --once "list batches"`. Seeding creates and closes one connection; the application opens a separate empty database and reports no matching batches.  
    **Fix:** Seed the application’s existing connection when using `:memory:`.

23. **Low — [dialogue.py:366](<src/hydrotrace/dialogue.py:366>): Clarification loses the requested measurement filter.**  
    Input sequence: `show pH history` → `LET-0001`. The response includes temperature and EC because execution reads `query_kind` from the latest reply instead of the saved frame.  
    **Fix:** Read the filter from accumulated frame slots and preserve it across clarification.

24. **Low — [README.md:132](<README.md:132>): The printer is described as a disclosed stub, but configured printing performs real HTTP requests.**  
    Trigger: configure a printer endpoint returning HTTP 204 and request `print label for H-LET-0004-01`. The code POSTs to it and returns `[SUCCESS]`, without a simulation disclaimer.  
    **Fix:** Document the actual configured/unconfigured behavior, or implement an explicitly simulated integration.

Verdict: The tested happy paths pass, but confirmed data-integrity, dialogue-state, and failure-reporting defects make the assistant unreliable for traceability.
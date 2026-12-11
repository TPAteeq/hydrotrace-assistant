# UC3: Ambiguous crop reference, clarification, then context reuse

Type: multi-turn. Goal: Four lettuce batches match, so the assistant asks which one and then remembers the answer.

Result: **PASS**

**Turn 1, user:** `log pH 6.2 for the lettuce`

```text
There are 4 matching lettuce batches:
  1. LET-0001 at Rack A1 (ACTIVE, sown 2026-10-31)
  2. LET-0002 at Rack A2 (ACTIVE, sown 2026-11-22)
  3. LET-0004 at Rack A3 (ACTIVE, sown 2026-10-26)
  4. LET-0005 at Rack A5 (ACTIVE, sown 2026-10-26)
Which one do you mean?
```
intent=log_observation, statuses=-, asked=batch_id, parser=rule

**Turn 2, user:** `the second one`

```text
[SUCCESS] Logged pH 6.2 on LET-0002 (observation #14). Severity OK: within target 5.5-6.5.
```
intent=log_observation, statuses=['SUCCESS'], asked=-, parser=rule

**Turn 3, user:** `and EC 1.0 as well`

```text
(Using LET-0002 from earlier in our conversation.)
[SUCCESS] Logged EC 1 mS/cm on LET-0002 (observation #15). Severity OK: within target 0.8-1.2.
```
intent=log_observation, statuses=['SUCCESS'], asked=-, parser=rule

**Turn 4, user:** `what about its pH history?`

```text
(Using LET-0002 from earlier in our conversation.)
LET-0002: lettuce Lollo Rosso, Rack A2, NFT, ACTIVE, day 18, seed lot SL-1003
Latest pH readings:
  - 2026-12-10  pH 6.2  [OK]
  - 2026-12-07  pH 5.9  [OK]
Open critical issues: none
```
intent=batch_status, statuses=['SUCCESS'], asked=-, parser=rule


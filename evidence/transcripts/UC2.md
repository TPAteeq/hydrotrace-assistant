# UC2: Out-of-range reading triggers a hold, follow-up uses context

Type: multi-turn. Goal: Turn 2 says 'it' and the assistant knows it means LET-0001 without being told again.

Result: **PASS**

**Turn 1, user:** `pH 7.4 and EC 1.1 on LET-0001`

```text
[SUCCESS] Logged pH 7.4 on LET-0001 (observation #14). Severity CRITICAL: above target 5.5-6.5 by 0.90.
LET-0001 is now ON HOLD. Harvests are blocked until the issue is resolved.
[SUCCESS] Logged EC 1.1 mS/cm on LET-0001 (observation #15). Severity OK: within target 0.8-1.2.
```
intent=log_observation, statuses=['SUCCESS', 'SUCCESS'], asked=-, parser=rule

**Turn 2, user:** `can I harvest it?`

```text
(Using LET-0001 from earlier in our conversation.)
LET-0001 is not ready to harvest:
  - batch status is ON_HOLD, only ACTIVE batches can be harvested
  - unresolved critical observation(s): #14 pH 7.4
```
intent=harvest_readiness, statuses=['SUCCESS'], asked=-, parser=rule


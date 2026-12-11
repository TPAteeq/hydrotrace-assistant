# NEG1: Physically impossible reading

Type: negative. Goal: pH 25 is rejected and nothing is stored.

Result: **PASS**

**Turn 1, user:** `pH 25 on LET-0002`

```text
[BLOCKED] Observation not saved.
  - ph 25.0 is outside the physically plausible range 0.0-14.0
```
intent=log_observation, statuses=['BLOCKED'], asked=-, parser=rule


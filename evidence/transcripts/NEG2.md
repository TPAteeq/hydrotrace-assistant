# NEG2: Unknown batch ID, then recovery

Type: negative. Goal: No crash and no guess. The assistant keeps the weight and asks for the right batch.

Result: **PASS**

**Turn 1, user:** `harvested 3 kg from LET-0042`

```text
I can't find batch LET-0042. Did you mean LET-0004 or LET-0002 or LET-0005?
```
intent=record_harvest, statuses=-, asked=batch_id, parser=rule

**Turn 2, user:** `sorry, LET-0001`

```text
[SUCCESS] Recorded harvest H-LET-0001-01: 3 kg from LET-0001 (seed lot SL-1001) on 2026-12-10.
```
intent=record_harvest, statuses=['SUCCESS'], asked=-, parser=rule


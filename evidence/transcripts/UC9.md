# UC9: Impact query over out-of-range observations

Type: scenario. Goal: Which batches had WARN or CRITICAL observations in a window, optionally narrowed to a rack and a reading kind. Nothing is written.

Result: **PASS**

**Turn 1, user:** `which batches had readings out of range in the last 14 days?`

```text
Out-of-range observations in the last 14 days (since 2026-11-26):
  - BAS-0001 (basil, Rack B1, ON_HOLD): 2026-12-08  root rot  [CRITICAL]
  - LET-0004 (lettuce, Rack A3, ACTIVE): 2026-11-30  EC 1.5 mS/cm  [WARN]
Batches affected: BAS-0001, LET-0004.
```
intent=impact_query, statuses=['SUCCESS'], asked=-, parser=rule

**Turn 2, user:** `any pH excursions in Rack A3 this month?`

```text
No WARN or CRITICAL observations in Rack A3 for pH in the last 30 days (since 2026-11-10).
```
intent=impact_query, statuses=['SUCCESS'], asked=-, parser=rule


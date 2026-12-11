# UC5: Trace a harvest back to its seed lot

Type: scenario. Goal: Harvest to child batch to parent batch to seed lot, with flagged readings listed.

Result: **PASS**

**Turn 1, user:** `where did H-LET-0004-01 come from?`

```text
Harvest H-LET-0004-01: 3.1 kg, harvested 2026-12-07
  └ batch LET-0004: lettuce Butterhead, Rack A3, ACTIVE, sown 2026-10-26
    └ split from LET-0003: lettuce Butterhead, Zone P1, SPLIT, sown 2026-10-26
      └ seed lot SL-1001: Butterhead, supplier GreenStart Seeds (synthetic), received 2026-10-11, status OK
Flagged observations along this lineage:
  - LET-0004 2026-11-30  EC 1.5 mS/cm  [WARN]
  - LET-0003 2026-11-10  pH 6.8  [WARN]
```
intent=trace_lineage, statuses=['SUCCESS'], asked=-, parser=rule


# UC6: Split a batch with an incomplete request

Type: scenario. Goal: Only one destination given, so the assistant asks for the rest and keeps the first.

Result: **PASS**

**Turn 1, user:** `split LET-0005 into Rack E1`

```text
I only got Rack E1. Where should the new batches go? Name at least two locations, e.g. Rack B2 and Rack B3.
```
intent=split_batch, statuses=-, asked=locations, parser=rule

**Turn 2, user:** `and Rack E2`

```text
[SUCCESS] Split LET-0005 into LET-0006 at Rack E1, LET-0007 at Rack E2. The children keep the parent's seed lot and sowing date, and LET-0005 is now SPLIT.
```
intent=split_batch, statuses=['SUCCESS'], asked=-, parser=rule


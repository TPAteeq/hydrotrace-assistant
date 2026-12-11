# UC8: Treatment with a withholding period blocks the harvest

Type: multi-turn. Goal: A sprayed product keeps the batch out of the harvest until its pre-harvest interval has passed; a bare product answer fills the open treatment frame.

Result: **PASS**

**Turn 1, user:** `harvested 1.5 kg from LET-0005`

```text
[BLOCKED] Harvest NOT recorded.
  - neem oil was applied on 2026-12-07 with a 7-day withholding period; harvest allowed from 2026-12-14
```
intent=record_harvest, statuses=['BLOCKED'], asked=-, parser=rule

**Turn 2, user:** `sprayed LET-0001 with neem oil today, 7 day withholding`

```text
[SUCCESS] Logged neem oil on LET-0001 (treatment #2), applied 2026-12-10. Withholding period 7 days: harvests of LET-0001 are blocked until 2026-12-17.
```
intent=log_treatment, statuses=['SUCCESS'], asked=-, parser=rule

**Turn 3, user:** `can I harvest it?`

```text
(Using LET-0001 from earlier in our conversation.)
LET-0001 is not ready to harvest:
  - neem oil was applied on 2026-12-10 with a 7-day withholding period; harvest allowed from 2026-12-17
```
intent=harvest_readiness, statuses=['SUCCESS'], asked=-, parser=rule

**Turn 4, user:** `dosed it`

```text
(Using LET-0001 from earlier in our conversation.)
Which product was applied? Add the withholding period if it has one, e.g. 'neem oil, 7 day withholding'.
```
intent=log_treatment, statuses=-, asked=product, parser=rule

**Turn 5, user:** `potassium bicarbonate, 3 day withholding`

```text
[SUCCESS] Logged potassium bicarbonate on LET-0001 (treatment #3), applied 2026-12-10. Withholding period 3 days: harvests of LET-0001 are blocked until 2026-12-13.
```
intent=log_treatment, statuses=['SUCCESS'], asked=-, parser=rule


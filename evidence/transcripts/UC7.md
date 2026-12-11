# UC7: Discard needs explicit approval

Type: scenario. Goal: The batch is only discarded after 'yes'. Before that the status is PENDING_APPROVAL.

Result: **PASS**

**Turn 1, user:** `discard BAS-0002`

```text
Why is it being discarded? The reason goes into the audit trail.
```
intent=discard_batch, statuses=-, asked=reason, parser=rule

**Turn 2, user:** `seed lot SL-1005 was recalled by the supplier`

```text
[PENDING APPROVAL] Discarding BAS-0002 (reason: seed lot SL-1005 was recalled by the supplier) can't be undone. Reply 'yes' to discard it or 'no' to keep it.
```
intent=discard_batch, statuses=['PENDING_APPROVAL'], asked=-, parser=rule

**Turn 3, user:** `yes`

```text
[SUCCESS] BAS-0002 marked DISCARDED. Reason recorded: seed lot SL-1005 was recalled by the supplier.
```
intent=confirm, statuses=['SUCCESS'], asked=-, parser=rule


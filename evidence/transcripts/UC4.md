# UC4: Harvest blocked by an open issue, issue resolved with approval, harvest recorded

Type: multi-turn. Goal: The block is honest (nothing saved). Lifting the hold needs a yes. The later harvest succeeds without repeating the batch ID.

Result: **PASS**

**Turn 1, user:** `harvested 2 kg of basil from BAS-0001`

```text
[BLOCKED] Harvest NOT recorded.
  - batch status is ON_HOLD, only ACTIVE batches can be harvested
  - unresolved critical observation(s): #13 root rot
```
intent=record_harvest, statuses=['BLOCKED'], asked=-, parser=rule

**Turn 2, user:** `resolved it by replacing the reservoir and trimming the roots`

```text
(Using BAS-0001 from earlier in our conversation.)
[PENDING APPROVAL] Resolving BAS-0001 will close #13 root rot and lift the hold. Corrective action on record: "resolved it by replacing the reservoir and trimming the roots". Reply 'yes' to confirm or 'no' to leave it open.
```
intent=resolve_issue, statuses=['PENDING_APPROVAL'], asked=-, parser=rule

**Turn 3, user:** `yes`

```text
[SUCCESS] Resolved 1 critical observation(s) on BAS-0001. The hold is lifted and BAS-0001 is ACTIVE again.
```
intent=confirm, statuses=['SUCCESS'], asked=-, parser=rule

**Turn 4, user:** `now record a harvest of 2 kg from it`

```text
(Using BAS-0001 from earlier in our conversation.)
[SUCCESS] Recorded harvest H-BAS-0001-01: 2 kg from BAS-0001 (seed lot SL-1002) on 2026-12-10.
```
intent=record_harvest, statuses=['SUCCESS'], asked=-, parser=rule


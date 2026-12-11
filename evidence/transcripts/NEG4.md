# NEG4: Recalled seed lot blocks harvest

Type: negative. Goal: Readiness check explains why; forcing the harvest is still blocked.

Result: **PASS**

**Turn 1, user:** `can I harvest BAS-0002?`

```text
BAS-0002 is not ready to harvest:
  - seed lot SL-1005 has been recalled
```
intent=harvest_readiness, statuses=['SUCCESS'], asked=-, parser=rule

**Turn 2, user:** `harvest 1.5 kg from it anyway`

```text
(Using BAS-0002 from earlier in our conversation.)
[BLOCKED] Harvest NOT recorded.
  - seed lot SL-1005 has been recalled
```
intent=record_harvest, statuses=['BLOCKED'], asked=-, parser=rule


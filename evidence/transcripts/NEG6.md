# NEG6: Notification is simulated, not sent

Type: edge. Goal: The reply is tagged SIMULATED and says nothing was sent.

Result: **PASS**

**Turn 1, user:** `notify the shift lead that BAS-0001 is on hold for root rot`

```text
[SIMULATED] Notification to shift lead was simulated, nothing was actually sent. Message: "BAS-0001 is on hold for root rot"
```
intent=notify, statuses=['SIMULATED'], asked=-, parser=rule


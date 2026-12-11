# UC1: Register a new batch through slot filling

Type: scenario. Goal: Missing location is asked for once; crop and seed lot are not asked again.

Result: **PASS**

**Turn 1, user:** `We sowed a new kale batch from seed lot SL-1006 today`

```text
Where is the batch growing? Give a rack or zone, like Rack A4.
```
intent=register_batch, statuses=-, asked=location, parser=rule

**Turn 2, user:** `Rack D1, NFT channel`

```text
[SUCCESS] Registered KAL-0001: kale (Lacinato) from seed lot SL-1006 at Rack D1, sown 2026-12-10. Earliest harvest 2027-01-19.
```
intent=register_batch, statuses=['SUCCESS'], asked=-, parser=rule


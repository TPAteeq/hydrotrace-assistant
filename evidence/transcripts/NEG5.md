# NEG5: Empty and nonsense input

Type: edge. Goal: Helpful fallback text, no crash, no action.

Result: **PASS**

**Turn 1, user:** `(empty)`

```text
I didn't get any text. Type 'help' to see what I can do.
```
intent=empty, statuses=-, asked=-, parser=rule

**Turn 2, user:** `asdf qwerty`

```text
Sorry, I couldn't work out what you need. I handle batches, readings, harvests and lineage. Try something like 'pH 6.1 on LET-0001' or type 'help'.
```
intent=unknown, statuses=-, asked=-, parser=rule


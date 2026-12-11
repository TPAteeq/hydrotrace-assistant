# NEG3: Label printer unavailable

Type: negative. Goal: The tool failure is reported as FAILED and never as printed.

Result: **PASS**

**Turn 1, user:** `print label for H-LET-0004-01`

```text
[FAILED] Label printer is unavailable, no label was printed.
  - HYDRO_LABEL_PRINTER_URL is not configured
Nothing was changed. You can try again once the problem is fixed.
```
intent=print_label, statuses=['FAILED'], asked=-, parser=rule


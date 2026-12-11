# NLU evaluation

Parser `rule` on 66 labelled utterances (`data/eval/nlu_eval.jsonl`). Date pinned to 2026-12-10.

Intent accuracy: **98.5%** (65/66). Macro F1: **0.993**.

| Intent | Support | Precision | Recall | F1 |
|---|---|---|---|---|
| batch_status | 6 | 0.86 | 1.00 | 0.92 |
| confirm | 2 | 1.00 | 1.00 | 1.00 |
| deny | 2 | 1.00 | 1.00 | 1.00 |
| discard_batch | 2 | 1.00 | 1.00 | 1.00 |
| greet | 1 | 1.00 | 1.00 | 1.00 |
| harvest_readiness | 4 | 1.00 | 1.00 | 1.00 |
| help | 1 | 1.00 | 1.00 | 1.00 |
| impact_query | 3 | 1.00 | 1.00 | 1.00 |
| list_batches | 4 | 1.00 | 1.00 | 1.00 |
| log_observation | 11 | 1.00 | 0.91 | 0.95 |
| log_treatment | 3 | 1.00 | 1.00 | 1.00 |
| notify | 3 | 1.00 | 1.00 | 1.00 |
| print_label | 2 | 1.00 | 1.00 | 1.00 |
| record_harvest | 5 | 1.00 | 1.00 | 1.00 |
| register_batch | 4 | 1.00 | 1.00 | 1.00 |
| resolve_issue | 4 | 1.00 | 1.00 | 1.00 |
| split_batch | 2 | 1.00 | 1.00 | 1.00 |
| trace_lineage | 6 | 1.00 | 1.00 | 1.00 |
| unknown | 1 | 1.00 | 1.00 | 1.00 |

| Slot | Support | Exact-match accuracy |
|---|---|---|
| batch_id | 33 | 100.0% |
| seed_lot | 3 | 100.0% |
| weight_kg | 5 | 100.0% |
| readings | 7 | 85.7% |
| product | 3 | 100.0% |
| withholding_days | 2 | 100.0% |
| window_days | 3 | 100.0% |

Parse latency: p50 0.180 ms, max 2.265 ms.

## Misclassified utterances

| Utterance | Expected | Predicted |
|---|---|---|
| Morning pH check on LET-0004 came back 6.0 | log_observation | batch_status |

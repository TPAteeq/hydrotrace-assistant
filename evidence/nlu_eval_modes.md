# NLU evaluation across parser modes

Rule parser, hybrid (rules first, model only when the rules are unsure) and model-first, on the canonical set (`nlu_eval.jsonl`) and the paraphrase set (`nlu_paraphrases.jsonl`). Model: `qwen2.5:3b` via `http://localhost:11434/v1`, temperature 0, seed 7, CPU. Date pinned to 2026-12-10.

| Backend | Dataset | N | Intent acc | Macro F1 | batch_id slot | Latency p50 | p90 | max | LLM calls |
|---|---|---|---|---|---|---|---|---|---|
| rule | canonical | 66 | 0.985 | 0.993 | 1.00 | 0 ms | 0 ms | 2 ms | 0 |
| rule | paraphrases | 24 | 0.417 | 0.361 | 1.00 | 0 ms | 0 ms | 0 ms | 0 |
| hybrid | canonical | 66 | 0.985 | 0.993 | 1.00 | 0 ms | 1 ms | 400 ms | 1 |
| hybrid | paraphrases | 24 | 0.792 | 0.710 | 1.00 | 344 ms | 1110 ms | 1556 ms | 13 |
| openai | canonical | 66 | 0.894 | 0.907 | 1.00 | 681 ms | 1082 ms | 1607 ms | 66 |
| openai | paraphrases | 24 | 0.875 | 0.829 | 1.00 | 710 ms | 1043 ms | 1773 ms | 24 |

Parser sources per run (how often each path decided):

- rule / canonical: rule 66
- rule / paraphrases: rule 24
- hybrid / canonical: llm:openai 1, rule 65
- hybrid / paraphrases: llm:openai 5, llm:openai(over-rule) 7, rule 11, rule-fallback 1
- openai / canonical: llm:openai 53, llm:openai(over-rule) 8, rule(llm-unsure) 4, rule-fallback 1
- openai / paraphrases: llm:openai 12, llm:openai(over-rule) 11, rule-fallback 1

## Misclassified: rule / canonical

| Utterance | Expected | Predicted | Source |
|---|---|---|---|
| Morning pH check on LET-0004 came back 6.0 | log_observation | batch_status | rule |

## Misclassified: rule / paraphrases

| Utterance | Expected | Predicted | Source |
|---|---|---|---|
| LET-0002 can go in the bin, it is beyond saving | discard_batch | batch_status | rule |
| we pulled 3.5 kg off LET-0001 this morning | record_harvest | batch_status | rule |
| is LET-0002 good to go for cutting? | harvest_readiness | batch_status | rule |
| how many batches do we have growing right now | list_batches | unknown | rule |
| the root rot on BAS-0001 is sorted, we swapped the reservoir | resolve_issue | log_observation | rule |
| LET-0001 needs to be divided between Rack E3 and Rack E4 | split_batch | batch_status | rule |
| get a label out for H-LET-0004-01 | print_label | trace_lineage | rule |
| any readings gone bad in the past week? | impact_query | batch_status | rule |
| which racks had EC trouble over the last 14 days | impact_query | batch_status | rule |
| temperature in LET-0001 hit 31 this afternoon | log_observation | batch_status | rule |
| we started a fresh batch of spinach off SL-1004 in Rack C2 | register_batch | unknown | rule |
| nothing to report on LET-0002, roots look clean | log_observation | batch_status | rule |
| yep go for it | confirm | unknown | rule |
| the humidity in rack A2 has been sitting around 85 percent | log_observation | batch_status | rule |

## Misclassified: hybrid / canonical

| Utterance | Expected | Predicted | Source |
|---|---|---|---|
| Morning pH check on LET-0004 came back 6.0 | log_observation | batch_status | rule |

## Misclassified: hybrid / paraphrases

| Utterance | Expected | Predicted | Source |
|---|---|---|---|
| the root rot on BAS-0001 is sorted, we swapped the reservoir | resolve_issue | log_observation | rule |
| get a label out for H-LET-0004-01 | print_label | trace_lineage | rule-fallback |
| any readings gone bad in the past week? | impact_query | batch_status | rule |
| which racks had EC trouble over the last 14 days | impact_query | batch_status | rule |
| yep go for it | confirm | unknown | llm:openai |

## Misclassified: openai / canonical

| Utterance | Expected | Predicted | Source |
|---|---|---|---|
| H-LET-0004-01 | trace_lineage | log_observation | llm:openai(over-rule) |
| latest readings for SPI-0001 | batch_status | log_observation | llm:openai(over-rule) |
| what's the last EC on it | batch_status | log_observation | llm:openai(over-rule) |
| which batches are on hold right now | list_batches | batch_status | llm:openai(over-rule) |
| treated the aphids with neem oil | resolve_issue | log_treatment | llm:openai(over-rule) |
| transplant LET-0004 into rack F1 and rack F2 | split_batch | register_batch | llm:openai(over-rule) |
| alert QA that BAS-0002 was discarded | notify | discard_batch | llm:openai(over-rule) |

## Misclassified: openai / paraphrases

| Utterance | Expected | Predicted | Source |
|---|---|---|---|
| get a label out for H-LET-0004-01 | print_label | trace_lineage | rule-fallback |
| yep go for it | confirm | unknown | llm:openai |
| how is the kale doing | batch_status | harvest_readiness | llm:openai(over-rule) |

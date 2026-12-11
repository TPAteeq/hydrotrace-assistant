"""Score the intent parser on the labelled utterance sets.

    python scripts/evaluate_nlu.py                                # rule parser, canonical set
    python scripts/evaluate_nlu.py --backends rule,hybrid,openai  # compare modes on both sets

Datasets: data/eval/nlu_eval.jsonl (canonical phrasings, written with the patterns) and
data/eval/nlu_paraphrases.jsonl (phrasings the patterns were not written for).

Always writes evidence/nlu_eval.md and .json for the rule parser on the canonical set (the
report reads these). With more than one backend it also writes evidence/nlu_eval_modes.md and
.json comparing every backend on both sets. LLM backends need a reachable model server; an
unreachable one is reported and skipped rather than scored as failures.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydrotrace.config import get_settings  # noqa: E402
from hydrotrace.nlu import LLMParser, RuleParser  # noqa: E402

TODAY = date(2026, 12, 10)
SLOT_KEYS = ("batch_id", "seed_lot", "harvest_id", "weight_kg", "readings", "product", "withholding_days",
             "window_days")
DATASETS = {"canonical": "nlu_eval.jsonl", "paraphrases": "nlu_paraphrases.jsonl"}


def load(name):
    path = ROOT / "data" / "eval" / DATASETS[name]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def make_parser(backend, settings):
    if backend == "rule":
        return RuleParser()
    if backend == "hybrid":
        return LLMParser(settings, "openai", hybrid=True)
    return LLMParser(settings, backend)


def percentile(values, pct):
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round(pct / 100.0 * (len(ordered) - 1)))))
    return ordered[k]


def score(parser, rows):
    confusion = defaultdict(Counter)
    slot_hits, slot_total = Counter(), Counter()
    errors, latencies, sources = [], [], Counter()
    calls_before = getattr(parser, "llm_calls", 0)
    for row in rows:
        start = time.perf_counter()
        result = parser.parse(row["text"], TODAY)
        latencies.append((time.perf_counter() - start) * 1000)
        sources[result.source] += 1
        confusion[row["intent"]][result.intent] += 1
        if result.intent != row["intent"]:
            errors.append((row["text"], row["intent"], result.intent, result.source))
        for key in SLOT_KEYS:
            if key not in row["slots"]:
                continue
            slot_total[key] += 1
            got, want = result.slots.get(key), row["slots"][key]
            if key == "readings":
                got = sorted([list(x) for x in (got or [])])
                want = sorted(want)
            elif key == "weight_kg" and got is not None:
                got = round(got, 3)
            if got == want:
                slot_hits[key] += 1
    per_intent, f1s = [], []
    for label in sorted(confusion):
        tp = confusion[label][label]
        fp = sum(confusion[o][label] for o in confusion if o != label)
        fn = sum(confusion[label].values()) - tp
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        f1s.append(f1)
        per_intent.append({"intent": label, "support": sum(confusion[label].values()),
                           "precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4)})
    correct = sum(confusion[l][l] for l in confusion)
    return {
        "parser": getattr(parser, "name", "rule"), "sources": dict(sources), "utterances": len(rows),
        "correct": correct,
        "intent_accuracy": round(correct / len(rows), 4), "macro_f1": round(sum(f1s) / len(f1s), 4),
        "slot_accuracy": {k: round(slot_hits[k] / slot_total[k], 4) for k in SLOT_KEYS if slot_total[k]},
        "slot_support": {k: slot_total[k] for k in SLOT_KEYS if slot_total[k]},
        "latency_ms_p50": round(statistics.median(latencies), 3),
        "latency_ms_p90": round(percentile(latencies, 90), 3),
        "latency_ms_max": round(max(latencies), 3),
        "llm_calls": getattr(parser, "llm_calls", 0) - calls_before,
        "errors": errors,
        "per_intent": per_intent,
    }


def write_rule_report(summary, rows):
    md = ["# NLU evaluation", "",
          "Parser `%s` on %d labelled utterances (`data/eval/nlu_eval.jsonl`). Date pinned to %s."
          % (summary["parser"], len(rows), TODAY), "",
          "Intent accuracy: **%.1f%%** (%d/%d). Macro F1: **%.3f**." % (
              100 * summary["intent_accuracy"], summary["correct"], len(rows), summary["macro_f1"]), "",
          "| Intent | Support | Precision | Recall | F1 |", "|---|---|---|---|---|"]
    md += ["| %s | %d | %.2f | %.2f | %.2f |" % (p["intent"], p["support"], p["precision"], p["recall"], p["f1"])
           for p in summary["per_intent"]]
    md += ["", "| Slot | Support | Exact-match accuracy |", "|---|---|---|"]
    md += ["| %s | %d | %.1f%% |" % (k, summary["slot_support"][k], 100 * summary["slot_accuracy"][k])
           for k in summary["slot_support"]]
    md += ["", "Parse latency: p50 %.3f ms, max %.3f ms." % (summary["latency_ms_p50"], summary["latency_ms_max"])]
    if summary["errors"]:
        md += ["", "## Misclassified utterances", "", "| Utterance | Expected | Predicted |", "|---|---|---|"]
        md += ["| %s | %s | %s |" % e[:3] for e in summary["errors"]]
    (ROOT / "evidence" / "nlu_eval.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (ROOT / "evidence" / "nlu_eval.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n".join(md))


def write_modes_report(results, settings, skipped):
    md = ["# NLU evaluation across parser modes", "",
          "Rule parser, hybrid (rules first, model only when the rules are unsure) and model-first, on the "
          "canonical set (`nlu_eval.jsonl`) and the paraphrase set (`nlu_paraphrases.jsonl`). "
          "Model: `%s` via `%s`, temperature 0, seed 7, CPU. Date pinned to %s." % (
              settings.openai_model, settings.openai_base_url, TODAY), ""]
    if skipped:
        md += ["Skipped (model server unreachable): %s." % ", ".join(skipped), ""]
    md += ["| Backend | Dataset | N | Intent acc | Macro F1 | batch_id slot | Latency p50 | p90 | max | LLM calls |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        s = r["summary"]
        md.append("| %s | %s | %d | %.3f | %.3f | %s | %.0f ms | %.0f ms | %.0f ms | %d |" % (
            r["backend"], r["dataset"], s["utterances"], s["intent_accuracy"], s["macro_f1"],
            ("%.2f" % s["slot_accuracy"]["batch_id"]) if "batch_id" in s["slot_accuracy"] else "-",
            s["latency_ms_p50"], s["latency_ms_p90"], s["latency_ms_max"], s["llm_calls"]))
    md += ["", "Parser sources per run (how often each path decided):", ""]
    for r in results:
        md.append("- %s / %s: %s" % (r["backend"], r["dataset"],
                                     ", ".join("%s %d" % kv for kv in sorted(r["summary"]["sources"].items()))))
    for r in results:
        if r["summary"]["errors"]:
            md += ["", "## Misclassified: %s / %s" % (r["backend"], r["dataset"]), "",
                   "| Utterance | Expected | Predicted | Source |", "|---|---|---|---|"]
            md += ["| %s | %s | %s | %s |" % e for e in r["summary"]["errors"]]
    (ROOT / "evidence" / "nlu_eval_modes.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (ROOT / "evidence" / "nlu_eval_modes.json").write_text(
        json.dumps({"model": settings.openai_model, "skipped": skipped,
                    "results": [{"backend": r["backend"], "dataset": r["dataset"], **r["summary"]} for r in results]},
                   indent=2), encoding="utf-8")
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backends", default="rule", help="comma-separated: rule, hybrid, openai, anthropic")
    ap.add_argument("--datasets", default="canonical,paraphrases")
    args = ap.parse_args()
    settings = get_settings()
    backends = [b.strip() for b in args.backends.split(",") if b.strip()]
    datasets = [d.strip() for d in args.datasets.split(",") if d.strip()]

    results, skipped = [], []
    for backend in backends:
        try:
            parser = make_parser(backend, settings)
        except ValueError as exc:
            skipped.append("%s (%s)" % (backend, exc))
            continue
        if backend != "rule":
            if not parser.ping():
                skipped.append("%s (%s unreachable)" % (backend, settings.openai_base_url))
                continue
            print("warming up %s with %s ..." % (backend, parser.model), file=sys.stderr)
            parser.fallback.parse("warm up", TODAY)
            LLMParser(settings, "openai").parse("is LET-0001 ready to harvest", TODAY)  # loads the model
        for name in datasets:
            rows = load(name)
            summary = score(parser, rows)
            results.append({"backend": backend, "dataset": name, "summary": summary})
            print("%-8s %-12s acc=%.3f f1=%.3f p50=%.0fms llm_calls=%d" % (
                backend, name, summary["intent_accuracy"], summary["macro_f1"], summary["latency_ms_p50"],
                summary["llm_calls"]), file=sys.stderr)
            if backend == "rule" and name == "canonical":
                write_rule_report(summary, rows)
    if len(results) > 1:
        write_modes_report(results, settings, skipped)
    if skipped:
        print("skipped: " + "; ".join(skipped), file=sys.stderr)


if __name__ == "__main__":
    main()

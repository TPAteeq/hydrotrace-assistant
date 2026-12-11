"""Run every scripted scenario on a fresh demo database and write the evidence files.

    python scripts/run_scenarios.py --repeats 5

Outputs evidence/transcripts/<ID>.md, evidence/scenario_results.md and .json.
"""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hydrotrace.app import HydroTraceApp  # noqa: E402
from hydrotrace.config import get_settings  # noqa: E402
from hydrotrace.nlu import RuleParser, build_parser  # noqa: E402
from hydrotrace.seed import seed_demo  # noqa: E402

TODAY = date(2026, 12, 10)


def run_one(scenario, parser):
    app = HydroTraceApp(settings=get_settings(), db_path=":memory:", parser=parser,
                        today_fn=lambda: TODAY, log_turns=False)
    seed_demo(app.repo, TODAY)
    session = "scenario-" + scenario["id"]
    turns, failures, latencies = [], [], []
    for i, turn in enumerate(scenario["turns"], 1):
        start = time.perf_counter()
        reply = app.chat(session, turn["user"])
        latencies.append((time.perf_counter() - start) * 1000)
        problems = []
        if reply.statuses != turn["status"]:
            problems.append("status %s, expected %s" % (reply.statuses, turn["status"]))
        if "asked" in turn and reply.asked != turn["asked"]:
            problems.append("asked %r, expected %r" % (reply.asked, turn["asked"]))
        for fragment in turn.get("contains", []):
            if fragment not in reply.text:
                problems.append("reply missing %r" % fragment)
        if "[SUCCESS]" in reply.text and "SUCCESS" not in reply.statuses:
            problems.append("reply text claims SUCCESS but no tool succeeded")
        failures.extend("turn %d: %s" % (i, p) for p in problems)
        turns.append({"user": turn["user"], "bot": reply.text, "intent": reply.intent,
                      "statuses": reply.statuses, "asked": reply.asked, "parser": reply.source,
                      "ok": not problems})
    for check in scenario.get("checks", []):
        value = app.conn.execute(check["sql"]).fetchone()
        value = value[0] if value else None
        if value != check["equals"]:
            failures.append("db check %r returned %r, expected %r" % (check["sql"], value, check["equals"]))
    app.close()
    return {"id": scenario["id"], "title": scenario["title"], "type": scenario["type"],
            "goal": scenario["goal"], "turns": turns, "failures": failures,
            "passed": not failures, "latencies_ms": latencies}


def write_transcript(result, out_dir):
    lines = ["# %s: %s" % (result["id"], result["title"]), "",
             "Type: %s. Goal: %s" % (result["type"], result["goal"]), "",
             "Result: **%s**" % ("PASS" if result["passed"] else "FAIL"), ""]
    for i, t in enumerate(result["turns"], 1):
        lines.append("**Turn %d, user:** `%s`" % (i, t["user"] or "(empty)"))
        lines.append("")
        lines.append("```text")
        lines.append(t["bot"])
        lines.append("```")
        lines.append("intent=%s, statuses=%s, asked=%s, parser=%s" % (
            t["intent"], t["statuses"] or "-", t["asked"] or "-", t["parser"]))
        lines.append("")
    if result["failures"]:
        lines.append("Failures:")
        lines.extend("- " + f for f in result["failures"])
    (out_dir / ("%s.md" % result["id"])).write_text("\n".join(lines) + "\n", encoding="utf-8")


def percentile(values, pct):
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, int(round(pct / 100.0 * (len(ordered) - 1)))))
    return ordered[k]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=5, help="Times to replay the whole suite for latency")
    ap.add_argument("--backend", choices=["rule", "settings"], default="rule",
                    help="'rule' forces the offline parser; 'settings' uses HYDRO_NLU_BACKEND")
    args = ap.parse_args()
    scenarios = json.loads((ROOT / "data" / "scenarios" / "scenarios.json").read_text())
    parser = RuleParser() if args.backend == "rule" else build_parser(get_settings())

    out_dir = ROOT / "evidence" / "transcripts"
    out_dir.mkdir(parents=True, exist_ok=True)

    all_latencies, results, all_runs = [], [], []
    for rep in range(args.repeats):
        run = [run_one(s, parser) for s in scenarios]
        all_runs.extend(run)
        for r in run:
            all_latencies.extend(r["latencies_ms"])
        if rep == 0:
            results = run
        else:
            # A scenario only passes if it passed on every repeat.
            for first, again in zip(results, run):
                for failure in again["failures"]:
                    first["failures"].append("repeat %d: %s" % (rep + 1, failure))
                first["passed"] = first["passed"] and again["passed"]
    for r in results:
        write_transcript(r, out_dir)

    action_turns = [t for r in results for t in r["turns"] if t["statuses"]]
    # A false success is a reply that says [SUCCESS] without a successful tool call, or a
    # scenario run whose database checks fail even though a turn reported SUCCESS.
    # Counted over every repeat, not just the first.
    false_success = 0
    for r in all_runs:
        false_success += sum(1 for t in r["turns"] if "[SUCCESS]" in t["bot"] and "SUCCESS" not in t["statuses"])
        if any(f.startswith("db check") for f in r["failures"]) and \
                any("SUCCESS" in t["statuses"] for t in r["turns"]):
            false_success += 1
    summary = {
        "date_pinned": TODAY.isoformat(),
        "parser": getattr(parser, "name", "rule"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "scenarios": len(results),
        "passed": sum(r["passed"] for r in results),
        "turns": sum(len(r["turns"]) for r in results),
        "action_turns": len(action_turns),
        "false_success_turns": false_success,
        "repeats": args.repeats,
        "latency_ms": {"p50": round(statistics.median(all_latencies), 3),
                       "p95": round(percentile(all_latencies, 95), 3),
                       "max": round(max(all_latencies), 3),
                       "samples": len(all_latencies)},
    }

    rows = ["| ID | Type | Scenario | Turns | Expected statuses | Actual statuses | Result |",
            "|---|---|---|---|---|---|---|"]
    for scen, r in zip(scenarios, results):
        expected = "; ".join(",".join(t["status"]) or "none" for t in scen["turns"])
        actual = "; ".join(",".join(t["statuses"]) or "none" for t in r["turns"])
        rows.append("| %s | %s | %s | %d | %s | %s | %s |" % (
            r["id"], r["type"], r["title"], len(r["turns"]), expected, actual,
            "PASS" if r["passed"] else "FAIL"))
    md = ["# Scenario test results", "",
          "Generated by `python scripts/run_scenarios.py --repeats %d`. Each scenario runs on a fresh "
          "in-memory copy of the synthetic demo farm with the date pinned to %s." % (args.repeats, TODAY), ""]
    md += rows
    md += ["", "Passed %d of %d scenarios on every one of %d repeats (%d turns, %d of them called a tool). "
           "\"none\" means the turn only asked a clarification question or gave a fallback reply. "
           "False success claims across all repeats: %d." % (summary["passed"], summary["scenarios"], args.repeats, summary["turns"],
                                         summary["action_turns"], summary["false_success_turns"]),
           "", "Per-turn latency over %d samples (%d repeats, parser `%s`, Python %s): p50 %.2f ms, "
           "p95 %.2f ms, max %.2f ms." % (summary["latency_ms"]["samples"], args.repeats, summary["parser"],
                                         summary["python"], summary["latency_ms"]["p50"],
                                         summary["latency_ms"]["p95"], summary["latency_ms"]["max"])]
    failing = [r for r in results if not r["passed"]]
    if failing:
        md += ["", "## Failures"] + ["- %s: %s" % (r["id"], "; ".join(r["failures"])) for r in failing]
    (ROOT / "evidence" / "scenario_results.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (ROOT / "evidence" / "scenario_results.json").write_text(
        json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")
    print("\n".join(md))
    return 0 if not failing else 1


if __name__ == "__main__":
    sys.exit(main())

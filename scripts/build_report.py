"""Build report/Group_52_A1_PhaseI_Report.pdf from report/report.md and the evidence files.

    python scripts/build_report.py            # runs pytest to get the current test count
    python scripts/build_report.py --no-tests # reuse the last count in evidence/pytest_summary.txt

Needs reportlab (pip install reportlab). Diagrams are drawn here, so nothing else is required.
Edit report/meta.json for registration numbers, links and video timestamps.
"""
from __future__ import annotations

import argparse
import html
import json
import platform
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, Preformatted,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
INK = colors.HexColor("#1f2a37")
ACCENT = colors.HexColor("#2f6f4f")
SOFT = colors.HexColor("#eef4f0")
GRID = colors.HexColor("#b8c4bd")
WIDTH = A4[0] - 4 * cm

styles = getSampleStyleSheet()
BODY = ParagraphStyle("body", parent=styles["BodyText"], fontName="Helvetica", fontSize=9.6,
                      leading=13.2, textColor=INK, spaceAfter=5)
H1 = ParagraphStyle("h1", parent=BODY, fontName="Helvetica-Bold", fontSize=15, leading=19,
                    textColor=ACCENT, spaceBefore=12, spaceAfter=7)
H2 = ParagraphStyle("h2", parent=BODY, fontName="Helvetica-Bold", fontSize=11.5, leading=15,
                    textColor=INK, spaceBefore=9, spaceAfter=4)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=8.2, leading=10.4, spaceAfter=0)
CELL_B = ParagraphStyle("cellb", parent=CELL, fontName="Helvetica-Bold")
CAPTION = ParagraphStyle("cap", parent=BODY, fontSize=8.4, leading=11, textColor=colors.HexColor("#4b5563"),
                         alignment=TA_CENTER, spaceBefore=2, spaceAfter=9)
CODE = ParagraphStyle("code", parent=BODY, fontName="Courier", fontSize=7.6, leading=9.4)
BULLET = ParagraphStyle("bullet", parent=BODY, leftIndent=12, bulletIndent=2, spaceAfter=2)

FIGURES = {"n": 0}


# helpers

def inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r'<font face="Courier" size="8.6">\1</font>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<i>\1</i>", text)
    text = re.sub(r"(https?://[^\s<]+)", r'<link href="\1" color="#2f6f4f">\1</link>', text)
    return text


def table(rows, widths=None, header=True, font=CELL):
    data = [[Paragraph(inline(str(c)), CELL_B if header and i == 0 else font) for c in row]
            for i, row in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    style = [("GRID", (0, 0), (-1, -1), 0.4, GRID), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
             ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), SOFT))
    t.setStyle(TableStyle(style))
    return t


def auto_widths(rows):
    """Share the page width by content length, but never squeeze a column below its longest word."""
    n = len(rows[0])
    char = 4.4  # rough width of one 8.2pt Helvetica character, in points
    longest_word = [max(len(w) for r in rows for w in (str(r[i]).split() or [""])) for i in range(n)]
    minimum = [min(w, 26) * char + 10 for w in longest_word]
    weight = [min(max(len(str(r[i])) for r in rows), 70) for i in range(n)]
    spare = max(WIDTH - sum(minimum), 0)
    total = float(sum(weight)) or 1.0
    widths = [minimum[i] + spare * weight[i] / total for i in range(n)]
    scale = WIDTH / sum(widths)
    return [w * scale for w in widths]


def caption(text):
    FIGURES["n"] += 1
    return Paragraph("Figure %d. %s" % (FIGURES["n"], inline(text)), CAPTION)


def code_block(text):
    box = Table([[Preformatted(text, CODE)]], colWidths=[WIDTH])
    box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f5f6f7")),
                             ("BOX", (0, 0), (-1, -1), 0.4, GRID),
                             ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 4),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return box


# diagrams

def _box(d, x, y, w, h, title, sub="", fill=SOFT, dashed=False, bold=True):
    r = Rect(x, y, w, h, rx=4, ry=4, fillColor=fill, strokeColor=ACCENT, strokeWidth=0.9)
    if dashed:
        r.strokeDashArray = [3, 2]
    d.add(r)
    lines = [title] + ([sub] if isinstance(sub, str) and sub else list(sub) if sub else [])
    top = y + h / 2 + (len(lines) - 1) * 5.2
    for i, line in enumerate(lines):
        d.add(String(x + w / 2, top - i * 10.4 - 3, line, textAnchor="middle",
                     fontName="Helvetica-Bold" if (i == 0 and bold) else "Helvetica",
                     fontSize=8.2 if i == 0 else 7.2, fillColor=INK))


def _arrow(d, x1, y1, x2, y2, label="", dashed=False, both=False):
    line = Line(x1, y1, x2, y2, strokeColor=INK, strokeWidth=0.8)
    if dashed:
        line.strokeDashArray = [3, 2]
    d.add(line)

    def head(xa, ya, xb, yb):
        import math
        ang = math.atan2(yb - ya, xb - xa)
        size = 5
        p1 = (xb - size * math.cos(ang - 0.4), yb - size * math.sin(ang - 0.4))
        p2 = (xb - size * math.cos(ang + 0.4), yb - size * math.sin(ang + 0.4))
        d.add(Polygon([xb, yb, p1[0], p1[1], p2[0], p2[1]], fillColor=INK, strokeColor=INK, strokeWidth=0.5))
    head(x1, y1, x2, y2)
    if both:
        head(x2, y2, x1, y1)
    if label:
        d.add(String((x1 + x2) / 2 + 3, (y1 + y2) / 2 + 2, label, fontName="Helvetica-Oblique",
                     fontSize=6.6, fillColor=colors.HexColor("#4b5563")))


def _path(d, points, label="", label_at=None, dashed=False):
    """Draw a right-angled path; the arrow head sits on the last segment."""
    for (x1, y1), (x2, y2) in zip(points[:-2], points[1:-1]):
        seg = Line(x1, y1, x2, y2, strokeColor=INK, strokeWidth=0.8)
        if dashed:
            seg.strokeDashArray = [3, 2]
        d.add(seg)
    (xa, ya), (xb, yb) = points[-2], points[-1]
    _arrow(d, xa, ya, xb, yb, dashed=dashed)
    if label:
        lx, ly = label_at
        d.add(String(lx, ly, label, fontName="Helvetica-Oblique", fontSize=6.6,
                     fillColor=colors.HexColor("#4b5563")))


def diagram_architecture():
    d = Drawing(WIDTH, 330)
    W = WIDTH
    _box(d, 0, 284, 92, 36, "Grower", "terminal / script", fill=colors.white)
    _box(d, 140, 280, 200, 44, "Interface layer", ["cli.py, app.py", "HydroTraceApp.chat(session, text)"])
    _box(d, W - 104, 284, 104, 36, "Turn log", "logs/turns.jsonl", fill=colors.white)
    _arrow(d, 92, 302, 140, 302, both=True)
    _arrow(d, 340, 302, W - 104, 302)
    _box(d, 60, 200, 270, 52, "Dialogue manager (dialogue.py)",
         ["frames, slot filling, clarification, context (\"it\")", "disambiguation, approvals, session state"])
    _arrow(d, 240, 280, 240, 252, both=True)
    _box(d, W - 116, 200, 116, 52, "responder.py", ["status-tagged", "reply text"])
    _arrow(d, 330, 226, W - 116, 226)
    _box(d, 0, 110, 150, 58, "Language layer (nlu/)", ["normalize + extract_entities", "RuleParser  |  LLMParser",
                                                         "IDs and numbers: regex only"])
    _box(d, 0, 18, 150, 46, "LLM (optional)", ["Claude Messages API", "or Ollama (OpenAI-compatible)"],
         fill=colors.white, dashed=True)
    _arrow(d, 100, 200, 75, 168, both=True)
    _arrow(d, 75, 110, 75, 64, dashed=True, both=True)
    d.add(String(80, 84, "HTTPS; rules on error", fontName="Helvetica-Oblique", fontSize=6.6,
                 fillColor=colors.HexColor("#4b5563")))
    _box(d, 182, 110, 160, 58, "Tool layer (tools.py)", ["Coordinator, one savepoint per call",
                                                       "SUCCESS / BLOCKED / FAILED", "SIMULATED / PENDING_APPROVAL"])
    _arrow(d, 262, 200, 262, 168)
    _box(d, W - 116, 128, 116, 40, "rules.py", ["crop profiles, harvest", "gate, issue logic"])
    _arrow(d, 342, 148, W - 116, 148)
    _box(d, W - 116, 76, 116, 36, "Label printer", "optional HTTP", fill=colors.white, dashed=True)
    _path(d, [(342, 122), (352, 122), (352, 94), (W - 116, 94)], dashed=True)
    _box(d, 182, 18, 160, 52, "Data layer", ["repository.py: SQL, lineage", "BEGIN / SAVEPOINT / RELEASE", "db.py: schema"])
    _arrow(d, 262, 110, 262, 70)
    _box(d, W - 116, 18, 116, 42, "SQLite", ["batches, observations,", "harvests, audit, sessions"], fill=colors.white)
    _arrow(d, 342, 40, W - 116, 40, both=True)
    _path(d, [(166, 200), (166, 44), (182, 44)], "session state", (168, 96))
    return d


def diagram_pipeline():
    d = Drawing(WIDTH, 170)
    steps = [("1 Input guard", "empty / too long"), ("2 Normalise", "NFKC, typos, units"),
             ("3 Entities", "IDs, readings, dates"), ("4 Intent", "rules or LLM"),
             ("5 Dialogue", "frame, clarify, approve"), ("6 Tool + rules", "savepoint, audit"),
             ("7 Respond", "status tag + notes"), ("8 Commit + log", "state, turn log")]
    bw, bh, gap = (WIDTH - 3 * 22) / 4.0, 44, 22
    for i, (title, sub) in enumerate(steps):
        row, col = divmod(i, 4)
        if row == 1:
            col = 3 - col
        x = col * (bw + gap)
        y = 112 if row == 0 else 22
        _box(d, x, y, bw, bh, title, sub)
        if i < 3:
            _arrow(d, x + bw, y + bh / 2, x + bw + gap, y + bh / 2)
        elif i == 3:
            _arrow(d, x + bw / 2, y, x + bw / 2, 22 + bh)
        elif i < 7:
            _arrow(d, x, y + bh / 2, x - gap, y + bh / 2)
    d.add(String(0, 86, "Writes and session state commit in one transaction per turn; a failed tool call rolls back only its savepoint.",
                 fontName="Helvetica-Oblique", fontSize=7.2, fillColor=colors.HexColor("#4b5563")))
    return d


def diagram_er():
    d = Drawing(WIDTH, 210)

    def entity(x, y, w, name, fields):
        h = 16 + 10.5 * len(fields)
        d.add(Rect(x, y, w, h, fillColor=colors.white, strokeColor=ACCENT, strokeWidth=0.9))
        d.add(Rect(x, y + h - 15, w, 15, fillColor=SOFT, strokeColor=ACCENT, strokeWidth=0.9))
        d.add(String(x + 5, y + h - 11, name, fontName="Helvetica-Bold", fontSize=8.2, fillColor=INK))
        for i, f in enumerate(fields):
            d.add(String(x + 5, y + h - 26 - i * 10.5, f, fontName="Courier", fontSize=6.9, fillColor=INK))
        return h

    entity(0, 120, 112, "seed_lots", ["lot_code PK", "crop, variety", "supplier, received_on", "status OK|RECALLED"])
    entity(150, 96, 140, "batches", ["batch_id PK", "seed_lot FK", "parent_batch_id FK (self)", "crop, variety, system",
                                    "location, sown_on", "status ACTIVE|ON_HOLD|", "  SPLIT|CLOSED|DISCARDED"])
    entity(WIDTH - 140, 120, 140, "observations", ["obs_id PK", "batch_id FK", "kind, value, unit, note",
                                                   "severity INFO|OK|WARN|CRITICAL", "resolved_on, resolution"])
    entity(WIDTH - 140, 10, 140, "harvests", ["harvest_id PK (H-<batch>-NN)", "batch_id FK", "harvested_on",
                                              "weight_kg > 0"])
    entity(0, 10, 112, "audit_log", ["id PK, ts, session_id", "action, target", "status, detail (JSON)"])
    entity(150, 10, 140, "sessions", ["session_id PK", "state_json", "updated_at"])
    _arrow(d, 112, 150, 150, 150, "1 : n")
    _arrow(d, 290, 150, WIDTH - 140, 150, "1 : n")
    _arrow(d, 290, 110, WIDTH - 140, 50, "1 : n")
    d.add(Line(220, 96 + 89, 220, 200, strokeColor=INK, strokeWidth=0.8))
    d.add(Line(220, 200, 270, 200, strokeColor=INK, strokeWidth=0.8))
    _arrow(d, 270, 200, 270, 96 + 89, "split: parent 1 : n children")
    return d


def diagram_states():
    d = Drawing(WIDTH, 232)
    W = WIDTH
    bw, bh = 120, 38
    xi, xc, xe = 0, 181, W - bw
    yt, yb = 150, 32
    _box(d, xi, yt, bw, bh, "Idle", "no open frame")
    _box(d, xc, yt, bw, bh, "Collecting slots", "frame.asking = slot")
    _box(d, xe, yt, bw, bh, "Executing", "Coordinator call")
    _box(d, xc, yb, bw, bh, "Disambiguating", "numbered choices")
    _box(d, xe, yb, bw, bh, "Awaiting approval", "discard / resolve")
    grey = colors.HexColor("#4b5563")

    def label(x, y, text):
        d.add(String(x, y, text, fontName="Helvetica-Oblique", fontSize=6.6, fillColor=grey))

    _arrow(d, xi + bw, yt + 29, xc, yt + 29)
    label(xi + bw + 6, yt + 32, "missing slot")
    _arrow(d, xc, yt + 9, xi + bw, yt + 9)
    label(xi + bw + 6, yt - 1, "cancel /")
    label(xi + bw + 6, yt - 9, "new request")
    _arrow(d, xc + bw, yt + 19, xe, yt + 19)
    label(xc + bw + 8, yt + 22, "all slots filled")
    _arrow(d, xc + 45, yt, xc + 45, yb + bh)
    label(xc + 4, yb + bh + 30, "several")
    label(xc + 4, yb + bh + 22, "matches")
    _arrow(d, xc + 75, yb + bh, xc + 75, yt)
    label(xc + 79, yb + bh + 30, "user")
    label(xc + 79, yb + bh + 22, "picks")
    _arrow(d, xe + 45, yt, xe + 45, yb + bh)
    label(xe + 4, yb + bh + 26, "needs yes")
    _arrow(d, xe + 75, yb + bh, xe + 75, yt)
    label(xe + 79, yb + bh + 26, "yes")
    _path(d, [(xi + 40, yt + bh), (xi + 40, 204), (xe + 80, 204), (xe + 80, yt + bh)],
          "complete request", (200, 207))
    _path(d, [(xe + 100, yt + bh), (xe + 100, 220), (xi + 20, 220), (xi + 20, yt + bh)],
          "done: reply with status tag", (186, 223))
    _path(d, [(xe + 20, yb), (xe + 20, 12), (xi + 60, 12), (xi + 60, yt)],
          "no / moved on: approval cancelled", (xi + 66, 15))
    return d


DIAGRAMS = {
    "architecture": (diagram_architecture, "High-level architecture. Solid arrows are calls; dashed arrows are optional external services."),
    "pipeline": (diagram_pipeline, "User-to-response pipeline for one turn."),
    "er": (diagram_er, "Data model (SQLite). Foreign keys are enforced; harvest IDs encode their batch."),
    "states": (diagram_states, "Dialogue states kept in DialogueState and persisted per session."),
}


# evidence

def load_evidence(run_tests: bool):
    scen = json.loads((EVIDENCE / "scenario_results.json").read_text())
    nlu = json.loads((EVIDENCE / "nlu_eval.json").read_text())
    summary_file = EVIDENCE / "pytest_summary.txt"
    if run_tests:
        out = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider"], cwd=ROOT,
                             capture_output=True, text=True).stdout
        line = [l for l in out.splitlines() if " passed" in l or " failed" in l][-1].strip()
        summary_file.write_text(line + "\n")
    line = summary_file.read_text().strip() if summary_file.exists() else "see tests/"
    m = re.search(r"(\d+) passed", line)
    review = EVIDENCE / "code_review" / "summary.txt"
    s = scen["summary"]
    tokens = {
        "pytest": m.group(1) if m else "?",
        "pytest_line": line,
        "scen_passed": str(s["passed"]), "scen_total": str(s["scenarios"]),
        "scen_repeats": str(s["repeats"]), "scen_turns": str(s["turns"]),
        "false_success": str(s["false_success_turns"]),
        "lat_p50": "%.2f" % s["latency_ms"]["p50"], "lat_p95": "%.2f" % s["latency_ms"]["p95"],
        "lat_max": "%.2f" % s["latency_ms"]["max"], "lat_samples": str(s["latency_ms"]["samples"]),
        "nlu_acc": "%.1f%%" % (100 * nlu["intent_accuracy"]), "nlu_f1": "%.3f" % nlu["macro_f1"],
        "slot_batch": "%.0f%%" % (100 * nlu["slot_accuracy"].get("batch_id", 0)),
        "slot_weight": "%.0f%%" % (100 * nlu["slot_accuracy"].get("weight_kg", 0)),
        "python": "Python %s" % s["python"], "platform_short": s["platform"].split("-")[0],
        "sqlite": sqlite3.sqlite_version,
        "review_summary": review.read_text().strip() if review.exists() else "",
    }
    modes_file = EVIDENCE / "nlu_eval_modes.json"
    if modes_file.exists():
        modes = json.loads(modes_file.read_text())
        tokens["llm_model"] = modes.get("model", "")
        for r in modes["results"]:
            key = "%s_%s" % ({"rule": "rule", "hybrid": "hyb", "openai": "llm", "anthropic": "llm"}[r["backend"]],
                             {"canonical": "canon", "paraphrases": "para"}[r["dataset"]])
            tokens[key + "_acc"] = "%.1f%%" % (100 * r["intent_accuracy"])
            tokens[key + "_f1"] = "%.3f" % r["macro_f1"]
            tokens[key + "_p50"] = "%.0f" % r["latency_ms_p50"]
            tokens[key + "_p90"] = "%.0f" % r["latency_ms_p90"]
            tokens[key + "_calls"] = str(r["llm_calls"])
            tokens[key + "_n"] = str(r["utterances"])
    return scen, nlu, tokens


def scenario_table(scen):
    rows = [["ID", "Type", "Scenario", "Expected statuses", "Actual statuses", "Result"]]
    spec = {s["id"]: s for s in json.loads((ROOT / "data" / "scenarios" / "scenarios.json").read_text())}
    for r in scen["results"]:
        expected = "; ".join(",".join(t["status"]) or "none" for t in spec[r["id"]]["turns"])
        actual = "; ".join(",".join(t["statuses"]) or "none" for t in r["turns"])
        rows.append([r["id"], r["type"], r["title"], expected, actual, "PASS" if r["passed"] else "FAIL"])
    return table(rows, [1.1 * cm, 1.6 * cm, 5.6 * cm, 3.5 * cm, 3.5 * cm, 1.7 * cm])


def nlu_tables(nlu):
    rows = [["Intent", "Support", "Precision", "Recall", "F1"]]
    rows += [[p["intent"], p["support"], "%.2f" % p["precision"], "%.2f" % p["recall"], "%.2f" % p["f1"]]
             for p in nlu["per_intent"]]
    intents = table(rows, [5 * cm, 2.5 * cm, 2.5 * cm, 2.5 * cm, 2.5 * cm])
    srows = [["Slot", "Support", "Exact-match accuracy"]]
    srows += [[k, nlu["slot_support"][k], "%.1f%%" % (100 * v)] for k, v in nlu["slot_accuracy"].items()]
    slots = table(srows, [5 * cm, 2.5 * cm, 4 * cm])
    return intents, slots


def transcripts(scen, ids):
    out = []
    by_id = {r["id"]: r for r in scen["results"]}
    for sid in ids:
        r = by_id[sid]
        lines = []
        for t in r["turns"]:
            lines.append("you> " + (t["user"] or "(empty)"))
            lines.append("bot> " + t["bot"].replace("\n", "\n     "))
        block = [Paragraph("<b>%s</b>: %s" % (sid, inline(r["title"])), BODY), code_block("\n".join(lines)),
                 Spacer(1, 6)]
        out.append(KeepTogether(block))
    return out


def screenshot(spec):
    name, _, text = spec.partition("|")
    path = EVIDENCE / "screenshots" / name.strip()
    if path.exists():
        img = Image(str(path))
        ratio = img.imageHeight / float(img.imageWidth)
        img.drawWidth, img.drawHeight = WIDTH, WIDTH * ratio
        if img.drawHeight > 12 * cm:
            img.drawHeight, img.drawWidth = 12 * cm, 12 * cm / ratio
        return [img, caption(text)]
    box = Table([[Paragraph("<b>Screenshot to add:</b> %s<br/>Save it as <font face='Courier'>evidence/screenshots/%s</font> "
                            "and rebuild the report." % (inline(text), name.strip()), CELL)]],
                colWidths=[WIDTH], rowHeights=[2.2 * cm])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#c2410c")),
                             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 8)]))
    return [box, Spacer(1, 8)]


def cover(meta):
    out = [Spacer(1, 2.2 * cm),
           Paragraph("BITS Pilani WILP  |  Conversational AI (S1-26_AIMLCZG521)", ParagraphStyle(
               "k", parent=BODY, textColor=ACCENT, fontName="Helvetica-Bold")),
           Spacer(1, 0.4 * cm),
           Paragraph("HydroTrace: a conversational assistant for hydroponic crop-batch traceability",
                     ParagraphStyle("t", parent=H1, fontSize=21, leading=26, textColor=INK)),
           Paragraph("Assignment 1, Phase I: system design and core implementation",
                     ParagraphStyle("st", parent=BODY, fontSize=12, leading=16)),
           Spacer(1, 0.8 * cm),
           Paragraph("Group %s" % meta["group"], H2)]
    rows = [["Member", "Registration no.", "Role"]]
    for m in meta["members"]:
        rows.append([m["name"], m["reg"], m.get("role", "")])
    out.append(table(rows, [6 * cm, 4.5 * cm, 6.5 * cm]))
    out += [Spacer(1, 0.6 * cm),
            table([["Item", "Value"],
                   ["Coordinator", meta["coordinator"]],
                   ["GitHub repository (tag assignment-1)", meta["github_url"]],
                   ["Microsoft Stream video", meta["stream_url"]],
                   ["Submitted", meta["date"]]], [6 * cm, 11 * cm]),
            PageBreak()]
    return out


def contributions(meta):
    rows = [["Member", "Reg. no.", "Technical contribution", "Video timestamp", "Demonstrated component",
             "Repository evidence"]]
    for m in meta["members"]:
        rows.append([m["name"], m["reg"], m["module"], m["timestamp"], m["demo"], m["evidence"]])
    return table(rows, [2.6 * cm, 1.8 * cm, 3.2 * cm, 2 * cm, 3.4 * cm, 4 * cm])


# markdown

def render(md: str, meta, scen, nlu, tokens):
    for key, value in tokens.items():
        md = md.replace("{{%s}}" % key, value)
    flow = []
    lines = md.splitlines()
    i = 0
    para = []

    def flush():
        if para:
            flow.append(Paragraph(inline(" ".join(para)), BODY))
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("```"):
                j += 1
            flow.append(code_block("\n".join(lines[i + 1:j])))
            flow.append(Spacer(1, 6))
            i = j + 1
            continue
        m = re.match(r"^\[\[(\w+)(?::(.*))?\]\]$", stripped)
        if m:
            flush()
            kind, arg = m.group(1), m.group(2) or ""
            if kind == "cover":
                flow += cover(meta)
            elif kind == "diagram":
                fn, cap = DIAGRAMS[arg]
                flow.append(KeepTogether([fn(), caption(cap)]))
            elif kind == "table" and arg == "scenarios":
                flow.append(scenario_table(scen))
            elif kind == "table" and arg == "nlu_intents":
                flow.append(nlu_tables(nlu)[0])
            elif kind == "table" and arg == "nlu_slots":
                flow.append(Spacer(1, 6))
                flow.append(nlu_tables(nlu)[1])
            elif kind == "table" and arg == "contributions":
                flow.append(contributions(meta))
            elif kind == "transcripts":
                flow += transcripts(scen, [x.strip() for x in arg.split(",")])
            elif kind == "screenshot":
                flow += screenshot(arg)
            elif kind == "link":
                flow.append(Paragraph(inline(meta["github_url" if arg == "github" else "stream_url"]), BODY))
            elif kind == "pagebreak":
                flow.append(PageBreak())
            i += 1
            continue
        link = re.match(r"^(.*?)\[\[link:(\w+)\]\]\s*$", stripped)
        if link:
            flush()
            url = meta["github_url" if link.group(2) == "github" else "stream_url"]
            flow.append(Paragraph(inline(link.group(1) + url), BODY))
            i += 1
            continue
        if stripped.startswith("## "):
            flush()
            flow.append(Paragraph(inline(stripped[3:]), H1))
        elif stripped.startswith("### "):
            flush()
            flow.append(Paragraph(inline(stripped[4:]), H2))
        elif stripped.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.match(r"^:?-+:?$", c) for c in cells):
                    rows.append(cells)
                i += 1
            flow.append(table(rows, auto_widths(rows)))
            flow.append(Spacer(1, 6))
            continue
        elif re.match(r"^(- |\d+\. )", stripped):
            flush()
            bullet = "•" if stripped.startswith("- ") else stripped.split(".")[0] + "."
            text = stripped[2:] if stripped.startswith("- ") else stripped.split(". ", 1)[1]
            flow.append(Paragraph(inline(text), BULLET, bulletText=bullet))
        elif not stripped:
            flush()
        else:
            para.append(stripped)
        i += 1
    flush()
    return flow


def on_page(canvas, doc):
    if doc.page == 1:
        return
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(colors.HexColor("#6b7280"))
    canvas.drawString(2 * cm, A4[1] - 1.2 * cm, "BITS Pilani WILP | Conversational AI | S1-26_AIMLCZG521 | Group 52 | Phase I")
    canvas.drawRightString(A4[0] - 2 * cm, 1.1 * cm, "Page %d" % doc.page)
    canvas.restoreState()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-tests", action="store_true")
    args = ap.parse_args()
    meta = json.loads((ROOT / "report" / "meta.json").read_text())
    scen, nlu, tokens = load_evidence(run_tests=not args.no_tests)
    md = (ROOT / "report" / "report.md").read_text(encoding="utf-8")
    out = ROOT / "report" / ("Group_%s_A1_PhaseI_Report.pdf" % meta["group"])
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                            title="Group %s A1 Phase I Report" % meta["group"], author="Group %s" % meta["group"])
    doc.build(render(md, meta, scen, nlu, tokens), onFirstPage=on_page, onLaterPages=on_page)
    print("Wrote %s (%s)" % (out, tokens["pytest_line"]))


if __name__ == "__main__":
    main()

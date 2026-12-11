from __future__ import annotations

import argparse
import os
import sys
import uuid

from .app import HydroTraceApp
from .config import get_settings, today
from .seed import reset_demo

BANNER = """HydroTrace: hydroponic crop-batch traceability assistant (Group 52, Phase I)
Parser: {parser} | Database: {db} | Session: {session}
Type 'help' for examples. Commands: :state  :reset  :quit
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hydrotrace", description="Chat with the traceability assistant.")
    ap.add_argument("--db", help="SQLite file (default from HYDRO_DB_PATH)")
    ap.add_argument("--session", default=None, help="Session ID. Reuse one to resume a conversation.")
    ap.add_argument("--backend", choices=["rule", "hybrid", "anthropic", "openai"],
                    help="Override HYDRO_NLU_BACKEND for this run (hybrid = rules first, local LLM when unsure)")
    ap.add_argument("--seed", action="store_true", help="Reset the database to the synthetic demo farm first")
    ap.add_argument("--once", metavar="TEXT", help="Send one message, print the reply and exit")
    args = ap.parse_args(argv)

    if args.backend:
        os.environ["HYDRO_NLU_BACKEND"] = args.backend
    settings = get_settings()
    db_path = args.db or settings.db_path
    fresh = db_path == ":memory:" or not os.path.exists(db_path)
    app = HydroTraceApp(settings=settings, db_path=db_path)
    if args.seed or fresh:
        reset_demo(app.repo, today())
    session = args.session or "cli-" + uuid.uuid4().hex[:8]

    if args.once:
        print(app.chat(session, args.once).text)
        app.close()
        return 0

    shown = db_path
    if db_path != ":memory:" and os.path.abspath(db_path).startswith(os.getcwd() + os.sep):
        shown = os.path.relpath(db_path)
    parser_label = getattr(app.parser, "name", "rule")
    if hasattr(app.parser, "ping"):
        parser_label += " (%s)" % getattr(app.parser, "model", "")
        if not app.parser.ping():
            parser_label += " UNREACHABLE: every turn will use the rule parser until the model server is up"
    print(BANNER.format(parser=parser_label, db=shown, session=session))
    while True:
        try:
            text = input("you> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        cmd = text.strip().lower()
        if cmd in (":quit", ":q", "exit", "quit"):
            break
        if cmd == ":reset":
            app.dialogue.reset(session)
            print("bot> Conversation state cleared. The database is unchanged.")
            continue
        if cmd == ":state":
            print(app.dialogue.load_state(session).to_json())
            continue
        try:
            reply = app.chat(session, text)
        except Exception as exc:  # last line of defence: the REPL must not die mid-shift
            # DialogueManager.handle runs the turn in one transaction, so it was rolled back.
            print("bot> [FAILED] Internal error (%s: %s). The turn was rolled back and nothing was "
                  "saved." % (type(exc).__name__, exc))
            continue
        print("bot> " + reply.text.replace("\n", "\n     "))
    app.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

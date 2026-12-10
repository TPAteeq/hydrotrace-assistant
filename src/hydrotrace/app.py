from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .config import Settings, get_settings, today as default_today
from .db import connect
from .dialogue import DialogueManager, Reply
from .nlu import build_parser
from .repository import Repository
from .tools import Coordinator


class HydroTraceApp:
    """Wires the layers together and gives one callable API: chat(session_id, text) -> Reply."""

    def __init__(self, settings: Optional[Settings] = None, db_path: Optional[str] = None,
                 parser=None, today_fn: Callable = default_today, log_turns: bool = True):
        self.settings = settings or get_settings()
        self.conn = connect(db_path or self.settings.db_path)
        self.repo = Repository(self.conn)
        self.tools = Coordinator(self.repo, label_printer_url=self.settings.label_printer_url,
                                 today_fn=today_fn)
        self.parser = parser or build_parser(self.settings)
        self.dialogue = DialogueManager(self.repo, self.tools, self.parser, today_fn=today_fn)
        self.log_path = Path(self.settings.log_path) if log_turns else None

    def chat(self, session_id: str, text: str) -> Reply:
        started = time.perf_counter()
        reply = self.dialogue.handle(session_id, text)
        latency_ms = (time.perf_counter() - started) * 1000
        self._log_turn(session_id, text, reply, latency_ms)
        return reply

    def _log_turn(self, session_id: str, text: str, reply: Reply, latency_ms: float) -> None:
        """Best effort. By the time we log, the turn is committed, so a logging error must not
        surface as a failed turn (the user would retry and create a duplicate)."""
        if self.log_path is None:
            return
        record = {"ts": datetime.now().isoformat(timespec="seconds"), "session": session_id,
                  "user": text, "intent": reply.intent, "parser": reply.source,
                  "statuses": reply.statuses, "asked": reply.asked,
                  "latency_ms": round(latency_ms, 2)}
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
        except OSError as exc:
            print("warning: could not write turn log %s: %s" % (self.log_path, exc), file=sys.stderr)

    def close(self) -> None:
        self.conn.close()

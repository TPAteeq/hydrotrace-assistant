from datetime import date

import pytest

from hydrotrace.app import HydroTraceApp
from hydrotrace.config import get_settings
from hydrotrace.nlu import RuleParser
from hydrotrace.seed import seed_demo

TODAY = date(2026, 12, 10)


@pytest.fixture
def app():
    a = HydroTraceApp(settings=get_settings(), db_path=":memory:", parser=RuleParser(),
                      today_fn=lambda: TODAY, log_turns=False)
    seed_demo(a.repo, TODAY)
    yield a
    a.close()


@pytest.fixture
def chat(app):
    """chat("text") -> Reply, all in one session so context carries over."""
    return lambda text, session="test": app.chat(session, text)

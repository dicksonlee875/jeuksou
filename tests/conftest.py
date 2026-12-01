import datetime as dt
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    """Every test runs as if today is 1 Dec 2026."""
    import scraper
    monkeypatch.setattr(scraper, "TODAY", dt.date(2026, 12, 1))


@pytest.fixture
def fixture_html():
    return lambda name: (FIX / name).read_text(encoding="utf-8")

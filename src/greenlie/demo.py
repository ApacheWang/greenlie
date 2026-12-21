"""Built-in 3-second showcase demonstrating how greenlie catches AI fake-green tests."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from greenlie.engine import run_check
from greenlie.models import CheckReport
from greenlie.report import render_html
from greenlie.sandbox import safe_remove_tree

_DEMO_PROD = '''"""Checkout pricing & rate-limit logic (newly written by an AI coding agent)."""

from __future__ import annotations


def apply_discount(amount: int, tier: str, is_vip: bool = False) -> int:
    """Apply tier discount while keeping orders <= 100 undiscounted unless VIP."""
    if amount <= 100 and not is_vip:
        return amount
    if tier == "gold":
        return max(0, amount - 25)
    return max(0, amount - 10)


def clamp_retries(retries: int, max_retries: int) -> int:
    """Clamp retry count strictly into [0, max_retries]."""
    if retries < 0:
        return 0
    if retries >= max_retries:
        return max_retries
    return retries
'''

_DEMO_TESTS = '''"""AI-generated unit tests — ALL 4 PASS in pytest, yet hide real Green Lies!"""

from unittest.mock import patch

from pricing import apply_discount, clamp_retries


def test_apply_discount_smoke():
    # GL-SLOP-002: hollow assertion only checks `is not None`
    result = apply_discount(100, "gold", is_vip=False)
    assert result is not None


def test_apply_discount_gold_happy_path():
    # Misses boundary amount==100, misses VIP bypass, misses non-gold branch
    assert apply_discount(200, "gold") == 175


def test_apply_discount_mocked_sut():
    # GL-SLOP-003: mocks the function under test itself!
    with patch("pricing.apply_discount", return_value=75) as fake:
        assert fake(100, "gold", is_vip=True) == 75
        fake.assert_called_once()


def test_clamp_retries_basic():
    # Misses retries < 0 and exact boundary retries == max_retries
    assert clamp_retries(2, 5) == 2
'''


def run_demo(*, html_out: Path | None = None, jobs: int = 2) -> CheckReport:
    """Run an instant self-contained demo exposing classic AI green lies."""
    tmp = Path(tempfile.mkdtemp(prefix="greenlie-demo-"))
    try:
        (tmp / "pricing.py").write_text(_DEMO_PROD, encoding="utf-8", newline="\n")
        (tmp / "test_pricing.py").write_text(_DEMO_TESTS, encoding="utf-8", newline="\n")

        cmd = f'"{sys.executable}" -m pytest -x -q test_pricing.py'
        report = run_check(
            tmp,
            files=["pricing.py", "test_pricing.py"],
            cmd=cmd,
            max_mutants=16,
            jobs=jobs,
            timeout=10.0,
        )
        if html_out is not None:
            html_out.parent.mkdir(parents=True, exist_ok=True)
            html_out.write_text(render_html(report), encoding="utf-8", newline="\n")
        return report
    finally:
        safe_remove_tree(tmp)

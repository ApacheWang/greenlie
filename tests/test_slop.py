from __future__ import annotations

from pathlib import Path

from greenlie.models import FileDiff, Language, SlopSeverity
from greenlie.slop import audit_test_slop


def test_detects_assertion_free_python_and_js_tests(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    py_test = tmp_path / "tests" / "test_billing.py"
    py_test.write_text(
        """import pytest

def helper_make_user():
    return {"id": 1}

def test_runs_without_assertions():
    x = 1 + 2
    _ = helper_make_user()

def test_valid_raises():
    with pytest.raises(ValueError):
        int("nope")
""",
        encoding="utf-8",
    )
    js_test = tmp_path / "tests" / "billing.test.ts"
    js_test.write_text(
        """it("does nothing useful", () => {
  const x = 1 + 1;
  console.log(x);
});

it("checks real value", () => {
  expect(1 + 1).toBe(2);
});
""",
        encoding="utf-8",
    )

    diffs = [
        FileDiff("tests/test_billing.py", Language.PYTHON, True, frozenset(range(1, 14)), 0, 13),
        FileDiff("tests/billing.test.ts", Language.TYPESCRIPT, True, frozenset(range(1, 10)), 0, 9),
    ]
    findings = audit_test_slop(tmp_path, diffs)
    slop1 = [f for f in findings if f.rule_id == "GL-SLOP-001"]
    assert len(slop1) == 2
    assert {f.symbol for f in slop1} == {"test_runs_without_assertions", "does nothing useful"}
    assert all(f.severity == SlopSeverity.HIGH for f in slop1)


def test_detects_tautological_and_hollow_assertions_without_false_positives(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    py_test = tmp_path / "tests" / "test_hollow.py"
    py_test.write_text(
        """def test_tautology():
    assert True

def test_hollow_not_none():
    res = {"total": 42}
    assert res is not None

def test_strong_with_not_none_guard():
    res = {"total": 42}
    assert res is not None
    assert res["total"] == 42
""",
        encoding="utf-8",
    )
    diffs = [
        FileDiff("tests/test_hollow.py", Language.PYTHON, True, frozenset(range(1, 13)), 0, 12),
    ]
    findings = audit_test_slop(tmp_path, diffs)
    slop2 = [f for f in findings if f.rule_id == "GL-SLOP-002"]
    assert {f.symbol for f in slop2} == {"test_tautology", "test_hollow_not_none"}


def test_detects_self_confirming_sut_mock_but_allows_external_mock(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "pricing.py").write_text(
        """def calculate_discount(amount, tier):
    if amount <= 100:
        return 0
    return amount * 0.1
""",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_pricing.py").write_text(
        """from unittest.mock import patch

def test_mocks_the_sut():
    with patch("src.pricing.calculate_discount", return_value=25) as mocked:
        val = mocked(250, "gold")
        assert val == 25
        mocked.assert_called_once()

def test_mocks_external_http_only():
    with patch("requests.get", return_value={"ok": True}):
        assert 1 + 1 == 2
""",
        encoding="utf-8",
    )
    diffs = [
        FileDiff("src/pricing.py", Language.PYTHON, False, frozenset({1, 2, 3, 4}), 0, 4),
        FileDiff("tests/test_pricing.py", Language.PYTHON, True, frozenset(range(1, 13)), 0, 12),
    ]
    findings = audit_test_slop(tmp_path, diffs)
    slop3 = [f for f in findings if f.rule_id == "GL-SLOP-003"]
    assert len(slop3) == 1
    assert slop3[0].symbol == "test_mocks_the_sut"


def test_detects_swallowed_exception_unconditional_skip_and_untested_diff(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    prod_lines = [f"x{i} = {i}" for i in range(12)]
    (tmp_path / "src" / "big.py").write_text("\n".join(prod_lines) + "\n", encoding="utf-8")
    (tmp_path / "tests" / "test_skip.py").write_text(
        """import pytest

def test_swallows_error():
    try:
        risky()
    except Exception:
        pass
    assert 1 == 1

def test_always_skipped():
    pytest.skip("broken")

def test_guarded_skip():
    has_gpu = False
    if not has_gpu:
        pytest.skip("requires GPU")
    assert 2 == 2
""",
        encoding="utf-8",
    )

    # Check GL-SLOP-004 on tests/test_skip.py
    findings_skip = audit_test_slop(
        tmp_path,
        [FileDiff("tests/test_skip.py", Language.PYTHON, True, frozenset(range(1, 18)), 0, 17)],
    )
    slop4 = [f for f in findings_skip if f.rule_id == "GL-SLOP-004"]
    assert {f.symbol for f in slop4} == {"test_swallows_error", "test_always_skipped"}

    # Check GL-SLOP-005 on untested 12-line prod diff
    findings_untested = audit_test_slop(
        tmp_path,
        [FileDiff("src/big.py", Language.PYTHON, False, frozenset(range(1, 13)), 0, 12)],
    )
    # Check GL-SLOP-005 on untested 12-line prod diff
    findings_untested = audit_test_slop(
        tmp_path,
        [FileDiff("src/big.py", Language.PYTHON, False, frozenset(range(1, 13)), 0, 12)],
    )
    assert any(f.rule_id == "GL-SLOP-005" for f in findings_untested)


def test_helper_delegation_and_invalid_escape_have_zero_false_positives_or_warnings(
    tmp_path: Path,
) -> None:
    import warnings

    (tmp_path / "tests").mkdir()
    py_test = tmp_path / "tests" / "test_delegated.py"
    py_test.write_text(
        """PATTERN = "\\d+"

class TestFloat8:
    def _test_impl(self, val):
        assert val > 0

    def test_delegates_to_helper(self):
        self._test_impl(42)

    def _empty_helper(self):
        return 1

    def test_delegates_to_empty_helper(self):
        self._empty_helper()
""",
        encoding="utf-8",
    )
    diffs = [
        FileDiff("tests/test_delegated.py", Language.PYTHON, True, frozenset(range(1, 16)), 0, 15)
    ]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        findings = audit_test_slop(tmp_path, diffs)

    assert not [w for w in caught if issubclass(w.category, SyntaxWarning)]
    slop1 = [f for f in findings if f.rule_id == "GL-SLOP-001"]
    assert [f.symbol for f in slop1] == ["test_delegates_to_empty_helper"]

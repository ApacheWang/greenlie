"""Static Test-Slop & Diff-Drift auditor (<1s, zero test execution)."""

from __future__ import annotations

import ast
import re
import warnings
from pathlib import Path

from greenlie.diff import find_rust_test_lines
from greenlie.models import FileDiff, Language, SlopFinding, SlopSeverity

_PY_ASSERT_CALL_NAMES = frozenset(
    {
        "raises",
        "warns",
        "fail",
        "approx",
        "expect",
        "verify",
        "assert_called",
        "assert_called_once",
        "assert_called_with",
        "assert_called_once_with",
        "assert_any_call",
        "assert_has_calls",
        "assert_not_called",
    }
)

_PY_PATCH_FUNCS = frozenset({"patch", "setattr"})

_JS_TEST_RE = re.compile(r"\b(?:it|test)\s*\(\s*(['\"`])([^'\"`]+)\1")
_JS_ASSERT_RE = re.compile(r"\b(?:expect\s*\(|assert(?:\.|_|\s*\()|should\b|rejects\b|throws\b)")
_JS_HOLLOW_RE = re.compile(
    r"\bexpect\s*\([^)]*\)\s*\.\s*(?:toBeDefined|toBeTruthy|not\.toBeNull|not\.toBeUndefined)\s*\("
)
_JS_TAUTOLOGY_RE = re.compile(r"\bexpect\s*\(\s*true\s*\)\s*\.\s*toBe\s*\(\s*true\s*\)")
_JS_SKIP_RE = re.compile(r"\b(?:it|test|describe)\.skip\s*\(")

_GO_TEST_RE = re.compile(r"^\s*func\s+(Test\w+)\s*\(")
_GO_ASSERT_RE = re.compile(
    r"\b(?:t\.(?:Error|Errorf|Fatal|Fatalf|Fail|FailNow)|assert\.\w+|require\.\w+)\s*\("
)

_RS_TEST_ATTR_RE = re.compile(r"^\s*#\s*\[\s*(?:[\w:]+::)?test\s*\]")
_RS_FN_RE = re.compile(r"\bfn\s+(\w+)\s*\(")
_RS_ASSERT_RE = re.compile(r"\b(?:assert!|assert_eq!|assert_ne!|debug_assert!|should_panic)")

_PROD_DEF_RE = re.compile(
    r"\b(?:function|func|fn)\s+([A-Za-z_]\w*)|\b(?:export\s+)?(?:const|let)\s+([A-Za-z_]\w*)\s*="
)


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _full_call_dotted(node: ast.Call) -> str:
    parts: list[str] = []
    cur: ast.expr = node.func
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    return ".".join(reversed(parts))


def _is_assertion_call(node: ast.Call) -> bool:
    name = _call_name(node)
    if not name:
        return False
    low = name.lower()
    if low in _PY_ASSERT_CALL_NAMES:
        return True
    if low.startswith(("assert", "check_", "verify_", "expect_")):
        return True
    return False


def _is_tautology_assert(node: ast.Assert) -> bool:
    test = node.test
    if isinstance(test, ast.Constant):
        return bool(test.value)
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        op = test.ops[0]
        if isinstance(op, (ast.Eq, ast.Is)):
            return ast.dump(test.left) == ast.dump(test.comparators[0])
    return False


def _is_hollow_assert(node: ast.Assert) -> bool:
    """Return True if assert only checks presence/type (e.g. `is not None`, `isinstance`)."""
    test = node.test
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        op = test.ops[0]
        comp = test.comparators[0]
        if isinstance(op, ast.IsNot) and isinstance(comp, ast.Constant) and comp.value is None:
            return True
    if isinstance(test, ast.Call):
        name = _call_name(test)
        if name in {"isinstance", "hasattr", "callable"}:
            return True
    if isinstance(test, ast.Name):
        return True
    return False


def _safe_ast_parse(source: str) -> ast.Module | None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        try:
            return ast.parse(source)
        except SyntaxError:
            return None


def _extract_modified_python_symbols(source: str, added_lines: frozenset[int]) -> set[str]:
    tree = _safe_ast_parse(source)
    if tree is None:
        return set()
    syms: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = node.lineno
            end = node.end_lineno or start
            if any(start <= ln <= end for ln in added_lines):
                if not node.name.startswith("_"):
                    syms.add(node.name)
    return syms


def _extract_modified_generic_symbols(source: str, added_lines: frozenset[int]) -> set[str]:
    syms: set[str] = set()
    for idx, line in enumerate(source.splitlines(), start=1):
        if idx not in added_lines:
            continue
        m = _PROD_DEF_RE.search(line)
        if m:
            name = m.group(1) or m.group(2)
            if name and len(name) > 2:
                syms.add(name)
    return syms


def _extract_patched_symbols(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[int, str]]:
    """Return [(lineno, target_string)] for patch/monkeypatch calls inside a Python test."""
    patched: list[tuple[int, str]] = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        dotted = _full_call_dotted(node)
        if name == "patch" or dotted.endswith(".patch"):
            if (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                patched.append((node.lineno, node.args[0].value))
        elif dotted.endswith(".patch.object") or name == "setattr":
            if (
                len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                patched.append((node.lineno, node.args[1].value))
            elif (
                len(node.args) >= 1
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                patched.append((node.lineno, node.args[0].value))
    return patched


_GENERIC_MOCK_NAMES = frozenset(
    {
        "__init__",
        "forward",
        "run",
        "main",
        "load",
        "save",
        "get",
        "set",
        "call",
        "open",
        "close",
        "read",
        "write",
        "init",
        "setup",
        "build",
        "create",
        "update",
        "delete",
        "parse",
        "format",
        "render",
        "process",
        "execute",
        "handle",
        "start",
        "stop",
        "train",
        "eval",
        "step",
        "reset",
    }
)


def _collect_verifying_helpers(tree: ast.Module) -> set[str]:
    """Return names of functions/methods in the same file that assert (up to 3 call hops)."""
    direct_verifiers: set[str] = set()
    callees_by_fn: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        has_verify = False
        callees: set[str] = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assert):
                has_verify = True
            elif isinstance(sub, ast.Call):
                if _is_assertion_call(sub):
                    has_verify = True
                cname = _call_name(sub)
                if cname:
                    callees.add(cname)
        callees_by_fn[node.name] = callees
        if has_verify:
            direct_verifiers.add(node.name)

    verifiers = set(direct_verifiers)
    for _ in range(3):
        added = False
        for fn_name, callees in callees_by_fn.items():
            if fn_name not in verifiers and (callees & verifiers):
                verifiers.add(fn_name)
                added = True
        if not added:
            break
    return verifiers


def _audit_python_test_file(
    path: str,
    source: str,
    added_lines: frozenset[int],
    prod_symbols: set[str],
) -> list[SlopFinding]:
    tree = _safe_ast_parse(source)
    if tree is None:
        return []

    verifying_helpers = _collect_verifying_helpers(tree)
    findings: list[SlopFinding] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test_"):
            continue
        start = node.lineno
        end = node.end_lineno or start
        if not any(start <= ln <= end for ln in added_lines):
            continue

        asserts: list[ast.Assert] = []
        verify_calls: list[ast.Call] = []
        swallowed_lines: list[int] = []
        direct_calls: set[str] = set()
        referenced_names: set[str] = set()

        for sub in ast.walk(node):
            if isinstance(sub, ast.Assert):
                asserts.append(sub)
            elif isinstance(sub, ast.Name):
                referenced_names.add(sub.id)
            elif isinstance(sub, ast.Attribute):
                referenced_names.add(sub.attr)
            elif isinstance(sub, ast.Call):
                if _is_assertion_call(sub):
                    verify_calls.append(sub)
                cname = _call_name(sub)
                if cname:
                    direct_calls.add(cname)
            elif isinstance(sub, ast.ExceptHandler):
                body = sub.body
                if len(body) == 1 and isinstance(body[0], (ast.Pass, ast.Return)):
                    if isinstance(body[0], ast.Pass) or body[0].value is None:
                        swallowed_lines.append(sub.lineno)

        # GL-SLOP-004: Swallowed exception inside test
        for sl in swallowed_lines:
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-004",
                    severity=SlopSeverity.MEDIUM,
                    path=path,
                    line=sl,
                    symbol=node.name,
                    message="Exception swallowed silently with `pass`/`return` inside test.",
                    suggestion="Remove silent `except: pass` or assert the expected exception explicitly via `pytest.raises`.",
                )
            )

        # GL-SLOP-004: Unconditional top-level skip in test body
        for stmt in node.body:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                dotted = _full_call_dotted(stmt.value)
                if dotted.endswith(".skip") or _call_name(stmt.value) == "skip":
                    findings.append(
                        SlopFinding(
                            rule_id="GL-SLOP-004",
                            severity=SlopSeverity.MEDIUM,
                            path=path,
                            line=stmt.lineno,
                            symbol=node.name,
                            message="Unconditional skip in test body bypasses verification.",
                            suggestion="Guard skip with an explicit environment condition or fix the test.",
                        )
                    )

        # Skip assertion checks if the test unconditionally skips
        if any(
            f.rule_id == "GL-SLOP-004" and f.symbol == node.name and "skip" in f.message.lower()
            for f in findings
        ):
            continue

        # GL-SLOP-001: Assertion-free test (respecting direct calls & spawned callbacks to verifying helpers)
        delegates_to_verifier = bool(
            ((direct_calls | referenced_names) - {node.name}) & verifying_helpers
        )
        if not asserts and not verify_calls and not delegates_to_verifier:
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-001",
                    severity=SlopSeverity.HIGH,
                    path=path,
                    line=node.lineno,
                    symbol=node.name,
                    message="Test function executes code with zero assertions (smoke-only green lie).",
                    suggestion="Assert concrete return values, state transitions, or expected exceptions.",
                )
            )
            continue

        # GL-SLOP-002: Tautological or hollow-only assertions
        tautologies = [a for a in asserts if _is_tautology_assert(a)]
        if tautologies:
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-002",
                    severity=SlopSeverity.HIGH,
                    path=path,
                    line=tautologies[0].lineno,
                    symbol=node.name,
                    message="Tautological assertion (`assert True` / `assert x == x`) always passes.",
                    suggestion="Replace tautology with an assertion tied to real computed output.",
                )
            )
        elif asserts and not verify_calls and all(_is_hollow_assert(a) for a in asserts):
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-002",
                    severity=SlopSeverity.HIGH,
                    path=path,
                    line=asserts[0].lineno,
                    symbol=node.name,
                    message="Test only checks presence/type (`is not None` / `isinstance`) without verifying values.",
                    suggestion="Assert exact output values or invariants so wrong calculations fail the test.",
                )
            )

        # GL-SLOP-003: Mocking the modified system under test itself
        if prod_symbols and len(prod_symbols) <= 60:
            for patch_line, target in _extract_patched_symbols(node):
                leaf = target.rsplit(".", 1)[-1]
                if (
                    leaf in prod_symbols
                    and leaf not in _GENERIC_MOCK_NAMES
                    and leaf not in direct_calls
                ):
                    findings.append(
                        SlopFinding(
                            rule_id="GL-SLOP-003",
                            severity=SlopSeverity.HIGH,
                            path=path,
                            line=patch_line,
                            symbol=node.name,
                            message=f"Test mocks modified production symbol `{leaf}` instead of executing it.",
                            suggestion=f"Call real `{leaf}` directly; only mock external I/O boundaries.",
                        )
                    )
                    break

    return findings


def _audit_python_prod_swallowed(
    path: str, source: str, added_lines: frozenset[int]
) -> list[SlopFinding]:
    tree = _safe_ast_parse(source)
    if tree is None:
        return []
    findings: list[SlopFinding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.lineno in added_lines:
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                findings.append(
                    SlopFinding(
                        rule_id="GL-SLOP-004",
                        severity=SlopSeverity.MEDIUM,
                        path=path,
                        line=node.lineno,
                        symbol="except",
                        message="Newly added `except: pass` silently hides runtime errors.",
                        suggestion="Handle a specific exception explicitly or propagate the failure.",
                    )
                )
    return findings


def _extract_brace_block(lines: list[str], start_idx: int) -> tuple[int, str]:
    """Return (end_1based_line, block_text) starting from 0-based start_idx."""
    depth = 0
    saw_open = False
    collected: list[str] = []
    end_idx = start_idx
    for idx in range(start_idx, len(lines)):
        line = lines[idx]
        collected.append(line)
        end_idx = idx
        for ch in line:
            if ch == "{":
                depth += 1
                saw_open = True
            elif ch == "}":
                depth -= 1
        if saw_open and depth <= 0:
            break
    return (end_idx + 1, "\n".join(collected))


def _audit_js_test_file(path: str, source: str, added_lines: frozenset[int]) -> list[SlopFinding]:
    lines = source.splitlines()
    findings: list[SlopFinding] = []
    for idx, line in enumerate(lines):
        ln = idx + 1
        if _JS_SKIP_RE.search(line) and ln in added_lines:
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-004",
                    severity=SlopSeverity.MEDIUM,
                    path=path,
                    line=ln,
                    symbol="skip",
                    message="Skipped JS/TS test added in diff.",
                    suggestion="Enable the test or remove dead skipped cases.",
                )
            )
            continue

        m = _JS_TEST_RE.search(line)
        if not m:
            continue
        test_name = m.group(2)
        end_ln, block = _extract_brace_block(lines, idx)
        if not any(ln <= a <= end_ln for a in added_lines):
            continue
        if not _JS_ASSERT_RE.search(block):
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-001",
                    severity=SlopSeverity.HIGH,
                    path=path,
                    line=ln,
                    symbol=test_name,
                    message="JS/TS test case has zero assertions (`expect`/`assert`).",
                    suggestion="Add `expect(...)` assertions checking concrete behavior.",
                )
            )
        elif _JS_TAUTOLOGY_RE.search(block):
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-002",
                    severity=SlopSeverity.HIGH,
                    path=path,
                    line=ln,
                    symbol=test_name,
                    message="Tautological assertion `expect(true).toBe(true)` always passes.",
                    suggestion="Assert real return values instead of constants.",
                )
            )
        else:
            expect_count = len(re.findall(r"\bexpect\s*\(", block))
            hollow_count = len(_JS_HOLLOW_RE.findall(block))
            if expect_count > 0 and expect_count == hollow_count:
                findings.append(
                    SlopFinding(
                        rule_id="GL-SLOP-002",
                        severity=SlopSeverity.HIGH,
                        path=path,
                        line=ln,
                        symbol=test_name,
                        message="JS/TS test only uses presence matchers (`toBeDefined`/`toBeTruthy`).",
                        suggestion="Assert concrete output values with `toBe`/`toEqual`.",
                    )
                )
    return findings


def _audit_go_test_file(path: str, source: str, added_lines: frozenset[int]) -> list[SlopFinding]:
    lines = source.splitlines()
    findings: list[SlopFinding] = []
    for idx, line in enumerate(lines):
        m = _GO_TEST_RE.match(line)
        if not m:
            continue
        ln = idx + 1
        end_ln, block = _extract_brace_block(lines, idx)
        if not any(ln <= a <= end_ln for a in added_lines):
            continue
        if not _GO_ASSERT_RE.search(block):
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-001",
                    severity=SlopSeverity.HIGH,
                    path=path,
                    line=ln,
                    symbol=m.group(1),
                    message="Go test function contains no failure assertions (`t.Error`/`t.Fatal`/`require`).",
                    suggestion="Assert expected outputs and call `t.Fatalf`/`t.Errorf` on mismatch.",
                )
            )
    return findings


def _audit_rust_tests(path: str, source: str, added_lines: frozenset[int]) -> list[SlopFinding]:
    lines = source.splitlines()
    findings: list[SlopFinding] = []
    for idx, line in enumerate(lines):
        if not _RS_TEST_ATTR_RE.match(line):
            continue
        # Look ahead for fn name
        fn_idx = idx
        fn_name = "test"
        for probe in range(idx + 1, min(idx + 5, len(lines))):
            m = _RS_FN_RE.search(lines[probe])
            if m:
                fn_idx = probe
                fn_name = m.group(1)
                break
        ln = fn_idx + 1
        end_ln, block = _extract_brace_block(lines, fn_idx)
        header = "\n".join(lines[idx : fn_idx + 1])
        if not any(idx + 1 <= a <= end_ln for a in added_lines):
            continue
        if not _RS_ASSERT_RE.search(header + "\n" + block):
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-001",
                    severity=SlopSeverity.HIGH,
                    path=path,
                    line=ln,
                    symbol=fn_name,
                    message="Rust `#[test]` function contains no `assert!` / `assert_eq!` macro.",
                    suggestion="Add `assert_eq!` or `#[should_panic]` verifying real behavior.",
                )
            )
    return findings


def audit_test_slop(repo_root: Path, diffs: list[FileDiff]) -> list[SlopFinding]:
    """Run all static Test-Slop & Diff-Drift checks (GL-SLOP-001..005)."""
    findings: list[SlopFinding] = []
    prod_symbols: set[str] = set()
    prod_files: list[FileDiff] = []
    prod_added_total = 0
    test_added_total = 0

    # Pass 1: collect modified production symbols & counts
    for fd in diffs:
        full = repo_root / fd.path
        if not full.is_file():
            continue
        try:
            source = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        if fd.is_test:
            test_added_total += len(fd.added_lines)
            continue

        if fd.language == Language.OTHER:
            continue

        if fd.language == Language.RUST:
            rs_test_lines = find_rust_test_lines(source)
            inline_test_added = fd.added_lines & rs_test_lines
            prod_lines = fd.added_lines - rs_test_lines
            test_added_total += len(inline_test_added)
            if inline_test_added:
                findings.extend(_audit_rust_tests(fd.path, source, inline_test_added))
            if prod_lines:
                prod_files.append(fd)
                prod_added_total += len(prod_lines)
                prod_symbols.update(_extract_modified_generic_symbols(source, prod_lines))
        else:
            prod_files.append(fd)
            prod_added_total += len(fd.added_lines)
            if fd.language == Language.PYTHON:
                prod_symbols.update(_extract_modified_python_symbols(source, fd.added_lines))
                findings.extend(_audit_python_prod_swallowed(fd.path, source, fd.added_lines))
            else:
                prod_symbols.update(_extract_modified_generic_symbols(source, fd.added_lines))

    # Pass 2: audit test files
    for fd in diffs:
        if not fd.is_test:
            continue
        full = repo_root / fd.path
        if not full.is_file():
            continue
        try:
            source = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        if fd.language == Language.PYTHON:
            findings.extend(_audit_python_test_file(fd.path, source, fd.added_lines, prod_symbols))
        elif fd.language in (Language.JAVASCRIPT, Language.TYPESCRIPT):
            findings.extend(_audit_js_test_file(fd.path, source, fd.added_lines))
        elif fd.language == Language.GO:
            findings.extend(_audit_go_test_file(fd.path, source, fd.added_lines))
        elif fd.language == Language.RUST:
            findings.extend(_audit_rust_tests(fd.path, source, fd.added_lines))

    # GL-SLOP-005: Untested production diff or scattered scope creep
    if prod_added_total >= 10 and test_added_total == 0 and prod_files:
        findings.append(
            SlopFinding(
                rule_id="GL-SLOP-005",
                severity=SlopSeverity.MEDIUM,
                path=prod_files[0].path,
                line=min(prod_files[0].added_lines) if prod_files[0].added_lines else 1,
                symbol="diff",
                message=f"Diff modifies {prod_added_total} production lines with 0 test lines added or updated.",
                suggestion="Add targeted regression tests exercising the changed production paths.",
            )
        )
    if len(prod_files) >= 6:
        small_files = sum(1 for f in prod_files if len(f.added_lines) < 4)
        if small_files / len(prod_files) > 0.6:
            findings.append(
                SlopFinding(
                    rule_id="GL-SLOP-005",
                    severity=SlopSeverity.INFO,
                    path=prod_files[0].path,
                    line=1,
                    symbol="scope-creep",
                    message=f"Scattered edits across {len(prod_files)} production files ({small_files} with <4 lines); possible AI scope creep.",
                    suggestion="Review diff for unrequested renames or unrelated refactors.",
                )
            )

    return findings

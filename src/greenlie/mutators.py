"""Diff-scoped surgical mutators for Python (AST) and JS/TS/Go/Rust (lexical)."""

from __future__ import annotations

import ast
import re
import warnings
from collections import defaultdict
from pathlib import Path

from greenlie.diff import find_rust_test_lines
from greenlie.models import FileDiff, Language, Mutant

_LOG_LINE_RE = re.compile(
    r"\b(?:console\.(?:log|warn|error|debug|info)|fmt\.Print\w*|log\.Print\w*|println!|eprintln!|dbg!|tracing::(?:info|debug|warn|trace)!)\s*\("
)
_SKIP_PREFIX_RE = re.compile(
    r"^\s*(?:import\b|export\s+type\b|type\s+\w+\s*=|package\b|use\b|extern\s+crate\b)"
)
_PY_LOG_FUNCS = frozenset(
    {"print", "debug", "info", "warning", "warn", "error", "exception", "critical"}
)


def _line_starts(source_bytes: bytes) -> list[int]:
    starts = [0]
    idx = 0
    while True:
        pos = source_bytes.find(b"\n", idx)
        if pos == -1:
            break
        starts.append(pos + 1)
        idx = pos + 1
    return starts


def _byte_offset(starts: list[int], lineno: int, col_offset: int) -> int:
    return starts[lineno - 1] + col_offset


def _replace_byte_span(source_bytes: bytes, start: int, end: int, replacement: str) -> str:
    new_bytes = source_bytes[:start] + replacement.encode("utf-8") + source_bytes[end:]
    return new_bytes.decode("utf-8")


def _collect_py_skip_nodes(tree: ast.AST) -> set[int]:
    """Collect node ids inside docstrings, annotations, imports, and logging/print calls."""
    skip_ids: set[int] = set()

    def mark_subtree(node: ast.AST | None) -> None:
        if node is None:
            return
        for sub in ast.walk(node):
            skip_ids.add(id(sub))

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mark_subtree(node)
        elif isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                val = node.body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    mark_subtree(node.body[0])
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                mark_subtree(node.returns)
                for arg in (
                    list(node.args.posonlyargs)
                    + list(node.args.args)
                    + list(node.args.kwonlyargs)
                    + ([node.args.vararg] if node.args.vararg else [])
                    + ([node.args.kwarg] if node.args.kwarg else [])
                ):
                    mark_subtree(arg.annotation)
        elif isinstance(node, ast.AnnAssign):
            mark_subtree(node.annotation)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "print":
                mark_subtree(node)
            elif isinstance(func, ast.Attribute) and func.attr in _PY_LOG_FUNCS:
                # Skip logger.info(...) / logging.warning(...) / warnings.warn(...)
                if isinstance(func.value, ast.Name) and (
                    "log" in func.value.id.lower() or func.value.id in {"warnings", "sys"}
                ):
                    mark_subtree(node)
    return skip_ids


def _is_main_guard(node: ast.If) -> bool:
    test = node.test
    if (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id == "__name__"
    ):
        return True
    return False


def _safe_ast_parse(source: str) -> ast.Module | None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        try:
            return ast.parse(source)
        except SyntaxError:
            return None


def generate_python_mutants(
    path: str,
    source: str,
    target_lines: frozenset[int],
) -> list[Mutant]:
    """Generate syntax-verified AST surgical mutants restricted to target_lines."""
    if not target_lines:
        return []
    tree = _safe_ast_parse(source)
    if tree is None:
        return []

    source_bytes = source.encode("utf-8")
    starts = _line_starts(source_bytes)
    lines = source.splitlines()
    skip_ids = _collect_py_skip_nodes(tree)

    # Track parent map so constant off-by-one only fires in meaningful expression contexts
    parent_map: dict[int, ast.AST] = {}
    for p in ast.walk(tree):
        for child in ast.iter_child_nodes(p):
            parent_map[id(child)] = p

    mutants: list[Mutant] = []
    seen_sources: set[str] = set()
    counter = 0

    def emit(
        node: ast.AST,
        start_b: int,
        end_b: int,
        replacement: str,
        operator: str,
        priority: int,
        description: str,
    ) -> None:
        nonlocal counter
        mutated_src = _replace_byte_span(source_bytes, start_b, end_b, replacement)
        if mutated_src == source or mutated_src in seen_sources:
            return
        if _safe_ast_parse(mutated_src) is None:
            return
        lineno = getattr(node, "lineno", 1)
        col = getattr(node, "col_offset", 0)
        mut_lines = mutated_src.splitlines()
        orig_line = lines[lineno - 1].strip() if 1 <= lineno <= len(lines) else ""
        mut_line = mut_lines[lineno - 1].strip() if 1 <= lineno <= len(mut_lines) else ""
        if orig_line == mut_line:
            return
        seen_sources.add(mutated_src)
        counter += 1
        mutants.append(
            Mutant(
                id=f"{Path(path).stem}:{lineno}:{operator}:{counter}",
                path=path,
                language=Language.PYTHON,
                line=lineno,
                col=col,
                operator=operator,
                priority=priority,
                original_line=orig_line,
                mutated_line=mut_line,
                mutated_source=mutated_src,
                description=description,
            )
        )

    cmp_swaps: dict[type[ast.cmpop], tuple[str, str, str, int]] = {
        ast.Lt: ("<", "<=", "boundary_flip", 10),
        ast.LtE: ("<=", "<", "boundary_flip", 10),
        ast.Gt: (">", ">=", "boundary_flip", 10),
        ast.GtE: (">=", ">", "boundary_flip", 10),
        ast.Eq: ("==", "!=", "equality_flip", 10),
        ast.NotEq: ("!=", "==", "equality_flip", 10),
        ast.Is: ("is", "is not", "equality_flip", 9),
        ast.IsNot: ("is not", "is", "equality_flip", 9),
        ast.In: ("in", "not in", "equality_flip", 9),
        ast.NotIn: ("not in", "in", "equality_flip", 9),
    }

    bin_swaps: dict[type[ast.operator], tuple[str, str]] = {
        ast.Add: ("+", "-"),
        ast.Sub: ("-", "+"),
        ast.Mult: ("*", "/"),
        ast.FloorDiv: ("//", "/"),
        ast.Div: ("/", "*"),
    }

    for node in ast.walk(tree):
        if id(node) in skip_ids:
            continue
        lineno = getattr(node, "lineno", None)
        end_lineno = getattr(node, "end_lineno", None)
        col = getattr(node, "col_offset", None)
        end_col = getattr(node, "end_col_offset", None)
        if lineno is None or end_lineno is None or col is None or end_col is None:
            continue
        if lineno not in target_lines:
            continue

        # 1. Comparisons (single op)
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
            op_type = type(node.ops[0])
            if op_type in cmp_swaps:
                old_tok, new_tok, op_name, prio = cmp_swaps[op_type]
                left_end = _byte_offset(starts, node.left.end_lineno, node.left.end_col_offset)
                right_start = _byte_offset(
                    starts, node.comparators[0].lineno, node.comparators[0].col_offset
                )
                between = source_bytes[left_end:right_start].decode("utf-8")
                pos = between.find(old_tok)
                if pos != -1:
                    replaced_between = between[:pos] + new_tok + between[pos + len(old_tok) :]
                    emit(
                        node,
                        left_end,
                        right_start,
                        replaced_between,
                        op_name,
                        prio,
                        f"Mutated `{old_tok}` to `{new_tok}`",
                    )

        # 2. BoolOp (and <-> or)
        elif isinstance(node, ast.BoolOp) and len(node.values) >= 2:
            old_tok = "and" if isinstance(node.op, ast.And) else "or"
            new_tok = "or" if old_tok == "and" else "and"
            v0, v1 = node.values[0], node.values[1]
            left_end = _byte_offset(starts, v0.end_lineno, v0.end_col_offset)
            right_start = _byte_offset(starts, v1.lineno, v1.col_offset)
            between = source_bytes[left_end:right_start].decode("utf-8")
            m = re.search(rf"\b{old_tok}\b", between)
            if m:
                replaced = between[: m.start()] + new_tok + between[m.end() :]
                emit(
                    node,
                    left_end,
                    right_start,
                    replaced,
                    "bool_op_swap",
                    9,
                    f"Swapped boolean operator `{old_tok}` to `{new_tok}`",
                )

        # 3. If condition negation
        elif isinstance(node, ast.If) and not _is_main_guard(node):
            t = node.test
            if t.lineno == t.end_lineno:
                s_b = _byte_offset(starts, t.lineno, t.col_offset)
                e_b = _byte_offset(starts, t.end_lineno, t.end_col_offset)
                expr_txt = source_bytes[s_b:e_b].decode("utf-8")
                emit(
                    t,
                    s_b,
                    e_b,
                    f"not ({expr_txt})",
                    "condition_negate",
                    9,
                    "Negated `if` branch condition",
                )

        # 4. Return non-None -> return None
        elif isinstance(node, ast.Return) and node.value is not None:
            val = node.value
            if not (isinstance(val, ast.Constant) and val.value is None):
                s_b = _byte_offset(starts, val.lineno, val.col_offset)
                e_b = _byte_offset(starts, val.end_lineno, val.end_col_offset)
                emit(
                    node,
                    s_b,
                    e_b,
                    "None",
                    "return_none",
                    9,
                    "Replaced return value with `None`",
                )

        # 5. Arithmetic BinOp
        elif isinstance(node, ast.BinOp) and type(node.op) in bin_swaps:
            # Skip string concatenation `"a" + b`
            if isinstance(node.op, ast.Add) and (
                (isinstance(node.left, ast.Constant) and isinstance(node.left.value, str))
                or (isinstance(node.right, ast.Constant) and isinstance(node.right.value, str))
            ):
                continue
            old_tok, new_tok = bin_swaps[type(node.op)]
            left_end = _byte_offset(starts, node.left.end_lineno, node.left.end_col_offset)
            right_start = _byte_offset(starts, node.right.lineno, node.right.col_offset)
            between = source_bytes[left_end:right_start].decode("utf-8")
            pos = between.find(old_tok)
            if pos != -1:
                replaced = between[:pos] + new_tok + between[pos + len(old_tok) :]
                emit(
                    node,
                    left_end,
                    right_start,
                    replaced,
                    "arith_flip",
                    8,
                    f"Mutated arithmetic `{old_tok}` to `{new_tok}`",
                )

        # 6. Clamp bypass: min(a, b) / max(a, b) -> a (and b)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"min", "max"}
            and len(node.args) == 2
            and not node.keywords
        ):
            call_s = _byte_offset(starts, node.lineno, node.col_offset)
            call_e = _byte_offset(starts, node.end_lineno, node.end_col_offset)
            arg1 = node.args[1]
            a1_s = _byte_offset(starts, arg1.lineno, arg1.col_offset)
            a1_e = _byte_offset(starts, arg1.end_lineno, arg1.end_col_offset)
            arg1_txt = source_bytes[a1_s:a1_e].decode("utf-8")
            emit(
                node,
                call_s,
                call_e,
                arg1_txt,
                "clamp_bypass",
                8,
                f"Bypassed `{node.func.id}(...)` bound guard",
            )

        # 7. UnaryOp (`not x` -> `x`, `-x` -> `x`)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
            u_s = _byte_offset(starts, node.lineno, node.col_offset)
            u_e = _byte_offset(starts, node.end_lineno, node.end_col_offset)
            o_s = _byte_offset(starts, node.operand.lineno, node.operand.col_offset)
            o_e = _byte_offset(starts, node.operand.end_lineno, node.operand.end_col_offset)
            op_txt = source_bytes[o_s:o_e].decode("utf-8")
            label = "not" if isinstance(node.op, ast.Not) else "-"
            emit(
                node,
                u_s,
                u_e,
                op_txt,
                "unary_drop",
                7,
                f"Removed unary `{label}` operator",
            )

        # 8. Constants (True/False flip, integer 0/1 off-by-one in expression contexts)
        elif isinstance(node, ast.Constant):
            s_b = _byte_offset(starts, node.lineno, node.col_offset)
            e_b = _byte_offset(starts, node.end_lineno, node.end_col_offset)
            if isinstance(node.value, bool):
                new_val = "False" if node.value else "True"
                emit(
                    node,
                    s_b,
                    e_b,
                    new_val,
                    "bool_literal_flip",
                    8,
                    f"Flipped boolean literal `{node.value}` to `{new_val}`",
                )
            elif isinstance(node.value, int) and not isinstance(node.value, bool):
                parent = parent_map.get(id(node))
                if isinstance(parent, (ast.Compare, ast.BinOp, ast.Return, ast.Subscript)):
                    if node.value == 0:
                        emit(
                            node, s_b, e_b, "1", "const_off_by_one", 6, "Mutated integer `0` to `1`"
                        )
                    elif node.value == 1:
                        emit(
                            node, s_b, e_b, "0", "const_off_by_one", 6, "Mutated integer `1` to `0`"
                        )

    return mutants


def _code_mask(source: str, language: Language) -> list[bool]:
    """Return per-character boolean mask: True for real code, False inside comments/strings."""
    n = len(source)
    mask = [True] * n
    i = 0
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        # Line comment //
        if ch == "/" and nxt == "/":
            while i < n and source[i] != "\n":
                mask[i] = False
                i += 1
            continue

        # Block comment /* ... */ (supports Rust nesting)
        if ch == "/" and nxt == "*":
            depth = 1
            mask[i] = False
            mask[i + 1] = False
            i += 2
            while i < n and depth > 0:
                if (
                    language == Language.RUST
                    and source[i] == "/"
                    and i + 1 < n
                    and source[i + 1] == "*"
                ):
                    depth += 1
                    mask[i] = False
                    mask[i + 1] = False
                    i += 2
                    continue
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    depth -= 1
                    mask[i] = False
                    mask[i + 1] = False
                    i += 2
                    continue
                mask[i] = False
                i += 1
            continue

        # Rust raw string r#"..."# or r"..."
        if (
            language == Language.RUST
            and ch == "r"
            and (i == 0 or not (source[i - 1].isalnum() or source[i - 1] == "_"))
        ):
            j = i + 1
            hashes = 0
            while j < n and source[j] == "#":
                hashes += 1
                j += 1
            if j < n and source[j] == '"':
                for k in range(i, j + 1):
                    mask[k] = False
                i = j + 1
                closing = '"' + ("#" * hashes)
                end_pos = source.find(closing, i)
                if end_pos == -1:
                    end_pos = n
                else:
                    end_pos += len(closing)
                for k in range(i, end_pos):
                    mask[k] = False
                i = end_pos
                continue

        # Double-quoted string
        if ch == '"':
            mask[i] = False
            i += 1
            while i < n:
                mask[i] = False
                if source[i] == "\\" and i + 1 < n:
                    mask[i + 1] = False
                    i += 2
                    continue
                if source[i] == '"':
                    i += 1
                    break
                i += 1
            continue

        # Backtick template/raw string (JS/TS/Go)
        if ch == "`" and language in (Language.JAVASCRIPT, Language.TYPESCRIPT, Language.GO):
            mask[i] = False
            i += 1
            while i < n:
                mask[i] = False
                if language != Language.GO and source[i] == "\\" and i + 1 < n:
                    mask[i + 1] = False
                    i += 2
                    continue
                if source[i] == "`":
                    i += 1
                    break
                i += 1
            continue

        # Single-quoted string/char literal (skip Rust lifetimes like 'a / 'static)
        if ch == "'":
            if language == Language.RUST:
                # Only treat as char literal if closed shortly ('x' or '\n')
                if i + 2 < n and source[i + 1] != "\\" and source[i + 2] == "'":
                    mask[i] = mask[i + 1] = mask[i + 2] = False
                    i += 3
                    continue
                if i + 3 < n and source[i + 1] == "\\" and source[i + 3] == "'":
                    mask[i] = mask[i + 1] = mask[i + 2] = mask[i + 3] = False
                    i += 4
                    continue
                i += 1
                continue
            mask[i] = False
            i += 1
            while i < n:
                mask[i] = False
                if source[i] == "\\" and i + 1 < n:
                    mask[i + 1] = False
                    i += 2
                    continue
                if source[i] == "'":
                    i += 1
                    break
                i += 1
            continue

        i += 1
    return mask


def generate_token_mutants(
    path: str,
    source: str,
    language: Language,
    target_lines: frozenset[int],
) -> list[Mutant]:
    """Generate comment/string-safe token mutants for JS/TS, Go, and Rust."""
    if not target_lines:
        return []
    effective_targets = set(target_lines)
    if language == Language.RUST:
        effective_targets -= find_rust_test_lines(source)
    if not effective_targets:
        return []

    mask = _code_mask(source, language)
    raw_lines = source.splitlines(keepends=True)
    mutants: list[Mutant] = []
    seen: set[str] = set()
    counter = 0

    # Ordered token rules: (regex, replacement, operator, priority, description)
    rules: list[tuple[re.Pattern[str], str, str, int, str]] = [
        (re.compile(r"<="), "<", "boundary_flip", 10, "Mutated `<=` to `<`"),
        (re.compile(r">="), ">", "boundary_flip", 10, "Mutated `>=` to `>`"),
        (re.compile(r"(?<![<=!\-])<(?![<=])"), "<=", "boundary_flip", 9, "Mutated `<` to `<=`"),
        (re.compile(r"(?<![>=!\-])>(?![>=])"), ">=", "boundary_flip", 9, "Mutated `>` to `>=`"),
        (re.compile(r"==="), "!==", "equality_flip", 10, "Mutated `===` to `!==`"),
        (re.compile(r"!=="), "===", "equality_flip", 10, "Mutated `!==` to `===`"),
        (re.compile(r"(?<![=!])==(?!=)"), "!=", "equality_flip", 10, "Mutated `==` to `!=`"),
        (re.compile(r"!=(?!=)"), "==", "equality_flip", 10, "Mutated `!=` to `==`"),
        (re.compile(r"&&"), "||", "bool_op_swap", 8, "Swapped `&&` to `||`"),
        (re.compile(r"\|\|"), "&&", "bool_op_swap", 8, "Swapped `||` to `&&`"),
        (re.compile(r"\btrue\b"), "false", "bool_literal_flip", 8, "Flipped `true` to `false`"),
        (re.compile(r"\bfalse\b"), "true", "bool_literal_flip", 8, "Flipped `false` to `true`"),
        (re.compile(r" \+ "), " - ", "arith_flip", 6, "Mutated `+` to `-`"),
        (re.compile(r" - "), " + ", "arith_flip", 6, "Mutated `-` to `+`"),
    ]

    offset = 0
    for lineno, raw_line in enumerate(raw_lines, start=1):
        line_start = offset
        offset += len(raw_line)
        if lineno not in effective_targets:
            continue
        stripped = raw_line.strip()
        if not stripped or _SKIP_PREFIX_RE.match(raw_line) or _LOG_LINE_RE.search(raw_line):
            continue

        for pattern, repl, op_name, prio, desc in rules:
            # Skip ===/!== rules for Go/Rust
            if (
                op_name == "equality_flip"
                and "===" in (pattern.pattern + repl)
                and language in (Language.GO, Language.RUST)
            ):
                continue
            for m in pattern.finditer(raw_line):
                abs_s = line_start + m.start()
                abs_e = line_start + m.end()
                if not all(mask[k] for k in range(abs_s, abs_e)):
                    continue
                # Avoid mutating `<T>` / `Vec<i32>` generic brackets when pattern is bare `<` or `>`
                if pattern.pattern.endswith("(?![<=])") or pattern.pattern.endswith("(?![>=])"):
                    before_ch = raw_line[m.start() - 1] if m.start() > 0 else " "
                    after_ch = raw_line[m.end()] if m.end() < len(raw_line) else " "
                    if not (before_ch.isspace() and after_ch.isspace()):
                        continue
                mutated_src = source[:abs_s] + repl + source[abs_e:]
                if mutated_src in seen:
                    continue
                seen.add(mutated_src)
                mut_line = (raw_line[: m.start()] + repl + raw_line[m.end() :]).strip()
                counter += 1
                mutants.append(
                    Mutant(
                        id=f"{Path(path).stem}:{lineno}:{op_name}:{counter}",
                        path=path,
                        language=language,
                        line=lineno,
                        col=m.start(),
                        operator=op_name,
                        priority=prio,
                        original_line=stripped,
                        mutated_line=mut_line,
                        mutated_source=mutated_src,
                        description=desc,
                    )
                )

    return mutants


def _select_diverse_mutants(candidates: list[Mutant], max_mutants: int) -> list[Mutant]:
    """Select up to max_mutants using priority-ordered round-robin across (path, line)."""
    if len(candidates) <= max_mutants:
        return sorted(candidates, key=lambda m: (-m.priority, m.path, m.line, m.operator, m.id))

    by_loc: dict[tuple[str, int], list[Mutant]] = defaultdict(list)
    for m in candidates:
        by_loc[(m.path, m.line)].append(m)
    for bucket in by_loc.values():
        bucket.sort(key=lambda m: (-m.priority, m.operator, m.id))

    # Order files round-robin, and within each file by highest-priority line first
    by_file: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for loc in by_loc:
        by_file[loc[0]].append(loc)
    for locs in by_file.values():
        locs.sort(key=lambda loc: (-by_loc[loc][0].priority, loc[1]))

    file_keys = sorted(by_file.keys())
    selected: list[Mutant] = []
    round_idx = 0
    while len(selected) < max_mutants:
        progressed = False
        for fk in file_keys:
            locs = by_file[fk]
            if round_idx < len(locs):
                loc = locs[round_idx]
                if by_loc[loc]:
                    selected.append(by_loc[loc].pop(0))
                    progressed = True
                    if len(selected) >= max_mutants:
                        break
        if not progressed:
            # Drain remaining mutants by global priority
            rem = [m for bucket in by_loc.values() for m in bucket]
            rem.sort(key=lambda m: (-m.priority, m.path, m.line, m.operator, m.id))
            selected.extend(rem[: max_mutants - len(selected)])
            break
        round_idx += 1

    return selected


def generate_mutants(
    repo_root: Path,
    diffs: list[FileDiff],
    *,
    max_mutants: int = 30,
) -> tuple[list[Mutant], int]:
    """Generate prioritized diff-scoped mutants across all changed production files."""
    all_candidates: list[Mutant] = []
    for fd in diffs:
        if fd.is_test or fd.language == Language.OTHER or not fd.added_lines:
            continue
        full = repo_root / fd.path
        if not full.is_file():
            continue
        try:
            source = full.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        if fd.language == Language.PYTHON:
            all_candidates.extend(generate_python_mutants(fd.path, source, fd.added_lines))
        else:
            all_candidates.extend(
                generate_token_mutants(fd.path, source, fd.language, fd.added_lines)
            )

    total = len(all_candidates)
    selected = _select_diverse_mutants(all_candidates, max_mutants)
    return (selected, total)

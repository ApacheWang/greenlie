"""Canonical closed-loop Agent Skill template and multi-client installer."""

from __future__ import annotations

from pathlib import Path

SKILL_CONTENT = """---
name: greenlie
description: Verify that AI-written tests actually catch real bugs before claiming tests pass. Runs diff-scoped shadow-sandbox mutations and static test-slop checks via `greenlie check --format agent`.
---

# greenlie — Truth Loop for Coding Agents

NEVER claim "all tests pass" after writing or editing tests until `greenlie` proves those tests actually fail when your production diff is broken.

## Mandatory 3-Step Truth Loop

1. **Run the diff-scoped audit (zero risk to working tree):**
   ```bash
   greenlie check --format agent
   ```
   (If the project uses a custom test command, pass `--cmd "<command>"`.)

2. **Fix every exposed Green Lie & Static Test-Slop item:**
   - For each `SURVIVING_GREEN_LIE` (`file:line`: `original` -> `mutated` still passed):
     - Add a concrete behavioral or boundary test assertion that **FAILS** on `mutated` and **PASSES** on `original`.
     - NEVER weaken production code, delete lines, or skip checks to silence `greenlie`.
   - For each `GL-SLOP-*` finding:
     - Replace assertion-free smoke tests (`GL-SLOP-001`), tautological/presence-only assertions (`GL-SLOP-002`), self-confirming SUT mocks (`GL-SLOP-003`), or silent `except: pass` blocks (`GL-SLOP-004`) with real assertions against real production code.

3. **Re-run until verified 100%:**
   ```bash
   greenlie check --format agent
   ```
   Only report completion once exit code is `0` (`TRUTH_SCORE=100.0%`, `GREEN_LIES=0`).
"""

_CURSOR_HEADER = """---
description: Verify that newly written or updated tests catch diff-scoped mutations via greenlie before claiming tests pass.
globs: "**/*"
alwaysApply: false
---

"""


def _target_paths(
    target: str,
    *,
    project: bool,
    home_dir: Path,
    cwd: Path,
) -> list[tuple[str, Path]]:
    if project:
        if target in ("auto", "all"):
            return [
                ("antigravity", cwd / ".agents" / "skills" / "greenlie" / "SKILL.md"),
                ("claude", cwd / ".claude" / "skills" / "greenlie" / "SKILL.md"),
            ]
        mapping_proj = {
            "claude": cwd / ".claude" / "skills" / "greenlie" / "SKILL.md",
            "codex": cwd / ".codex" / "skills" / "greenlie" / "SKILL.md",
            "cursor": cwd / ".cursor" / "rules" / "greenlie.mdc",
            "opencode": cwd / ".opencode" / "skills" / "greenlie" / "SKILL.md",
            "antigravity": cwd / ".agents" / "skills" / "greenlie" / "SKILL.md",
        }
        if target not in mapping_proj:
            raise ValueError(f"Unknown target: {target}")
        return [(target, mapping_proj[target])]

    mapping = {
        "claude": home_dir / ".claude" / "skills" / "greenlie" / "SKILL.md",
        "codex": home_dir / ".codex" / "skills" / "greenlie" / "SKILL.md",
        "cursor": home_dir / ".cursor" / "rules" / "greenlie.mdc",
        "opencode": home_dir / ".config" / "opencode" / "skills" / "greenlie" / "SKILL.md",
        "antigravity": home_dir / ".agents" / "skills" / "greenlie" / "SKILL.md",
    }
    if target == "all":
        return list(mapping.items())
    if target == "auto":
        detected: list[tuple[str, Path]] = []
        roots = {
            "claude": home_dir / ".claude",
            "codex": home_dir / ".codex",
            "cursor": home_dir / ".cursor",
            "opencode": home_dir / ".config" / "opencode",
            "antigravity": home_dir / ".agents",
        }
        for name, root in roots.items():
            if root.exists():
                detected.append((name, mapping[name]))
        if not detected:
            detected.append(("claude", mapping["claude"]))
        return detected
    if target not in mapping:
        raise ValueError(f"Unknown target: {target}")
    return [(target, mapping[target])]


def _content_for_target(name: str) -> str:
    if name == "cursor":
        body = SKILL_CONTENT.split("---\n", 2)[-1].lstrip("\n")
        return _CURSOR_HEADER + body
    return SKILL_CONTENT


def install_skill(
    target: str = "auto",
    *,
    project: bool = False,
    home_dir: Path | None = None,
    cwd: Path | None = None,
    dry_run: bool = False,
) -> list[Path]:
    """Install the closed-loop greenlie Agent Skill for one or all supported tools."""
    resolved_home = home_dir if home_dir is not None else Path.home()
    resolved_cwd = cwd if cwd is not None else Path.cwd()
    pairs = _target_paths(target, project=project, home_dir=resolved_home, cwd=resolved_cwd)

    out_paths: list[Path] = []
    for name, dest in pairs:
        out_paths.append(dest)
        if dry_run:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(_content_for_target(name), encoding="utf-8", newline="\n")
    return out_paths

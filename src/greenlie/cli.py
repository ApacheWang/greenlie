"""Zero-dependency CLI entrypoint for greenlie."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from greenlie import __version__
from greenlie.demo import run_demo
from greenlie.engine import BaselineFailureError, run_audit_history, run_check
from greenlie.report import (
    render_agent,
    render_history_html,
    render_history_text,
    render_html,
    render_json,
    render_pr_comment,
    render_text,
)
from greenlie.skill import install_skill

_SUBCOMMANDS = frozenset({"check", "audit-history", "install-skill", "demo", "version"})


def _default_jobs() -> int:
    return max(1, min(4, os.cpu_count() or 2))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="greenlie",
        description="Catch green lies in AI-written tests — diff-scoped shadow-sandbox mutation verifier & static test-slop auditor.",
    )
    sub = parser.add_subparsers(dest="command")

    # check
    p_chk = sub.add_parser("check", help="Audit current diff (or latest commit if clean).")
    p_chk.add_argument("path", nargs="?", default=".", help="Repository path (default: .)")
    p_chk.add_argument("--staged", action="store_true", help="Audit staged diff only.")
    p_chk.add_argument("--base", default=None, help="Audit git diff <base>...HEAD.")
    p_chk.add_argument("--commit", default=None, help="Audit a single commit SHA.")
    p_chk.add_argument("--files", default=None, help="Comma-separated file paths to audit.")
    p_chk.add_argument("--cmd", default=None, help="Explicit test command override.")
    p_chk.add_argument(
        "--static-only", action="store_true", help="Static Test-Slop scan only (<1s)."
    )
    p_chk.add_argument(
        "--max-mutants", type=int, default=30, help="Max mutants to execute (default: 30)."
    )
    p_chk.add_argument(
        "-j", "--jobs", type=int, default=_default_jobs(), help="Parallel shadow sandboxes."
    )
    p_chk.add_argument("--timeout", type=float, default=None, help="Per-mutant timeout in seconds.")
    p_chk.add_argument(
        "--min-score",
        type=float,
        default=100.0,
        help="Minimum Truth Score %% to pass (default: 100).",
    )
    p_chk.add_argument(
        "--format",
        choices=("text", "json", "agent", "pr-comment", "html"),
        default="text",
        help="Stdout output format.",
    )
    p_chk.add_argument(
        "--html", default=None, help="Write interactive HTML autopsy report to path."
    )
    p_chk.add_argument("--json", dest="json_out", default=None, help="Write JSON report to path.")
    p_chk.add_argument(
        "--no-slop-fail", action="store_true", help="Do not fail exit code on static slop findings."
    )

    # audit-history
    p_hist = sub.add_parser(
        "audit-history", help="Benchmark the last N source-modifying commits read-only."
    )
    p_hist.add_argument("path", nargs="?", default=".", help="Repository path (default: .)")
    p_hist.add_argument(
        "--last", type=int, default=10, help="Number of commits to audit (default: 10)."
    )
    p_hist.add_argument("--ref", default="HEAD", help="Starting git ref (default: HEAD).")
    p_hist.add_argument(
        "--max-mutants", type=int, default=15, help="Per-commit mutant budget (default: 15)."
    )
    p_hist.add_argument("--cmd", default=None, help="Explicit test command override.")
    p_hist.add_argument(
        "-j", "--jobs", type=int, default=_default_jobs(), help="Parallel workers per commit."
    )
    p_hist.add_argument("--html", default=None, help="Write aggregated HTML benchmark leaderboard.")
    p_hist.add_argument(
        "--json", dest="json_out", default=None, help="Write aggregated JSON benchmark."
    )

    # install-skill
    p_skill = sub.add_parser("install-skill", help="Install closed-loop greenlie Agent Skill.")
    p_skill.add_argument(
        "--target",
        choices=("auto", "claude", "codex", "cursor", "opencode", "antigravity", "all"),
        default="auto",
        help="Agent client target (default: auto).",
    )
    p_skill.add_argument(
        "--project", action="store_true", help="Install into current repo instead of user home."
    )
    p_skill.add_argument(
        "--dry-run", action="store_true", help="Show target paths without writing."
    )

    # demo
    p_demo = sub.add_parser("demo", help="Run a 3-second showcase exposing AI fake-green tests.")
    p_demo.add_argument("--html", default=None, help="Optional HTML autopsy report output path.")
    p_demo.add_argument(
        "--format",
        choices=("text", "json", "agent", "pr-comment", "html"),
        default="text",
        help="Stdout output format.",
    )

    # version
    sub.add_parser("version", help="Print greenlie version.")
    return parser


def _normalize_argv(argv: list[str]) -> list[str]:
    if not argv:
        return ["check"]
    first = argv[0]
    if first in _SUBCOMMANDS or first in ("-h", "--help"):
        return argv
    return ["check", *argv]


def _emit_report(report, fmt: str, html_out: str | None, json_out: str | None) -> None:
    if html_out:
        p = Path(html_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_html(report), encoding="utf-8", newline="\n")
    if json_out:
        p = Path(json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_json(report), encoding="utf-8", newline="\n")

    use_color = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    if fmt == "json":
        sys.stdout.write(render_json(report))
    elif fmt == "agent":
        sys.stdout.write(render_agent(report))
    elif fmt == "pr-comment":
        sys.stdout.write(render_pr_comment(report))
    elif fmt == "html":
        sys.stdout.write(render_html(report))
    else:
        sys.stdout.write(render_text(report, color=use_color))


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()
    args = parser.parse_args(_normalize_argv(raw_argv))

    if args.command == "version":
        sys.stdout.write(f"greenlie {__version__}\n")
        return 0

    if args.command == "install-skill":
        paths = install_skill(args.target, project=args.project, dry_run=args.dry_run)
        prefix = "[dry-run] Would install" if args.dry_run else "Installed"
        for p in paths:
            sys.stdout.write(f"{prefix} greenlie skill -> {p}\n")
        return 0

    if args.command == "demo":
        html_path = Path(args.html) if args.html else None
        report = run_demo(html_out=html_path)
        _emit_report(report, args.format, None, None)
        if html_path:
            sys.stdout.write(f"HTML autopsy saved -> {html_path}\n")
        return 1 if (report.survived_count > 0 or report.high_slop_count > 0) else 0

    if args.command == "audit-history":
        try:
            hist = run_audit_history(
                Path(args.path),
                last=args.last,
                ref=args.ref,
                max_mutants=args.max_mutants,
                cmd=args.cmd,
                jobs=args.jobs,
            )
        except Exception as exc:
            sys.stderr.write(f"greenlie error: {exc}\n")
            return 2

        if args.html:
            p = Path(args.html)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(render_history_html(hist), encoding="utf-8", newline="\n")
        if args.json_out:
            p = Path(args.json_out)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(render_json(hist), encoding="utf-8", newline="\n")
        sys.stdout.write(render_history_text(hist))
        return 0

    # check
    file_list = [f.strip() for f in args.files.split(",") if f.strip()] if args.files else None
    try:
        report = run_check(
            Path(args.path),
            staged=args.staged,
            base=args.base,
            commit=args.commit,
            files=file_list,
            cmd=args.cmd,
            static_only=args.static_only,
            max_mutants=args.max_mutants,
            jobs=args.jobs,
            timeout=args.timeout,
        )
    except BaselineFailureError as exc:
        sys.stderr.write(f"greenlie baseline error: {exc}\n")
        return 2
    except Exception as exc:
        sys.stderr.write(f"greenlie error: {exc}\n")
        return 2

    _emit_report(report, args.format, args.html, args.json_out)

    score_failed = report.evaluable_count > 0 and report.truth_score < args.min_score
    slop_failed = (not args.no_slop_fail) and report.high_slop_count > 0
    return 1 if (score_failed or slop_failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from greenlie.cli import main


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return res.stdout


def test_cli_version_and_demo_with_html_output(tmp_path: Path, capsys) -> None:
    assert main(["version"]) == 0
    assert "greenlie" in capsys.readouterr().out

    html_file = tmp_path / "autopsy.html"
    rc = main(["demo", "--html", str(html_file)])
    # Demo intentionally demonstrates surviving Green Lies -> returns 1
    assert rc == 1
    out = capsys.readouterr().out
    assert "GREEN LIE" in out.upper()
    assert html_file.is_file()
    assert html_file.stat().st_size < 80 * 1024


def test_cli_bare_invocation_defaults_to_check_and_exit_codes(tmp_path: Path, capsys) -> None:
    repo = tmp_path / "sample"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    _git(repo, "config", "core.autocrlf", "false")
    (repo / "calc.py").write_text(
        "def is_adult(age: int) -> bool:\n    return age >= 18\n",
        encoding="utf-8",
    )
    (repo / "test_calc.py").write_text(
        "from calc import is_adult\n\ndef test_adult():\n    assert is_adult(18) is True\n    assert is_adult(17) is False\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: exact boundary test")

    cmd = f'"{sys.executable}" -m pytest -x -q'
    # Bare invocation without "check" subcommand!
    rc = main([str(repo), "--cmd", cmd, "--format", "json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["truth_score"] == 100.0
    assert payload["summary"]["green_lies"] == 0

    # Baseline failure returns exit code 2 when production lines are audited
    (repo / "test_calc.py").write_text("def test_boom():\n    assert False\n", encoding="utf-8")
    rc2 = main(["check", str(repo), "--files", "calc.py", "--cmd", cmd])
    assert rc2 == 2

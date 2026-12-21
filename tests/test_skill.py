from __future__ import annotations

from pathlib import Path

from greenlie.skill import SKILL_CONTENT, install_skill


def test_install_skill_targets_and_dry_run(tmp_path: Path) -> None:
    home = tmp_path / "home"
    cwd = tmp_path / "proj"
    home.mkdir()
    cwd.mkdir()

    # Dry run writes nothing
    planned = install_skill("claude", home_dir=home, cwd=cwd, dry_run=True)
    assert len(planned) == 1
    assert not planned[0].exists()

    # Install all targets
    written = install_skill("all", home_dir=home, cwd=cwd, dry_run=False)
    assert len(written) == 5
    for p in written:
        assert p.is_file()
        content = p.read_text(encoding="utf-8")
        assert "greenlie check --format agent" in content
    cursor_files = [p for p in written if p.suffix == ".mdc"]
    assert len(cursor_files) == 1
    assert "alwaysApply:" in cursor_files[0].read_text(encoding="utf-8")

    # Auto home detection installs into detected agent config dirs
    auto_home = tmp_path / "auto_home"
    (auto_home / ".codex").mkdir(parents=True)
    auto_written = install_skill("auto", project=False, home_dir=auto_home, cwd=cwd, dry_run=False)
    assert any(".codex" in str(p) for p in auto_written)
    assert not any(".cursor" in str(p) for p in auto_written)

    # Project install
    proj_written = install_skill("auto", project=True, home_dir=home, cwd=cwd, dry_run=False)
    assert any(".agents" in str(p) for p in proj_written)
    assert all(p.exists() for p in proj_written)


def test_root_skill_md_stays_in_sync() -> None:
    root_skill = Path(__file__).resolve().parents[1] / "SKILL.md"
    assert root_skill.is_file()
    assert root_skill.read_text(encoding="utf-8").strip() == SKILL_CONTENT.strip()

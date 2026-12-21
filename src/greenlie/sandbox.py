"""Zero-pollution shadow workspace manager with safe Windows/Unix link teardown."""

from __future__ import annotations

import atexit
import io
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
from pathlib import Path

_SKIP_COPY_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "target",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        ".next",
        ".nuxt",
        "dist",
        "build",
    }
)

_LINKABLE_DEP_DIRS = ("node_modules", "target", ".venv", "venv")

_ACTIVE_SANDBOXES: set[Path] = set()


def _is_link_or_junction(path: Path) -> bool:
    """Detect POSIX symlinks AND Windows Directory Junctions (Python 3.10+ safe)."""
    try:
        if os.path.islink(path):
            return True
        st = os.lstat(path)
        if os.name == "nt":
            reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            attrs = getattr(st, "st_file_attributes", 0)
            if bool(attrs & reparse):
                return True
        return stat.S_ISLNK(st.st_mode)
    except OSError:
        return False


def _unlink_reparse(path: Path) -> None:
    """Remove a symlink or Windows directory junction without touching its target."""
    if os.name == "nt":
        try:
            os.rmdir(path)
            return
        except OSError:
            pass
    try:
        os.unlink(path)
    except OSError:
        try:
            os.rmdir(path)
        except OSError:
            pass


def safe_remove_tree(root: Path) -> None:
    """Safely delete a sandbox directory without ever traversing linked dependency dirs."""
    if not root.exists() and not _is_link_or_junction(root):
        return
    if _is_link_or_junction(root):
        _unlink_reparse(root)
        return

    for cur_dir, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        cur = Path(cur_dir)
        keep_dirs: list[str] = []
        for d in dirnames:
            dp = cur / d
            if _is_link_or_junction(dp):
                _unlink_reparse(dp)
            else:
                keep_dirs.append(d)
        dirnames[:] = keep_dirs
        for f in filenames:
            fp = cur / f
            if _is_link_or_junction(fp):
                _unlink_reparse(fp)

    shutil.rmtree(root, ignore_errors=True)


def _cleanup_all_at_exit() -> None:
    for sb in list(_ACTIVE_SANDBOXES):
        safe_remove_tree(sb)
        _ACTIVE_SANDBOXES.discard(sb)


atexit.register(_cleanup_all_at_exit)


def _link_dir(src: Path, dst: Path) -> bool:
    """Create a directory symlink (POSIX) or admin-free Directory Junction (Windows)."""
    if dst.exists() or _is_link_or_junction(dst):
        return True
    if os.name == "nt":
        res = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(dst), str(src)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return res.returncode == 0
    try:
        os.symlink(src, dst, target_is_directory=True)
        return True
    except OSError:
        return False


def _copy_source_tree(src_root: Path, dst_root: Path) -> None:
    """Copy lightweight repository files into dst_root, excluding VCS and heavy caches."""
    for cur_dir, dirnames, filenames in os.walk(src_root, topdown=True, followlinks=False):
        cur = Path(cur_dir)
        rel = cur.relative_to(src_root)
        target_dir = dst_root / rel
        target_dir.mkdir(parents=True, exist_ok=True)

        # Prune heavy/VCS directories and symlinks/junctions
        kept: list[str] = []
        for d in dirnames:
            if d in _SKIP_COPY_DIRS or d.endswith(".egg-info"):
                continue
            if _is_link_or_junction(cur / d):
                continue
            kept.append(d)
        dirnames[:] = kept

        for f in filenames:
            if f.endswith((".pyc", ".pyo")):
                continue
            src_file = cur / f
            if _is_link_or_junction(src_file):
                continue
            dst_file = target_dir / f
            try:
                shutil.copy2(src_file, dst_file)
            except OSError:
                continue


def _extract_commit_archive(repo_root: Path, commit_sha: str, dst_root: Path) -> None:
    """Materialize a historical git commit read-only via `git archive`."""
    res = subprocess.run(
        ["git", "archive", "--format=tar", commit_sha],
        cwd=repo_root,
        capture_output=True,
    )
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git archive failed for {commit_sha}: {err}")

    dst_resolved = dst_root.resolve()
    with tarfile.open(fileobj=io.BytesIO(res.stdout), mode="r:") as tf:
        for member in tf.getmembers():
            if not member.name or member.name.startswith(("/", "\\")):
                continue
            target = (dst_root / member.name).resolve()
            if not str(target).startswith(str(dst_resolved)):
                continue
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is not None:
                    target.write_bytes(extracted.read())


class ShadowSandbox:
    """Disposable isolated copy of a repository with read-only source guarantees."""

    def __init__(self, root: Path, env_overrides: dict[str, str]) -> None:
        self.root = root
        self.env_overrides = env_overrides
        self._closed = False

    def cleanup(self) -> None:
        if self._closed:
            return
        self._closed = True
        safe_remove_tree(self.root)
        _ACTIVE_SANDBOXES.discard(self.root)

    def __enter__(self) -> ShadowSandbox:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.cleanup()


def create_shadow_sandbox(
    repo_root: Path,
    *,
    commit_sha: str | None = None,
    link_target_dir: bool = True,
) -> ShadowSandbox:
    """Create a disposable shadow workspace for zero-pollution mutation execution."""
    repo_root = repo_root.resolve()
    sb_root = Path(tempfile.mkdtemp(prefix="greenlie-"))
    _ACTIVE_SANDBOXES.add(sb_root)
    env_overrides: dict[str, str] = {}

    try:
        if commit_sha is not None:
            _extract_commit_archive(repo_root, commit_sha, sb_root)
        else:
            _copy_source_tree(repo_root, sb_root)

        # Link heavy dependency directories (or fall back to env vars)
        for dep in _LINKABLE_DEP_DIRS:
            if dep == "target" and not link_target_dir:
                continue
            src_dep = repo_root / dep
            if not src_dep.is_dir():
                continue
            dst_dep = sb_root / dep
            linked = _link_dir(src_dep, dst_dep)
            if not linked:
                if dep == "node_modules":
                    env_overrides["NODE_PATH"] = str(src_dep)
                elif dep == "target":
                    env_overrides["CARGO_TARGET_DIR"] = str(src_dep)
                elif dep in (".venv", "venv"):
                    env_overrides["VIRTUAL_ENV"] = str(src_dep)
    except Exception:
        safe_remove_tree(sb_root)
        _ACTIVE_SANDBOXES.discard(sb_root)
        raise

    return ShadowSandbox(sb_root, env_overrides)

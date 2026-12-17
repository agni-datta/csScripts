"""Helpers that every cs tool shares: previews, external programs and file walks."""

from __future__ import annotations

import difflib
import shutil
import subprocess
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

# Folders that never hold files worth linting or rewriting.
SKIP_DIRS = {
    ".git",
    ".hg",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "target",
    "build",
    "dist",
    ".build",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
}


class ToolError(RuntimeError):
    """A problem the user has to fix, reported without a traceback."""


def require(program: str, hint: str) -> str:
    """Return the path of an external program, or explain how to install it."""
    path = shutil.which(program)
    if path is None:
        raise ToolError(f"{program} is not installed. {hint}")
    return path


def run(
    command: list[str], *, cwd: Path | None = None, capture: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=capture, text=True)


def walk(paths: Iterable[str | Path], suffixes: set[str]) -> Iterator[Path]:
    """Yield files with the given suffixes, descending into folders in order."""
    for raw in paths:
        path = Path(raw)
        if path.is_file():
            if path.suffix.lower() in suffixes:
                yield path
            continue
        if not path.is_dir():
            print(f"warning: {path} does not exist", file=sys.stderr)
            continue
        for child in sorted(path.rglob("*")):
            if any(part in SKIP_DIRS for part in child.relative_to(path).parts[:-1]):
                continue
            if child.is_file() and child.suffix.lower() in suffixes:
                yield child


def rewrite(path: Path, new: str, *, apply: bool) -> bool:
    """Show the change to one file as a diff, and write it only when asked."""
    old = path.read_text(encoding="utf-8")
    if old == new:
        return False
    if apply:
        path.write_text(new, encoding="utf-8")
        print(f"changed {path}")
    else:
        diff = difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"{path} (now)",
            tofile=f"{path} (after)",
        )
        sys.stdout.writelines(diff)
    return True


def finish_preview(changed: int, *, apply: bool) -> int:
    """Close a preview with one line that says how to apply it."""
    if changed and not apply:
        print(
            f"\n{changed} file(s) would change. Run the same command with --yes to write them."
        )
    elif not changed:
        print("Nothing to change.")
    return 0

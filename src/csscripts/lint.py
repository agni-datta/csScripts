"""cs lint: check Python, LaTeX, Markdown and Rust files with one command.

Python goes through black and isort, LaTeX through ChkTeX, Markdown through
PyMarkdown, and Rust through rustfmt and Clippy. black, isort and PyMarkdown
install together with csScripts, so `cs lint` works wherever `cs` does.
ChkTeX comes with TeX Live, and rustfmt and Clippy come with the Rust toolchain;
a missing one is reported and skipped.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .common import run, walk

KINDS = ("python", "latex", "markdown", "rust")
SUFFIXES = {
    "python": {".py", ".pyi"},
    "latex": {".tex"},  # package code (.sty) is not prose, so ChkTeX skips it
    "markdown": {".md"},
    "rust": {".rs"},
}

# ChkTeX warnings that fire on correct, ordinary LaTeX far more often than on
# mistakes: 1 command followed by a space (\LaTeX is), 3 a superscript after
# a closing parenthesis (\right)^n), 8 dash length (page
# ranges in bibliographies), 12 and 13 sentence spacing after abbreviations,
# 24 space before \label, 36 space before a parenthesis, 44 the TeX Live
# regular expressions about table rules. A .chktexrc in the project wins.
CHKTEX_QUIET = ["-n1", "-n3", "-n8", "-n12", "-n13", "-n24", "-n36", "-n44"]

# PyMarkdown rules that clash with how prose is written in Markdown here:
# md013 line length (one paragraph per line is fine), md033 inline HTML and
# md049 emphasis style, which reads the subscripts in $...$ math as emphasis.
MARKDOWN_QUIET = "md013,md033,md049"


@dataclass
class Report:
    issues: int = 0
    skipped: list[str] | None = None

    def skip(self, text: str) -> None:
        self.skipped = (self.skipped or []) + [text]


def _module(name: str) -> list[str] | None:
    """Run a linter from the same environment as cs, so it is always there."""
    try:
        __import__(name)
    except ImportError:
        return None
    return [sys.executable, "-m", name]


def _show(result) -> None:
    for stream in (result.stdout, result.stderr):
        if stream and stream.strip():
            print(stream.rstrip())


def lint_python(files: list[Path], fix: bool, report: Report) -> None:
    black, isort = _module("black"), _module("isort")
    names = [str(f) for f in files]
    if black is None or isort is None:
        report.skip("python (reinstall csScripts to get black and isort)")
        return
    # isort first, so black has the last word on formatting.
    isort_cmd = isort + [
        "--profile",
        "black",
        *(["--quiet"] if fix else ["--check-only", "--diff", "--quiet"]),
        *names,
    ]
    black_cmd = black + [*([] if fix else ["--check", "--diff"]), "--quiet", *names]
    for label, command in (("isort", isort_cmd), ("black", black_cmd)):
        result = run(command)
        _show(result)
        if result.returncode and not fix:
            report.issues += 1
            print(f"{label}: some files need changes")
        elif result.returncode:
            report.issues += 1


def lint_latex(files: list[Path], fix: bool, report: Report) -> None:
    chktex = shutil.which("chktex")
    if chktex is None:
        report.skip(
            "latex (ChkTeX comes with TeX Live; install TeX Live or the chktex package)"
        )
        return
    if fix:
        print("ChkTeX only reports; it has nothing to fix automatically.")
    for path in files:
        local_rc = next(
            (
                p / ".chktexrc"
                for p in (path.parent, *path.parents)
                if (p / ".chktexrc").is_file()
            ),
            None,
        )
        command = [chktex, "-q", "-I0", "-f", "%f:%l:%c: %k %n: %m\n"]
        command += ["-l", str(local_rc)] if local_rc else CHKTEX_QUIET
        result = run(command + [str(path)])
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        for line in lines:
            print(line)
        report.issues += len(lines)


def math_problems(path: Path) -> list[str]:
    """Find display math that Markdown would read as Markdown.

    GitHub and Markdown formatters treat the inside of $$ ... $$ as ordinary
    text, so a blank line ends the formula, a lone = or - turns the line above
    into a heading, a line starting with - or 1. becomes a list item, and an
    escaped \\_ prints a literal underscore instead of a subscript.
    """
    problems = []
    math = fence = False
    opened = 0
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        if fence:
            continue
        if line.strip() == "$$":
            math, opened = not math, number
            continue
        segments = [line] if math else re.findall(r"(?<!\\)\$[^$\n]+\$", line)
        if any("\\_" in s or "\\*" in s for s in segments):
            problems.append(f"{number}: an escaped \\_ or \\* in math")
        if not math:
            continue
        if not line.strip():
            problems.append(f"{number}: a blank line inside $$ math")
        elif re.fullmatch(r"\s*(=+|-+)\s*", line):
            problems.append(f"{number}: a lone = or - inside $$ math")
        elif re.match(r"\s{0,3}([-+*]|\d+[.)]|#{1,6})\s", line):
            problems.append(
                f"{number}: a math line that reads as a list item or heading"
            )
    if math:
        problems.append(f"{opened}: $$ is never closed")
    return [
        f"{path}:{p.split(':', 1)[0]}:1: MATH: {p.split(': ', 1)[1]}" for p in problems
    ]


def lint_markdown(files: list[Path], fix: bool, report: Report) -> None:
    for path in files:
        problems = math_problems(path)
        for problem in problems:
            print(problem)
        report.issues += len(problems)
    pymarkdown = _module("pymarkdown")
    if pymarkdown is None:
        report.skip("markdown (reinstall csScripts to get PyMarkdown)")
        return
    # A file in a templates folder is a fragment of another file, so it may
    # start below the top heading level.
    fragments = [f for f in files if "templates" in f.parts]
    whole = [f for f in files if "templates" not in f.parts]
    for group, quiet in (
        (whole, MARKDOWN_QUIET),
        (fragments, MARKDOWN_QUIET + ",md041"),
    ):
        if not group:
            continue
        names = [str(f) for f in group]
        base = pymarkdown + [
            "--disable-rules",
            quiet,
            # Skills and pages start with YAML front matter, not a heading.
            "--set",
            "extensions.front-matter.enabled=$!True",
            # Changelogs repeat "Fixes" under every version, which is fine.
            "--set",
            "plugins.md024.siblings_only=$!True",
        ]
        if fix:
            _show(run(base + ["fix", *names]))
        result = run(base + ["scan", *names])
        _show(result)
        report.issues += len(
            [line for line in result.stdout.splitlines() if line.strip()]
        )


def lint_rust(files: list[Path], fix: bool, report: Report) -> None:
    cargo = shutil.which("cargo")
    if cargo is None:
        report.skip(
            "rust (install the Rust toolchain with rustup, including rustfmt and clippy)"
        )
        return
    crates = sorted(
        {
            next((p for p in f.resolve().parents if (p / "Cargo.toml").is_file()), None)
            for f in files
        }
        - {None}
    )
    loose = [
        f
        for f in files
        if not any(p for p in f.resolve().parents if (p / "Cargo.toml").is_file())
    ]
    for crate in crates:
        print(f"rust: {crate}")
        result = run([cargo, "fmt", *([] if fix else ["--check"])], cwd=crate)
        _show(result)
        report.issues += result.returncode != 0
        result = run(
            [cargo, "clippy", "--quiet", "--all-targets", "--", "-D", "warnings"],
            cwd=crate,
        )
        _show(result)
        report.issues += result.returncode != 0
    if loose and shutil.which("rustfmt"):
        result = run(
            [
                "rustfmt",
                "--edition",
                "2021",
                *([] if fix else ["--check"]),
                *map(str, loose),
            ]
        )
        _show(result)
        report.issues += result.returncode != 0


LINTERS = {
    "python": lint_python,
    "latex": lint_latex,
    "markdown": lint_markdown,
    "rust": lint_rust,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs lint",
        description="Check Python (black, isort), LaTeX (ChkTeX), Markdown (PyMarkdown) and Rust (rustfmt, Clippy) files. Folders are searched, skipping .git, virtual environments and build output.",
        epilog="Exit status is 1 when any file needs attention, so it fits in CI and Git hooks.",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        default=["."],
        metavar="PATH",
        help="files or folders (default: the current folder)",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=KINDS,
        metavar="KIND",
        help=f"check only some kinds: {', '.join(KINDS)}",
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="let black, isort, PyMarkdown and rustfmt rewrite the files",
    )
    args = parser.parse_args(argv)
    report = Report()
    checked = 0
    for kind in args.only or KINDS:
        files = list(walk(args.paths, SUFFIXES[kind]))
        if not files:
            continue
        print(f"==> {kind}: {len(files)} file(s)")
        checked += len(files)
        LINTERS[kind](files, args.fix, report)
    for text in report.skipped or []:
        print(f"skipped {text}", file=sys.stderr)
    if not checked:
        print("No files to check.")
    elif report.issues:
        print(
            f"\n{report.issues} problem(s) found."
            + (
                ""
                if args.fix
                else " --fix applies what black, isort, PyMarkdown and rustfmt can fix."
            )
        )
    else:
        print("\nAll clean.")
    return 1 if report.issues else 0

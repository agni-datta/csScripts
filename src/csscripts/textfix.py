"""cs join-lines, cs squeeze-blanks and cs strip-comments: preview, then rewrite."""

from __future__ import annotations

import argparse

from .blank_lines import BlankLineCollapser
from .comments import CommentRemover
from .common import finish_preview, rewrite, walk
from .join_lines import LineJoiner

FIXERS = {
    "join-lines": (
        LineJoiner,
        "Join hard-wrapped lines so each paragraph sits on one line.",
        {".tex"},
    ),
    "squeeze-blanks": (
        BlankLineCollapser,
        "Collapse runs of blank lines into one.",
        {".tex", ".md", ".txt", ".bib"},
    ),
    "strip-comments": (
        CommentRemover,
        "Remove % comments from LaTeX files, keeping escaped \\%.",
        {".tex"},
    ),
}


def make_main(name: str):
    fixer, description, suffixes = FIXERS[name]

    def main(argv: list[str] | None = None) -> int:
        parser = argparse.ArgumentParser(
            prog=f"cs {name}", description=description + " Shows a diff first."
        )
        parser.add_argument(
            "paths",
            nargs="+",
            metavar="PATH",
            help="files or folders (folders are searched for "
            + ", ".join(sorted(suffixes))
            + ")",
        )
        parser.add_argument(
            "-y",
            "--yes",
            action="store_true",
            help="write the changes instead of showing them",
        )
        args = parser.parse_args(argv)
        tool = fixer()
        changed = 0
        for path in walk(args.paths, suffixes):
            changed += rewrite(
                path, tool.process(path.read_text(encoding="utf-8")), apply=args.yes
            )
        return finish_preview(changed, apply=args.yes)

    return main

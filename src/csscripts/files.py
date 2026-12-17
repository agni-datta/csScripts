"""cs rename and cs index: bulk renames with a preview, and a JSON index of a folder."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .common import SKIP_DIRS, ToolError

ARTICLES = ("The ", "A ", "An ")
SMALL_WORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "but",
    "by",
    "for",
    "in",
    "nor",
    "of",
    "on",
    "or",
    "the",
    "to",
    "up",
    "via",
    "with",
}


def title_case(stem: str) -> str:
    words = re.split(r"(\s+|[-_])", stem)
    out = []
    for index, word in enumerate(words):
        if not word.strip() or word in "-_":
            out.append(word)
        elif index and word.lower() in SMALL_WORDS:
            out.append(word.lower())
        elif word.isupper() and len(word) > 1:
            out.append(word)  # keep acronyms such as PDF or LWE
        else:
            out.append(word[0].upper() + word[1:])
    return "".join(out)


def split_camel(stem: str) -> str:
    """ "ZeroKnowledgeProofs2024" becomes "Zero Knowledge Proofs 2024"."""
    spaced = re.sub(
        r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=[0-9])",
        " ",
        stem,
    )
    return re.sub(r"[_\s]+", " ", spaced).strip()


def articles_last(stem: str) -> str:
    """ "The Great Gatsby" becomes "Great Gatsby, The", the library convention."""
    for article in ARTICLES:
        if stem.startswith(article) and len(stem) > len(article):
            return f"{stem[len(article):]}, {article.strip()}"
    return stem


MODES = {
    "lower": str.lower,
    "upper": str.upper,
    "title": title_case,
    "split-camel": split_camel,
    "articles-last": articles_last,
}


def rename(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs rename",
        description="Rename the files (or folders) inside one folder. Shows the new names first; nothing changes without --yes.",
        epilog="Modes: number (001 name.ext, in name order), lower, upper, title, split-camel (ZeroKnowledge -> Zero Knowledge), articles-last (The X -> X, The).",
    )
    parser.add_argument("mode", choices=["number", *MODES])
    parser.add_argument("folder", nargs="?", default=".", type=Path)
    parser.add_argument("--ext", help="only files with this extension, such as pdf")
    parser.add_argument(
        "--folders",
        action="store_true",
        help="rename the subfolders instead of the files",
    )
    parser.add_argument(
        "--start",
        type=int,
        default=1,
        help="first number for the number mode (default 1)",
    )
    parser.add_argument(
        "-y", "--yes", action="store_true", help="rename instead of previewing"
    )
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        raise ToolError(f"{args.folder} is not a folder.")
    ext = f".{args.ext.lstrip('.').lower()}" if args.ext else None
    items = sorted(
        (
            p
            for p in args.folder.iterdir()
            if not p.name.startswith(".")
            and (p.is_dir() if args.folders else p.is_file())
            and (ext is None or p.suffix.lower() == ext)
        ),
        key=lambda p: p.name.lower(),
    )
    width = max(3, len(str(args.start + len(items))))
    plan = []
    for index, path in enumerate(items, start=args.start):
        stem, suffix = (path.name, "") if args.folders else (path.stem, path.suffix)
        new_stem = (
            f"{index:0{width}d} {stem}"
            if args.mode == "number"
            else MODES[args.mode](stem)
        )
        if new_stem != stem:
            plan.append((path, path.with_name(new_stem + suffix)))
    targets = [new for _, new in plan]
    clashes = {t for t in targets if targets.count(t) > 1} | {
        new
        for old, new in plan
        if new.exists() and new.name.lower() != old.name.lower()
    }
    if clashes:
        raise ToolError(
            "These names would collide, so nothing was renamed: "
            + ", ".join(sorted(p.name for p in clashes))
        )
    for old, new in plan:
        print(f"{old.name}  ->  {new.name}")
        if args.yes:
            # A two-step move keeps case-only renames working on macOS.
            temporary = old.with_name(old.name + ".cs-rename")
            old.rename(temporary)
            temporary.rename(new)
    if not plan:
        print("Nothing to rename.")
    elif not args.yes:
        print(
            f"\n{len(plan)} item(s) would be renamed. Run the same command with --yes to rename them."
        )
    return 0


def index(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs index",
        description="Write a JSON index of a folder: every file with its size and modification time.",
    )
    parser.add_argument("folder", nargs="?", default=".", type=Path)
    parser.add_argument(
        "-o", "--output", type=Path, help="where to write the index (default: print it)"
    )
    parser.add_argument("--hidden", action="store_true", help="include hidden files")
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        raise ToolError(f"{args.folder} is not a folder.")
    entries = []
    for path in sorted(args.folder.rglob("*")):
        parts = path.relative_to(args.folder).parts
        if any(p in SKIP_DIRS for p in parts) or (
            not args.hidden and any(p.startswith(".") for p in parts)
        ):
            continue
        if path.is_file():
            stat = path.stat()
            entries.append(
                {
                    "path": "/".join(parts),
                    "bytes": stat.st_size,
                    "modified": datetime.fromtimestamp(
                        stat.st_mtime, timezone.utc
                    ).isoformat(timespec="seconds"),
                }
            )
    data = {
        "folder": str(args.folder.resolve()),
        "files": len(entries),
        "bytes": sum(e["bytes"] for e in entries),
        "entries": entries,
    }
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
        print(f"Indexed {len(entries)} files into {args.output}.")
    else:
        print(text, end="")
    return 0

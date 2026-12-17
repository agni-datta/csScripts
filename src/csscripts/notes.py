"""Create and search Markdown notes."""

import argparse
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata
from datetime import date
from itertools import chain, islice
from pathlib import Path

from .common import ToolError
from .read import atomic_write, reading_root


def slug(title: str) -> str:
    text = unicodedata.normalize("NFKD", title)
    text = "".join(c for c in text if not unicodedata.combining(c) and c not in "'’")
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", text)
    text = re.sub(r"([A-Z])([A-Z][a-z])", r"\1-\2", text)
    return re.sub("[^a-z0-9]+", "-", text.lower()).strip("-")


def notes_root(path):
    root = (
        Path(path or os.getenv("CS_NOTES") or "~/Drive/Repositories/Knowledge/csNotes")
        .expanduser()
        .resolve()
    )
    if not root.is_dir():
        raise ToolError(f"Cannot find {root}. Set CS_NOTES to your notes folder.")
    return root


def insertion(lines, topic):
    active = topic is None
    for i, line in enumerate(lines):
        if topic and line.startswith("## "):
            active = slug(line[3:]) == topic
        if not active or not i or not lines[i - 1].startswith("|"):
            continue
        if not re.fullmatch(r"\|(?:\s*:?-+:?\s*\|){2}", line.strip()):
            continue
        position = i + 1
        for j in range(position, len(lines)):
            if not lines[j].startswith("|"):
                break
            if not topic or re.search(r"\|\s*Our notes —", lines[j]):
                position = j + 1
        return position
    return None


def index_note(root, path, title, description):
    folder = path.parent
    local = folder / "README.md"
    parent = folder.parent / "README.md"
    for readme, topic in ((local, None), (parent, folder.name)):
        if (
            not readme.is_relative_to(root)
            or not readme.is_file()
            or readme.is_symlink()
        ):
            continue
        lines = readme.read_text(encoding="utf-8").splitlines(keepends=True)
        position = insertion(lines, topic)
        if position is None:
            continue
        if topic:
            row = f"| [{path.name}]({topic}/{path.name}) | Our notes — {description} |"
        else:
            row = f"| [{title}]({path.name}) | {description} |"
        if not lines[position - 1].endswith("\n"):
            lines[position - 1] += "\n"
        lines.insert(position, row + "\n")
        readme.write_text("".join(lines), encoding="utf-8")
        print(f"Updated {readme}")
        return
    target = (
        parent if folder != root and parent.is_file() and not local.is_file() else local
    )
    print(f"Update {target} by hand.")


def edit(path, line=None):
    editor = shlex.split(os.getenv("VISUAL") or os.getenv("EDITOR") or "vi")
    if not editor:
        raise ToolError("Set EDITOR to an editor command.")
    if line and Path(editor[0]).name in {"vi", "vim", "nvim", "nano"}:
        editor.append(f"+{line}")
    subprocess.run([*editor, str(path)], check=True)


def create(root, args):
    folder = (root / args.folder).resolve()
    if (
        args.folder.is_absolute()
        or ".." in args.folder.parts
        or not folder.is_relative_to(root)
        or not folder.is_dir()
    ):
        raise ToolError("Choose an existing folder inside the notes root.")
    stem = slug(args.title)
    if not stem or len(args.title.splitlines()) != 1 or "\n" in args.title:
        raise ToolError("Use a single-line title with letters or digits.")
    path = folder / (stem + ".md")
    if any(p.name.casefold() == path.name for p in folder.iterdir()):
        raise ToolError(f"{path} already exists.")
    with path.open("x", encoding="utf-8") as stream:
        stream.write(
            f"# {args.title}\n\n> Draft started {date.today()}. We have not checked its claims yet.\n\n"
        )
    print(path)
    description = " ".join((args.description or args.title).splitlines())
    index_note(
        root, path, args.title.replace("|", r"\|"), description.replace("|", r"\|")
    )
    if not args.no_edit and sys.stdout.isatty():
        edit(path)


def files(root, pattern="*.md"):
    return (
        p
        for p in root.rglob(pattern)
        if ".git" not in p.relative_to(root).parts
        and not p.is_symlink()
        and p.is_file()
    )


def matches(root, words):
    terms = [word.casefold() for word in words]
    # The longest notes are LaTeX documents, so a search also reads .tex files.
    paths = chain(files(root), files(root, "*.tex")) if terms else files(root)
    for path in sorted(paths):
        name = path.relative_to(root)
        with path.open(encoding="utf-8", errors="replace") as stream:
            for number, line in enumerate(stream, 1):
                if terms:
                    folded = line.casefold()
                    if not all(term in folded for term in terms):
                        continue
                elif not line.startswith("# "):
                    continue
                yield f"{name}:{number}: {line.strip()[:120]}", path, number
                if not terms:
                    break
            else:
                if not terms:
                    yield f"{name}:1: ", path, 1


def extract_text(path):
    try:
        return subprocess.check_output(
            ["pdftotext", "-enc", "UTF-8", str(path), "-"], encoding="utf-8"
        )
    except FileNotFoundError as error:
        raise ToolError(
            "pdftotext is not installed. Install poppler (brew install poppler)."
        ) from error
    except subprocess.CalledProcessError:
        # A damaged or encrypted PDF has no text to search, so we skip it.
        print(f"Cannot read the text of {path}.", file=sys.stderr)
        return ""


def pdf_text(path):
    stat = path.stat()
    key = f"{path.resolve()}:{stat.st_size}:{stat.st_mtime_ns}"
    folder = (
        Path(os.getenv("XDG_CACHE_HOME") or "~/.cache").expanduser()
        / "csscripts/pdf-text"
    )
    cache = folder / (hashlib.sha1(key.encode()).hexdigest() + ".txt")
    if cache.exists():
        return cache.read_text(encoding="utf-8")
    text = extract_text(path)
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write(cache, text)
    return text


def pdf_matches(root, words):
    terms = [" ".join(word.casefold().split()) for word in words]
    reading = reading_root()
    seen = set()
    for folder, base in ((root, root), (reading, reading.parent)):
        if not folder.is_dir():
            continue
        for path in sorted(files(folder, "*.[pP][dD][fF]")):
            if path in seen:
                continue
            seen.add(path)
            for page, raw in enumerate(pdf_text(path).split("\f"), 1):
                text = " ".join(raw.split())
                folded = text.casefold()
                if not text or not all(term in folded for term in terms):
                    continue
                pos = folded.find(terms[0]) if terms else 0
                start = max(0, min(pos - 45, len(text) - 100))
                yield f"{path.relative_to(base)}:p.{page}: …{text[start:start+100]}…", path, page


def find(root, args):
    hits = matches(root, args.words)
    if args.pdf:
        hits = chain(hits, pdf_matches(root, args.words))
    results = {s: (p, n) for s, p, n in islice(hits, 200)}
    if (
        results
        and args.open
        and sys.stdin.isatty()
        and sys.stdout.isatty()
        and shutil.which("fzf")
    ):
        choice = subprocess.run(
            (
                ["fzf"]
                if args.pdf
                else ["fzf", "--delimiter", ":", "--preview", "cat ./{1}"]
            ),
            cwd=root,
            input="\n".join(results),
            text=True,
            stdout=subprocess.PIPE,
        )
        selected = choice.stdout.rstrip("\n")
        if selected in results:
            path, line = results[selected]
            if path.suffix.lower() == ".pdf":
                subprocess.run(
                    ["open" if sys.platform == "darwin" else "xdg-open", str(path)],
                    check=True,
                )
            else:
                edit(path, line)
    else:
        for result in results:
            print(result)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cs note")
    parser.add_argument("--root", type=Path)
    commands = parser.add_subparsers(dest="command")
    new = commands.add_parser("new", help="Create and index a note.")
    new.add_argument("title")
    new.add_argument("--in", dest="folder", type=Path, required=True)
    new.add_argument("--description")
    new.add_argument("--no-edit", action="store_true")
    search = commands.add_parser("find", help="Search Markdown notes.")
    search.add_argument("words", nargs="*")
    search.add_argument(
        "--pdf", action="store_true", help="Search PDFs in notes and the reading list."
    )
    search.add_argument("--open", action="store_true")
    for command in (new, search):
        command.add_argument("--root", type=Path, default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        root = notes_root(args.root)
        if args.command == "new":
            create(root, args)
        elif args.command == "find":
            find(root, args)
        else:
            paths = sorted(
                files(root), key=lambda p: p.stat().st_mtime_ns, reverse=True
            )
            noun = "note" if len(paths) == 1 else "notes"
            print(f"{root}\n{len(paths)} {noun}")
            for path in paths[:5]:
                print(path.relative_to(root))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise ToolError(str(error)) from error
    return 0

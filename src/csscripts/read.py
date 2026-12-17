"""File queued papers in a topic folder."""

import argparse
import os
import re
import shutil
import tempfile
import unicodedata
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from . import __version__, feeds
from .common import ToolError

AGENT = f"csscripts-read/{__version__} (+https://github.com/agni-datta/csScripts)"


def reading_root(path=None):
    return (
        Path(
            path
            or os.getenv("CS_READING_LIST")
            or "~/Drive/Repositories/Knowledge/csResearch"
        )
        .expanduser()
        .resolve()
    )


def atomic_write(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(text.encode())
            stream.close()
            if path.exists():
                temp.chmod(path.stat().st_mode & 0o777)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def rows(lines):
    for index, line in enumerate(lines):
        cells = re.split(r"(?<!\\)\|", line.strip())
        if len(cells) != 6:
            continue
        added, paper, authors, _ = [
            re.sub(r"\\([|\[\]])", r"\1", s.strip()) for s in cells[1:-1]
        ]
        match = re.fullmatch(r"\[(.*)\]\((.*)\)", paper)
        if match and re.fullmatch(r"\d{4}-\d\d-\d\d", added):
            yield index, added, match[1], match[2].strip("<>"), authors


def filename(authors, year, title):
    def words(value):
        ascii_text = (
            unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
        )
        return re.findall("[a-z0-9]+", ascii_text.lower())

    names = [a.split()[-1] for a in authors]
    if len(names) > 2:
        names = names[:1] + ["et-al"]
    return "-".join(words(" ".join(names)) + [str(year)] + words(title)[:10]) + ".pdf"


def source(link):
    url = urlsplit(link)
    path = url.path.rstrip("/")
    if url.hostname == "eprint.iacr.org" and re.fullmatch(
        r"/\d{4}/\d+(?:\.pdf)?", path
    ):
        return (
            "https://eprint.iacr.org" + path.removesuffix(".pdf") + ".pdf",
            path[1:5],
            "IACR Cryptology ePrint Archive",
        )
    if url.hostname in ("arxiv.org", "www.arxiv.org") and path.startswith(
        ("/abs/", "/pdf/")
    ):
        ident = path[5:].removesuffix(".pdf")
        year = "20" + ident[:2] if re.fullmatch(r"\d{4}\.\d+(?:v\d+)?", ident) else None
        return "https://arxiv.org/pdf/" + ident, year, "arXiv"
    return (link if path.lower().endswith(".pdf") else None), None, ""


def download(url, path):
    req = Request(url, headers={"User-Agent": AGENT})
    with urlopen(req, timeout=60) as response, path.open("wb") as output:
        while chunk := response.read(65536):
            if output.tell() + len(chunk) > 100_000_000:
                raise ToolError("The PDF exceeds 100 MB.")
            output.write(chunk)


def install(pdf, target):
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        temp = Path(folder) / "paper.pdf"
        if pdf.startswith(("http://", "https://")):
            try:
                download(pdf, temp)
            except HTTPError as error:
                raise ToolError(
                    f"{urlsplit(pdf).hostname} refused the download ({error.code})."
                    " Save the PDF in your browser and pass it with --pdf PATH."
                ) from error
        else:
            shutil.copyfile(Path(pdf).expanduser(), temp)
        with temp.open("rb") as stream:
            if stream.read(4) != b"%PDF":
                raise ToolError("The file is not a PDF.")
        # Publish without replacing a file created during the download. Some
        # synced folders refuse hard links, and there we check and rename.
        try:
            os.link(temp, target)
        except FileExistsError:
            raise
        except OSError:
            if target.exists():
                raise ToolError(f"{target} already exists.")
            temp.rename(target)


def updated_topic(text, year, row):
    lines = text.splitlines()
    header = next(
        (
            i
            for i, line in enumerate(lines)
            if line.replace(" ", "") == "|Year|Paper|Authors|Venue|Link|"
        ),
        None,
    )
    if (
        header is None
        or header + 1 >= len(lines)
        or not re.fullmatch(r"\|(?:\s*:?-+:?\s*\|){5}", lines[header + 1])
    ):
        raise ToolError("Missing paper table.")
    position = header + 2
    count = 1
    for i in range(position, len(lines)):
        match = re.match(r"\|\s*(\d{4})\s*\|", lines[i])
        if not match:
            break
        if match[1] <= year:
            position = i + 1
        count += 1
    lines.insert(position, row)
    result, n = re.subn(
        r"(?m)^\d+ papers?\b", f"{count} papers", "\n".join(lines), count=1
    )
    if not n:
        raise ToolError("Missing topic paper count.")
    return result + "\n", count


def run(args):
    root = reading_root(args.root)
    if not root.is_dir():
        raise ToolError(f"Cannot find {root}. Set CS_READING_LIST or use --root.")
    queue = feeds.queue_path(args.queue)
    lines = (
        queue.read_text(encoding="utf-8").splitlines(keepends=True)
        if queue.exists()
        else []
    )
    papers = list(rows(lines))
    if not args.command:
        for number, (_, added, title, _, authors) in enumerate(papers, 1):
            print(f"{number}  {added}  {title} — {authors}")
        return
    if not 1 <= args.number <= len(papers):
        raise ToolError("Choose a paper number from cs read.")
    index, _, title, link, names = papers[args.number - 1]
    topics = {
        p.name: p / "README.md"
        for p in root.iterdir()
        if not p.is_symlink() and (p / "README.md").is_file()
    }
    topic = topics.get(args.topic)
    choices = "Choose a topic from " + ", ".join(sorted(topics))
    if not topic:
        raise ToolError(choices)
    pdf, year, venue = source(link)
    pdf = args.pdf or pdf
    year = args.year or year
    if not pdf:
        raise ToolError("Supply a PDF with --pdf.")
    if not year or not re.fullmatch("[0-9]{4}", year):
        raise ToolError("Supply a four-digit year with --year.")
    authors = [a.strip() for a in names.split(",") if a.strip()]
    target = topic.parent / filename(authors, year, title)
    if target.exists() or target.is_symlink():
        raise ToolError(f"{target} already exists.")
    byline = " and ".join(filter(None, [", ".join(authors[:-1]), *authors[-1:]]))
    label = feeds.cell(title).replace("[", r"\[").replace("]", r"\]")
    row = f"| {year} | [{label}]({target.name}) | {feeds.cell(byline)} | {feeds.cell(args.venue if args.venue is not None else venue)} | [source]({feeds.cell(link)}) |"
    try:
        body, count = updated_topic(topic.read_text(encoding="utf-8"), year, row)
    except ToolError as error:
        raise ToolError(f"{error} {choices}") from error
    home = root / "README.md"
    pattern = rf"(\]\({re.escape(args.topic)}/README\.md\)\s*\|\s*)\d+(?=\s*\|)"
    summary, n = re.subn(
        pattern, lambda m: m[1] + str(count), home.read_text(encoding="utf-8"), count=1
    )
    if not n:
        raise ToolError(f"Missing topic count in {home}.")
    removed = lines.pop(index)
    if not args.yes:
        print(target.name, row, "Remove " + removed.rstrip(), sep="\n")
        return
    install(pdf, target)
    atomic_write(topic, body)
    atomic_write(home, summary)
    atomic_write(queue, "".join(lines))
    print(
        "If you will cite it, add its record with the master_bibliography tool of csLaTeXMCP."
    )


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cs read")
    file = parser.add_subparsers(dest="command").add_parser("file")
    for command in (parser, file):
        default = None if command is parser else argparse.SUPPRESS
        command.add_argument("--root", type=Path, default=default)
        command.add_argument("--queue", type=Path, default=default)
    file.add_argument("number", type=int)
    file.add_argument("--topic", required=True)
    file.add_argument("--pdf")
    file.add_argument("--year")
    file.add_argument("--venue")
    file.add_argument("--yes", action="store_true")
    try:
        run(parser.parse_args(argv))
    except (OSError, ValueError, HTTPException) as error:
        raise ToolError(str(error)) from error
    return 0

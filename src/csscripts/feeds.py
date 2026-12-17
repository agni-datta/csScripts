"""Manage OPML subscriptions and build daily RSS and Atom digests."""

import argparse
import calendar
import json
import os
import plistlib
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime
from difflib import get_close_matches
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import __version__
from .common import ToolError

LABEL = "org.csscripts.feeds"
MARKER = "# csscripts feeds"
AGENT = f"csscripts-feeds/{__version__} (+https://github.com/agni-datta/csScripts)"
Record = dict[str, Any]


def directory(kind: str) -> Path:
    default = {"CONFIG": ".config", "STATE": ".local/state", "DATA": ".local/share"}
    return (
        Path(os.getenv(f"XDG_{kind}_HOME") or Path.home() / default[kind]) / "csscripts"
    )


def atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


@dataclass
class Feed:
    folder: str
    title: str
    url: str
    site: str = ""


def normalized(url: str) -> str:
    parts = urlsplit(url)
    return parts._replace(
        netloc=parts.netloc.lower(), path=parts.path.rstrip("/")
    ).geturl()


def read_opml(path: Path) -> list[Feed]:
    feeds = []

    def visit(node: ET.Element, folder: str) -> None:
        for child in node.findall("outline"):
            title = child.get("title") or child.get("text")
            if url := child.get("xmlUrl"):
                feeds.append(Feed(folder, title or url, url, child.get("htmlUrl", "")))
            else:
                visit(child, title or folder)

    try:
        body = ET.parse(path).find("body")
        if body is None:
            raise ValueError("missing OPML body")
        visit(body, "Unsorted")
    except (OSError, ET.ParseError, ValueError, LookupError) as error:
        raise ToolError(
            f"Cannot read {path} ({error}). Run cs feeds import FILE.opml"
        ) from error
    return feeds


def opml(feeds: list[Feed]) -> bytes:
    root = ET.Element("opml", version="2.0")
    ET.SubElement(ET.SubElement(root, "head"), "title").text = "Subscriptions"
    body = ET.SubElement(root, "body")
    folders: dict[str, ET.Element] = {}
    for feed in feeds:
        if feed.folder not in folders:
            folders[feed.folder] = ET.SubElement(body, "outline", text=feed.folder)
        ET.SubElement(
            folders[feed.folder],
            "outline",
            type="rss",
            text=feed.title,
            title=feed.title,
            xmlUrl=feed.url,
            htmlUrl=feed.site,
        )
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def fetch(url: str, state: Record) -> Record:
    try:
        import feedparser
    except ImportError as error:
        raise ToolError("Install feedparser to fetch feeds.") from error
    try:
        return feedparser.parse(
            url, agent=AGENT, etag=state.get("etag"), modified=state.get("modified")
        )
    except Exception as error:
        return dict(bozo=True, bozo_exception=error, entries=[])


def merge(args: argparse.Namespace, feeds: list[Feed], path: Path) -> None:
    known = {normalized(f.url) for f in feeds}
    if args.command == "add":
        info = {}
        if not args.title and normalized(args.url) not in known:
            info = fetch(args.url, {}).get("feed", {})
        title = (
            args.title or info.get("title") or urlsplit(args.url).hostname or args.url
        )
        incoming = [Feed(args.folder, title, args.url, info.get("link", ""))]
    else:
        incoming = read_opml(args.file)
    added = 0
    for feed in incoming:
        key = normalized(feed.url)
        if key not in known:
            known.add(key)
            feeds.append(feed)
            added += 1
    atomic(path, opml(feeds))
    print(f"Added {added}, skipped {len(incoming)-added}.")


class PlainText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self.hidden_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self.hidden_depth:
            self.hidden_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden_depth:
            self.parts.append(data)


def summary(value: str) -> str:
    parser = PlainText()
    parser.feed(value)
    parser.close()
    text = " ".join(" ".join(parser.parts).split())
    if len(text) > 280:
        text = (text[:280].rpartition(" ")[0] or text[:279]).rstrip() + "…"
    return escape(text)


def link(title: str, url: str) -> str:
    text = escape(title)
    with suppress(ValueError):
        parsed = urlsplit(url)
        if parsed.scheme in ("http", "https") and parsed.hostname:
            return f'<a href="{escape(url)}">{text}</a>'
    return text


def published(entry: Record) -> int:
    stamp = entry.get("published_parsed") or entry.get("updated_parsed")
    return calendar.timegm(stamp) if stamp else 0


def new_posts(entries: list[Record], state: Record, cutoff: float) -> list[Record]:
    seen = dict.fromkeys(state.get("seen", []))
    posts = []
    for entry in sorted(entries, key=published, reverse=True):
        key = (
            entry.get("id")
            or entry.get("link")
            or entry.get("title", "") + entry.get("published", "")
        )
        if key in seen:
            continue
        seen[key] = None
        if state.get("primed") or (published(entry) and published(entry) >= cutoff):
            posts.append(entry)
    previous = state.get("seen", [])
    state["seen"] = (list(seen)[len(previous) :] + previous)[:1000]
    state["primed"] = True
    return posts


def post_record(entry: Record, number: int, feed: str) -> Record:
    authors = ", ".join(
        a["name"] for a in entry.get("authors", []) if a.get("name")
    ) or entry.get("author", "")
    stamp = published(entry)
    day = datetime.fromtimestamp(stamp, UTC).date().isoformat() if stamp else ""
    return dict(
        number=number,
        title=entry.get("title") or "Untitled",
        link=entry.get("link") or "",
        authors=authors,
        published=day,
        feed=feed,
    )


def article(entry: Record, post: Record) -> str:
    title = link(post["title"], post["link"])
    number = f'<small class="number">#{post["number"]}</small> '
    meta = escape(" · ".join(filter(None, [post["published"], post["authors"]])))
    metadata = f"<small>{meta}</small>" if meta else ""
    text = summary(entry.get("summary", ""))
    return f"<article><h4>{number}{title}</h4>{metadata}<p>{text}</p></article>"


STYLE = """
:root {
  --bg: #ECEFF4;
  --fg: #2E3440;
  --heading: #2E3440;
  --muted: #4C566A;
  --link: #5E81AC;
  --hover: #81A1C1;
  --card: #E5E9F0;
  --accent: #88C0D0;
  --folder: #5E81AC;
  --rule: #D8DEE9;
  --error: #BF616A;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #2E3440;
    --fg: #D8DEE9;
    --heading: #ECEFF4;
    --muted: #D8DEE9;
    --link: #88C0D0;
    --hover: #8FBCBB;
    --card: #3B4252;
    --accent: #5E81AC;
    --folder: #81A1C1;
    --rule: #434C5E;
  }
  small, .counts { opacity: .7; }
}
body {
  background: var(--bg);
  color: var(--fg);
  font-family: "DM Sans", system-ui, -apple-system, sans-serif;
  font-optical-sizing: auto;
  font-size: 1.0625rem;
  line-height: 1.6;
  max-width: 48rem;
  margin: auto;
  padding: 2rem 1.25rem;
  overflow-wrap: anywhere;
}
a { color: var(--link); }
a:hover { color: var(--hover); }
.number { margin-right: .25rem; }
small, .counts { color: var(--muted); }
nav { font-size: .95rem; }
nav ul { display: flex; flex-wrap: wrap; gap: 0 1rem; list-style: none; padding: 0; margin: 0 0 .5rem; }
h1, h3, h4 { color: var(--heading); }
h2 { color: var(--folder); border-bottom: 1px solid var(--rule); }
h2, h3 { font-weight: 600; }
summary { cursor: pointer; }
h3 { display: inline; }
h4 { font-weight: 500; margin: 0; }
article, .failures {
  background: var(--card);
  border-left: 3px solid var(--accent);
  border-radius: 8px;
  padding: .75rem 1rem;
  margin: .75rem 0;
}
article p { margin: .5rem 0 0; }
article p:empty { display: none; }
.failures { border-left-color: var(--error); }
.failures h2 { color: var(--error); margin-top: 0; }
"""


def write_digest(groups: list[tuple[Feed, list[Record]]], failures: list[str]) -> Path:
    day = date.today().isoformat()
    count = sum(len(posts) for _, posts in groups)
    lines = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Digest {day}</title><style>{STYLE}</style></head><body>",
        f'<h1>{day}</h1><p class="counts">{count} new posts from {len(groups)} feeds</p>',
        '<p class="counts">Save posts to your reading queue with <code>cs feeds save N…</code>.</p>',
        '<nav aria-label="Contents">',
    ]
    records: list[Record] = []
    sections = []
    folder = None
    for index, (feed, posts) in enumerate(groups):
        if folder != feed.folder:
            if folder is not None:
                lines.append("</ul>")
            folder = feed.folder
            lines.append(f"<strong>{escape(folder)}</strong><ul>")
            sections.append(f"<h2>{escape(folder)}</h2>")
        slug = re.sub("[^a-z0-9]+", "-", feed.title.lower()).strip("-") or "feed"
        anchor = f"{slug}-{index}"
        lines.append(
            f'<li><a href="#{anchor}">{escape(feed.title)}</a> '
            f"<small>({len(posts)})</small></li>"
        )
        sections.append(
            f'<details open><summary><h3 id="{anchor}">{link(feed.title, feed.site)}</h3></summary>'
        )
        for entry in posts:
            post = post_record(entry, len(records) + 1, feed.title)
            records.append(post)
            sections.append(article(entry, post))
        sections.append("</details>")
    if folder is not None:
        lines.append("</ul>")
    lines.append("</nav>")
    lines.extend(sections)
    if failures:
        lines.append('<section class="failures"><h2>Failed feeds</h2>')
        lines.extend(f"<p>{escape(item)}</p>" for item in failures)
        lines.append("</section>")
    lines.append("</body></html>")
    root = directory("DATA") / "digests"
    root.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        path = root / (day + ("" if number == 1 else f"-{number}") + ".html")
        try:
            with path.open("x", encoding="utf-8") as stream:
                stream.write("\n".join(lines))
        except FileExistsError:
            number += 1
            continue
        atomic(path.with_suffix(".json"), json.dumps(records).encode())
        return path


def latest() -> Path | None:
    candidates = []
    for path in (directory("DATA") / "digests").glob("*.html"):
        if match := re.fullmatch(r"(\d{4}-\d\d-\d\d)(?:-(\d+))?", path.stem):
            candidates.append((match[1], int(match[2] or 1), path))
    return max(candidates)[2] if candidates else None


QUEUE_HEADER = """# Reading Queue

I save papers and posts from the daily feed digest here, oldest first. Once I have read one, I move it to its topic folder or delete its row.

| Added | Title | Authors | Source |
| --- | --- | --- | --- |
"""


def queue_path(target: Path | None) -> Path:
    configured = target or os.getenv("CS_READING_QUEUE")
    if configured:
        return Path(configured).expanduser()
    folder = Path.home() / "Drive/Repositories/Knowledge/csResearch"
    if not folder.is_dir():
        raise ToolError("Choose a queue with --to or set CS_READING_QUEUE.")
    return folder / "queue.md"


def cell(value: str) -> str:
    return " ".join(value.splitlines()).replace("|", r"\|")


def choose_posts(posts: list[Record]) -> list[str]:
    lines = [
        " ".join(f'{p["number"]}  {p["title"]} — {p["feed"]}'.splitlines())
        for p in posts
    ]
    if sys.stdin.isatty() and sys.stdout.isatty() and shutil.which("fzf"):
        result = subprocess.run(
            ["fzf", "--multi"],
            input="\n".join(lines),
            text=True,
            stdout=subprocess.PIPE,
        )
        return [line.split()[0] for line in result.stdout.splitlines()]
    print(*lines, sep="\n")
    try:
        return input("Post numbers: ").replace(",", " ").split()
    except EOFError:
        return []


def selected_posts(args: argparse.Namespace) -> list[Record]:
    digest = args.digest or latest()
    if not digest or not (path := digest.expanduser().with_suffix(".json")).is_file():
        raise ToolError(
            "This digest has no saved post list; the next digest will have one."
        )
    posts = json.loads(path.read_text(encoding="utf-8"))
    fields = ("title", "link", "authors", "published", "feed")
    if not isinstance(posts, list) or any(
        not isinstance(p, dict)
        or p.get("number") != i
        or not all(isinstance(p.get(key), str) for key in fields)
        for i, p in enumerate(posts, 1)
    ):
        raise ToolError(f"Invalid post list in {path}.")
    if not posts:
        raise ToolError("This digest has no posts.")
    numbers = args.numbers or choose_posts(posts)
    lookup = {str(p["number"]): p for p in posts}
    if any(n not in lookup for n in numbers):
        raise ToolError(f"Choose post numbers from 1 to {len(posts)}.")
    return [lookup[n] for n in numbers]


def save(args: argparse.Namespace) -> None:
    posts = selected_posts(args)
    if not posts:
        return
    path = queue_path(args.to)
    data = path.read_text(encoding="utf-8") if path.exists() else QUEUE_HEADER
    if not data.endswith("\n"):
        data += "\n"
    count = 0
    for post in posts:
        url = cell(post["link"])
        title = cell(post["title"]).replace("[", r"\[").replace("]", r"\]")
        if not url:
            raise ToolError(f"{title} has no link.")
        if url in data:
            print(f"Skipped {title} because its link is already in the queue.")
            continue
        data += f'| {date.today()} | [{title}](<{url}>) | {cell(post["authors"])} | {cell(post["feed"])} |\n'
        count += 1
    if count:
        atomic(path, data.encode())
    print(f"Saved {count} {'post' if count == 1 else 'posts'} to {path}")


def notify(message: str) -> None:
    with suppress(OSError):
        if sys.platform == "darwin":
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    "on run argv",
                    "-e",
                    'display notification (item 1 of argv) with title "cs feeds"',
                    "-e",
                    "end run",
                    message,
                ]
            )
        elif shutil.which("notify-send"):
            subprocess.run(["notify-send", "cs feeds", message])


def open_digest(path: Path) -> None:
    with suppress(OSError):
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def refresh(
    args: argparse.Namespace, feeds: list[Feed], state: Record, path: Path
) -> int:
    checking = args.command == "check"

    def report(message: str) -> None:
        if not checking and args.scheduled:
            message = f"{datetime.now().astimezone().isoformat()} {message}"
        print(message)

    groups = []
    failures = []
    now = datetime.now(UTC)
    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = [
            pool.submit(fetch, f.url, {} if checking else state.get(f.url, {}))
            for f in feeds
        ]
        for feed, job in zip(feeds, jobs, strict=True):
            result = job.result()
            entries = result.get("entries", [])
            code = result.get("status", 200)
            current = state.setdefault(feed.url, dict(seen=[], primed=False))
            status = "ok"
            if code >= 400:
                status = f"http {code}"
            elif code != 304 and result.get("bozo") and not entries:
                status = f"error: {result.get('bozo_exception','invalid feed')}"
            current.update(last_checked=now.isoformat(), last_status=status)
            if status != "ok":
                failures.append(f"{feed.title} ({feed.url}) {status}")
            if checking:
                target = result.get("href")
                redirect = ""
                if code in (301, 308) and target and target != feed.url:
                    redirect = f" -> {target}"
                    if args.update_redirects:
                        state[target] = state.pop(feed.url)
                        feed.url = target
                report(f"{feed.title}  {status}  {len(entries)} entries{redirect}")
            elif status != "ok":
                report(failures[-1])
            elif code != 304:
                current.update(etag=result.get("etag"), modified=result.get("modified"))
                if posts := new_posts(
                    entries, current, now.timestamp() - args.days * 86400
                ):
                    groups.append((feed, posts))
    atomic(directory("STATE") / "feeds.json", json.dumps(state, indent=2).encode())
    if checking:
        if args.update_redirects:
            atomic(path, opml(feeds))
        return int(bool(failures))
    if groups:
        output = write_digest(groups, failures)
        report(str(output))
        notify(
            f"{sum(len(posts) for _,posts in groups)} new posts from {len(groups)} feeds"
        )
        if not args.no_open:
            open_digest(output)
    else:
        report("No new posts.")
    return 0


def program() -> list[str]:
    return [sys.executable, "-m", "csscripts", "feeds", "digest", "--scheduled"]


def launchd_plist(hour: int, minute: int) -> bytes:
    log = str(directory("STATE") / "feeds.log")
    return plistlib.dumps(
        dict(
            Label=LABEL,
            ProgramArguments=program(),
            StartCalendarInterval=dict(Hour=hour, Minute=minute),
            StandardOutPath=log,
            StandardErrorPath=log,
            EnvironmentVariables=dict(
                PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
                HOME=str(Path.home()),
            ),
        )
    )


def cron_line(hour: int, minute: int) -> str:
    log = shlex.quote(str(directory("STATE") / "feeds.log"))
    return f"{minute} {hour} * * * {shlex.join(program())} >> {log} 2>&1 {MARKER}"


def schedule(action: str, at: str = "08:00") -> str:
    hour, minute = map(int, at.split(":"))
    if action == "on":
        directory("STATE").mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        path = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        domain = f"gui/{os.getuid()}"
        service = f"{domain}/{LABEL}"
        if action == "status":
            if not path.exists():
                return "off"
            interval = plistlib.loads(path.read_bytes())["StartCalendarInterval"]
            loaded = (
                subprocess.run(
                    ["launchctl", "print", service], capture_output=True
                ).returncode
                == 0
            )
            return f"{interval['Hour']:02}:{interval['Minute']:02} {'loaded' if loaded else 'not loaded'}"
        subprocess.run(["launchctl", "bootout", service], capture_output=True)
        if action == "off":
            path.unlink(missing_ok=True)
            return "off"
        atomic(path, launchd_plist(hour, minute))
        subprocess.run(["launchctl", "bootstrap", domain, str(path)], check=True)
    else:
        if not shutil.which("crontab"):
            if action == "status":
                return "off"
            raise ToolError("crontab is unavailable")
        result = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        if result.returncode and "no crontab" not in result.stderr.lower():
            raise ToolError(result.stderr.strip() or "Cannot read crontab")
        lines = result.stdout.splitlines()
        others = []
        for line in lines:
            if not line.rstrip().endswith(MARKER):
                others.append(line)
            elif action == "status" and not line.lstrip().startswith("#"):
                m, h = line.split()[:2]
                return f"{int(h):02}:{int(m):02} loaded"
        if action == "status":
            return "off"
        if action == "on":
            others.append(cron_line(hour, minute))
        subprocess.run(
            ["crontab", "-"],
            input="".join(line + "\n" for line in others),
            text=True,
            check=True,
        )
    return f"{at} loaded" if action == "on" else "off"


def arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="cs feeds", description="Read RSS and Atom feeds and write a daily digest."
    )
    commands = parser.add_subparsers(dest="command")

    def command(name: str, text: str) -> argparse.ArgumentParser:
        return commands.add_parser(name, description=text, help=text)

    command("import", "Merge an OPML file.").add_argument("file", type=Path)
    command("export", "Write subscriptions as OPML.").add_argument(
        "file", type=Path, nargs="?"
    )
    add = command("add", "Subscribe to a feed.")
    add.add_argument("url")
    add.add_argument("--folder", default="Unsorted")
    add.add_argument("--title")
    command("remove", "Remove subscriptions by exact URL or title.").add_argument(
        "text"
    )
    command("list", "List subscriptions and their last check.")
    command("check", "Check all feeds.").add_argument(
        "--update-redirects", action="store_true"
    )
    digest = command("digest", "Write a digest of new posts.")
    digest.add_argument("--no-open", action="store_true")
    digest.add_argument(
        "--days",
        type=int,
        default=1,
        help="Days to include on the first run (default 1)",
    )
    digest.add_argument("--scheduled", action="store_true")
    queue = command("save", "Save digest posts to your reading queue.")
    queue.add_argument("numbers", nargs="*", metavar="NUMBER")
    queue.add_argument("--digest", type=Path)
    queue.add_argument("--to", type=Path)
    command("open", "Open the latest digest.")
    jobs = command(
        "schedule", "Manage the daily digest. On macOS, missed runs start after wake."
    ).add_subparsers(dest="action", required=True)
    jobs.add_parser("on", description="Enable the daily digest.").add_argument(
        "--at", default="08:00", metavar="HH:MM"
    )
    jobs.add_parser("off", description="Disable the daily digest.")
    jobs.add_parser("status", description="Show the daily schedule.")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", getattr(args, "at", "08:00")):
        parser.error("expected HH:MM")
    return args


def run(args: argparse.Namespace) -> int:
    cmd = args.command
    if cmd == "save":
        save(args)
        return 0
    if cmd == "schedule":
        print(schedule(args.action, getattr(args, "at", "08:00")))
        return 0
    if cmd == "open":
        if not (output := latest()):
            raise ToolError("No digest yet.")
        open_digest(output)
        return 0
    path = directory("CONFIG") / "feeds.opml"
    feeds = read_opml(path) if path.exists() or cmd == "digest" else []
    if cmd is None:
        print(f"{len(feeds)} feeds in {len({f.folder for f in feeds})} folders")
        print(f"Schedule: {schedule('status')}\nLatest digest: {latest() or 'none'}")
    elif cmd in ("import", "add"):
        merge(args, feeds, path)
    elif cmd == "remove":
        kept = [f for f in feeds if args.text not in (f.title, f.url)]
        if len(kept) == len(feeds):
            close = get_close_matches(
                args.text, [s for f in feeds for s in (f.title, f.url)]
            )
            raise ToolError(
                f"No match for {args.text!r}. Close matches: {', '.join(close) or 'none'}"
            )
        atomic(path, opml(kept))
    elif cmd == "export":
        if args.file:
            atomic(args.file, opml(feeds))
        else:
            print(opml(feeds).decode(), end="")
    else:
        saved = directory("STATE") / "feeds.json"
        state = json.loads(saved.read_bytes()) if saved.exists() else {}
        if cmd == "list":
            rows = [("Folder", "Title", "URL", "Status", "Checked")]
            for feed in feeds:
                info = state.get(feed.url, {})
                rows.append(
                    (
                        feed.folder,
                        feed.title,
                        feed.url,
                        info.get("last_status", "-"),
                        info.get("last_checked", "-"),
                    )
                )
            widths = [max(map(len, column)) for column in zip(*rows, strict=True)]
            for row in rows:
                print(
                    "  ".join(
                        value.ljust(width)
                        for value, width in zip(row, widths, strict=True)
                    ).rstrip()
                )
        else:
            return refresh(args, feeds, state, path)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = arguments(argv)
    previous = socket.getdefaulttimeout()
    try:
        if args.command in ("check", "digest", "add"):
            socket.setdefaulttimeout(20)
        return run(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise ToolError(str(error)) from error
    finally:
        if args.command in ("check", "digest", "add"):
            socket.setdefaulttimeout(previous)

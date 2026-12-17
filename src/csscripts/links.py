"""Check external links in Markdown."""

import argparse
import re
import socket
import ssl
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException, InvalidURL
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from . import __version__
from .common import ToolError, walk

AGENT = f"csscripts-links/{__version__} (+https://github.com/agni-datta/csScripts)"
SKIP = {"localhost", "127.0.0.1", "example.com", "example.org", "example.net"}


def extract(text):
    fence = None
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if fence:
            lines[index] = ""
            if re.fullmatch(fence + r"\s*", line.lstrip()):
                fence = None
            continue
        marker = re.match(r"\s*(`{3,}|~{3,})", line)
        if marker:
            lines[index] = ""
            fence = marker[1][0] + "{" + str(len(marker[1])) + ",}"

    # Preserve line numbers when a code span crosses a line break.
    prose = re.sub(
        r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)",
        lambda m: " " + "\n" * m[0].count("\n"),
        "\n".join(lines),
        flags=re.S,
    )
    for number, line in enumerate(prose.splitlines(), 1):
        for url in re.findall(r"""\bhttps?://[^\s<>"`\]]*""", line, re.I):
            url = url.rstrip(".,;:")
            while url.endswith(")") and url.count(")") > url.count("("):
                url = url[:-1].rstrip(".,;:")
            try:
                if urlsplit(url).hostname in SKIP:
                    continue
            except ValueError:
                pass
            yield number, url


def request(url, method, timeout):
    req = Request(url, headers={"User-Agent": AGENT}, method=method)
    with urlopen(req, timeout=timeout) as response:
        if method == "GET":
            response.read(65536)
        return response.status


def check(url, timeout):
    try:
        parts = urlsplit(url)
        if not parts.hostname or parts.port == 0:
            raise ValueError
    except ValueError:
        return "broken", "invalid URL"
    for method in ("HEAD", "GET"):
        try:
            status = request(url, method, timeout)
        except HTTPError as error:
            status = error.code
            error.close()
        except (OSError, HTTPException, ValueError) as error:
            if method == "HEAD":
                continue
            reason = error.reason if isinstance(error, URLError) else error
            # A certificate error is also a ValueError, but it says nothing
            # about whether the page exists.
            broken = not isinstance(reason, ssl.SSLError) and isinstance(
                reason,
                (socket.gaierror, ConnectionRefusedError, InvalidURL, ValueError),
            )
            return ("broken" if broken else "unverified"), str(reason)
        if method == "HEAD" and status in (403, 405, 501):
            continue
        if status == 404 and parts.hostname in ("github.com", "www.github.com"):
            # GitHub answers 404 for private repositories too.
            return "unverified", "404, maybe private"
        if status in (404, 410):
            return "broken", status
        if status in (401, 403, 429) or 500 <= status < 600:
            return "unverified", status
        return "ok", status


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cs links")
    parser.add_argument("paths", nargs="*", type=Path, default=[Path(".")])
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=20)
    args = parser.parse_args(argv)
    if args.workers < 1 or args.timeout <= 0:
        raise ToolError("Choose positive values for --workers and --timeout.")
    uses = defaultdict(list)
    try:
        for path in walk(args.paths, {".md"}):
            for line, url in extract(
                path.read_text(encoding="utf-8", errors="replace")
            ):
                uses[url].append(f"{path}:{line}")
    except OSError as error:
        raise ToolError(str(error)) from error
    broken = unverified = 0
    with ThreadPoolExecutor(args.workers) as pool:
        results = pool.map(lambda url: check(url, args.timeout), uses)
        for url, (kind, status) in zip(uses, results):
            if kind == "ok":
                continue
            broken += kind == "broken"
            unverified += kind == "unverified"
            first, *more = uses[url]
            suffix = f" (+{len(more)} more)" if more else ""
            print(f"{kind} ({status}) {url} {first}{suffix}")
    print(f"{len(uses)} links: {broken} broken, {unverified} unverified")
    return int(bool(broken))

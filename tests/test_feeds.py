"""Offline tests for cs feeds."""

import json
import plistlib
import re
import sys
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from types import SimpleNamespace

import pytest

from csscripts import cli, feeds


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for kind in ("CONFIG", "STATE", "DATA"):
        monkeypatch.setenv(f"XDG_{kind}_HOME", str(tmp_path / kind))
    monkeypatch.setattr(feeds, "notify", lambda message: None)
    monkeypatch.setattr(feeds, "open_digest", lambda path: None)


def test_import_export(tmp_path, capsys):
    source = tmp_path / "source.opml"
    source.write_text("""<opml version="2.0"><body>
    <outline text="News"><outline text="One" xmlUrl="https://Example.org/feed/"/></outline>
    <outline title="Two" xmlUrl="https://example.org/other"/>
    <outline text="Duplicate" xmlUrl="HTTPS://example.org/feed"/>
    </body></opml>""")
    feeds.main(["import", str(source)])
    assert "Added 2, skipped 1" in capsys.readouterr().out
    exported = tmp_path / "out.opml"
    feeds.main(["export", str(exported)])
    assert feeds.read_opml(exported) == [
        feeds.Feed("News", "One", "https://Example.org/feed/"),
        feeds.Feed("Unsorted", "Two", "https://example.org/other"),
    ]
    feeds.main(["import", str(exported)])
    assert "Added 0, skipped 2" in capsys.readouterr().out
    feeds.main(["export"])
    assert capsys.readouterr().out == exported.read_text()


def test_daily_digest(tmp_path, capsys):
    now = datetime.now(UTC)
    rss = tmp_path / "test.rss"
    atom = tmp_path / "test.atom"
    rss.write_text(f"""<rss version="2.0"><channel><title>News</title>
    <item><guid isPermaLink="false">one</guid><title>Fresh &lt;script&gt;</title>
    <link>javascript:alert(1)</link><pubDate>{format_datetime(now)}</pubDate>
    <description><![CDATA[<b>Some</b> news]]></description></item>
    <item><title>Old news</title><pubDate>{format_datetime(now-timedelta(days=3))}</pubDate></item>
    <item><title>Undated</title></item></channel></rss>""")
    atom.write_text(
        f"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Journal</title>
    <entry><title>Atom post</title><id>urn:test:1</id><updated>{now.isoformat()}</updated>
    <link href="https://example.org/post"/><author><name>Alice</name></author></entry></feed>"""
    )
    for file in (rss, atom, tmp_path / "missing.xml"):
        feeds.main(["add", str(file)])
    assert feeds.main(["check"]) == 1
    assert feeds.main(["digest"]) == 0
    root = tmp_path / "DATA/csscripts/digests"
    (first,) = root.glob("*.html")
    html = first.read_text()
    assert "2 new posts from 2 feeds" in html
    assert "Old news" not in html and "Undated" not in html
    assert "Fresh &lt;script&gt;" in html and "<script>" not in html
    assert "javascript:" not in html and "Some news" in html
    assert "Atom post" in html and "Alice" in html
    assert "missing.xml" in html.split("Failed feeds")[1]
    capsys.readouterr()
    feeds.main(["digest", "--no-open"])
    assert "No new posts." in capsys.readouterr().out
    assert set(root.iterdir()) == {first, first.with_suffix(".json")}
    rss.write_text(
        rss.read_text().replace(
            "</channel>", "<item><title>Next story</title></item></channel>"
        )
    )
    feeds.main(["digest"])
    second = first.with_stem(first.stem + "-2")
    assert feeds.latest() == second
    html = second.read_text()
    assert html.count("<article>") == 1 and "Next story" in html


def test_validators_and_redirect(tmp_path, monkeypatch):
    calls = []

    def parse(url, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return dict(status=301, href="https://example.org/new", entries=[])
        if len(calls) == 2:
            return dict(status=200, etag="abc", modified="yesterday", entries=[])
        return dict(status=304, entries=[])

    monkeypatch.setitem(sys.modules, "feedparser", SimpleNamespace(parse=parse))
    feeds.main(["add", "https://example.org/old", "--title", "Example"])
    feeds.main(["check", "--update-redirects"])
    feeds.main(["digest"])
    feeds.main(["digest"])
    assert calls[-1] == dict(agent=feeds.AGENT, etag="abc", modified="yesterday")
    state = json.loads((tmp_path / "STATE/csscripts/feeds.json").read_text())
    assert list(state) == ["https://example.org/new"]
    assert state["https://example.org/new"]["etag"] == "abc"
    assert state["https://example.org/new"]["primed"] is True


def test_summary_ignores_scripts_and_styles():
    html = "Before<script>alert(1)</script><style>body { color: red }</style>After"
    assert feeds.summary(html) == "Before After"


def test_digest_style_and_contents():
    groups = [
        (feeds.Feed(folder, "A & B", "https://example.org"), [dict(title="Post")])
        for folder in ("News", "Research")
    ]
    html = feeds.write_digest(groups, []).read_text()
    style = html.split("<style>")[1].split("</style>")[0]
    assert "#2E3440" in style and "#88C0D0" in style and "DM Sans" in style
    assert "http" not in style.lower() and "<link" not in html.lower()
    nav = html.split("<nav")[1].split("</nav>")[0]
    anchors = re.findall(r'href="#([a-z0-9-]+)"', nav)
    assert len(set(anchors)) == 2
    assert nav.count("<small>(1)</small>") == 2
    for anchor in anchors:
        assert f'<details open><summary><h3 id="{anchor}">' in html


def test_schedule():
    job = plistlib.loads(feeds.launchd_plist(8, 15))
    assert job["StartCalendarInterval"] == {"Hour": 8, "Minute": 15}
    assert job["ProgramArguments"] == [
        sys.executable,
        "-m",
        "csscripts",
        "feeds",
        "digest",
        "--scheduled",
    ]
    line = feeds.cron_line(8, 15)
    assert line.startswith("15 8 * * * ")
    assert " -m csscripts feeds digest --scheduled" in line
    assert line.endswith("# csscripts feeds")


def test_help(capsys):
    assert cli.main(["feeds", "--help"]) == 0
    assert "usage: cs feeds" in capsys.readouterr().out
    assert "Reading:" in cli.usage()


def test_render_and_history(tmp_path, monkeypatch, capsys):
    now = datetime.now(UTC)
    entries = [
        dict(
            title="<script>",
            link="javascript:alert(1)",
            published_parsed=now.utctimetuple(),
            summary="<b>Example</b> &amp; more",
            authors=[{"name": "A & B"}],
        ),
        dict(title="Old", published_parsed=(now - timedelta(days=2)).utctimetuple()),
        dict(title="Undated"),
    ]

    def fetch(url, state):
        if url == "broken":
            raise OSError("missing")
        return dict(entries=entries)

    def parse(url, **kwargs):
        return fetch(url, kwargs)

    monkeypatch.setitem(sys.modules, "feedparser", SimpleNamespace(parse=parse))
    for url in ("working", "broken"):
        feeds.main(["add", url, "--title", url])
    assert feeds.main(["digest", "--scheduled"]) == 0
    first = feeds.latest()
    html = first.read_text()
    assert "&lt;script&gt;" in html and "javascript:" not in html
    assert "Old" not in html and "Undated" not in html
    assert "Example &amp; more" in html and "A &amp; B" in html
    assert "broken" in html.split("Failed feeds")[1]
    assert "missing" in capsys.readouterr().out
    feeds.main(["digest"])
    assert feeds.latest() == first
    assert "No new posts." in capsys.readouterr().out
    entries.append(dict(title="New"))
    feeds.main(["digest"])
    assert feeds.latest() == first.with_stem(first.stem + "-2")
    assert '<h4><small class="number">#1</small> New</h4>' in feeds.latest().read_text()
    assert feeds.latest().read_text().count("<article>") == 1


def make_digest():
    return feeds.write_digest(
        [
            (
                feeds.Feed("News", name, "https://example.org"),
                [
                    dict(
                        title=name + " post",
                        link="https://example.org/" + name,
                        authors=[dict(name="A"), dict(name="B")],
                        published_parsed=datetime(
                            2026, 12, 1, tzinfo=UTC
                        ).utctimetuple(),
                    )
                ],
            )
            for name in ("One", "Two")
        ],
        [],
    )


def test_save(tmp_path, capsys):
    path = make_digest()
    assert re.findall(r'<small class="number">#(\d+)</small> ', path.read_text()) == [
        "1",
        "2",
    ]
    assert json.loads(path.with_suffix(".json").read_text()) == [
        dict(
            number=i,
            title=name + " post",
            link="https://example.org/" + name,
            authors="A, B",
            published="2026-12-01",
            feed=name,
        )
        for i, name in enumerate(("One", "Two"), 1)
    ]
    queue = tmp_path / "queue.md"
    for _ in range(2):
        feeds.main(["save", "2", "--to", str(queue)])
    assert (
        queue.read_text().count(
            "| [Two post](<https://example.org/Two>) | A, B | Two |"
        )
        == 1
    )
    assert "Skipped" in capsys.readouterr().out


def test_queue_header(tmp_path):
    make_digest()
    queue = tmp_path / "queue.md"
    feeds.main(["save", "1", "--to", str(queue)])
    assert queue.read_text().splitlines(keepends=True)[:-1] == """# Reading Queue

I save papers and posts from the daily feed digest here, oldest first. Once I have read one, I move it to its topic folder or delete its row.

| Added | Title | Authors | Source |
| --- | --- | --- | --- |
""".splitlines(keepends=True)

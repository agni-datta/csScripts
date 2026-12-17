"""Offline tests for cs note."""

from datetime import date

import pytest

from csscripts import notes
from csscripts.common import ToolError


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for kind in ("CONFIG", "DATA", "STATE"):
        monkeypatch.setenv(f"XDG_{kind}_HOME", str(tmp_path / kind))


@pytest.mark.parametrize(
    "title,expected",
    [
        ("treeMCSP", "tree-mcsp"),
        ("Krajíček's Results", "krajiceks-results"),
        ("...A / B!?", "a-b"),
    ],
)
def test_slug(title, expected):
    assert notes.slug(title) == expected


def create(root, folder):
    notes.main(
        [
            "--root",
            str(root),
            "new",
            "Git",
            "--in",
            folder,
            "--description",
            "Use branches",
            "--no-edit",
        ]
    )


def test_local(tmp_path):
    folder = tmp_path / "tools"
    folder.mkdir()
    index = folder / "README.md"
    table = "| Note | When |\n| --- | --- |\n| Vim | Edit |\n"
    index.write_text(table + "\n" + table)
    create(tmp_path, "tools")
    assert index.read_text() == table + "| [Git](git.md) | Use branches |\n\n" + table
    assert (
        folder / "git.md"
    ).read_text() == f"# Git\n\n> Draft started {date.today()}. We have not checked its claims yet.\n\n"


def test_parent(tmp_path):
    (tmp_path / "subjects/topic-name").mkdir(parents=True)
    index = tmp_path / "subjects/README.md"
    start = (
        "## Topic name\n\n| File | What it is |\n| --- | --- |\n| A | Our notes — A |\n"
    )
    pdf = "| B.pdf | Paper |\n"
    index.write_text(start + pdf)
    create(tmp_path, "subjects/topic-name")
    assert (
        index.read_text()
        == start + "| [git.md](topic-name/git.md) | Our notes — Use branches |\n" + pdf
    )


def test_clash(tmp_path):
    (tmp_path / "GIT.md").touch()
    with pytest.raises(ToolError):
        create(tmp_path, ".")


def test_escape(tmp_path):
    root = tmp_path / "notes"
    root.mkdir()
    (tmp_path / "x").mkdir()
    (root / "outside").symlink_to(tmp_path / "x")
    for folder in ("../x", "outside"):
        with pytest.raises(ToolError):
            create(root, folder)


def test_find(tmp_path, capsys):
    (tmp_path / "a.md").write_text("# One\nTwo ONE\nTwo\n")
    notes.main(["find", "one", "two", "--root", str(tmp_path)])
    assert capsys.readouterr().out == "a.md:2: Two ONE\n"


def test_summary(tmp_path, capsys):
    (tmp_path / "a.md").touch()
    notes.main(["--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert str(tmp_path.resolve()) in out and "1 note" in out and "a.md" in out

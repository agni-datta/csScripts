import pytest

from csscripts import read
from csscripts.common import ToolError


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.delenv("CS_READING_LIST", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    for kind in ("CONFIG", "DATA", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{kind}_HOME", str(tmp_path / kind))


@pytest.mark.parametrize(
    "names,prefix",
    [
        (["J García"], "garcia"),
        (["A Azar", "S Micali"], "azar-micali"),
        (["J García", "B", "C"], "garcia-et-al"),
    ],
)
def test_filename(names, prefix):
    assert (
        read.filename(names, 2012, "Á B C D E F G H I J K")
        == prefix + "-2012-a-b-c-d-e-f-g-h-i-j.pdf"
    )


def test_source():
    assert read.source("https://eprint.iacr.org/2020/123") == (
        "https://eprint.iacr.org/2020/123.pdf",
        "2020",
        "IACR Cryptology ePrint Archive",
    )
    for route in ("abs", "pdf"):
        assert read.source(f"https://arxiv.org/{route}/2310.12345") == (
            "https://arxiv.org/pdf/2310.12345",
            "2023",
            "arXiv",
        )
    assert read.source("https://x.test/a.pdf") == ("https://x.test/a.pdf", None, "")
    assert read.source("https://x.test")[0] is None


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("CS_READING_LIST", str(tmp_path))
    queue = tmp_path / "queue.md"
    monkeypatch.setenv("CS_READING_QUEUE", str(queue))
    queue.write_text(
        "| 2026-01-01 | [A \\| B](<https://eprint.iacr.org/2020/123>) | A X, B Y, C Z | Feed |\n| 2026-01-02 | [Other](https://x.test) | A | Feed |\n"
    )
    topic = tmp_path / "logic"
    topic.mkdir()
    (tmp_path / "README.md").write_text("| [Logic](logic/README.md) | 2 |\n")
    (topic / "README.md").write_text(
        "# Logic\n\n2 papers, oldest first.\n\n| Year | Paper | Authors | Venue | Link |\n| --- | --- | --- | --- | --- |\n| 2020 | Old | X | Y | Z |\n| 2021 | Later | X | Y | Z |\n"
    )
    return topic / "x-et-al-2020-a-b.pdf"


ARGS = ["file", "1", "--topic", "logic"]


def test_file(library, monkeypatch, capsys, tmp_path):
    calls = []

    def download(url, path):
        calls.append(url)
        path.write_bytes(b"%PDF")

    monkeypatch.setattr(read, "download", download)
    read.main([])
    assert "1  2026-01-01  A | B — A X" in capsys.readouterr().out

    def snapshot():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    before = snapshot()
    read.main(ARGS)
    assert library.name in capsys.readouterr().out
    assert not calls and before == snapshot()
    read.main(ARGS + ["--yes"])
    assert library.read_bytes() == b"%PDF"
    body = (library.parent / "README.md").read_text()
    assert body.index("Old") < body.index(library.name) < body.index("Later")
    assert "3 papers" in body and "A X, B Y and C Z" in body
    assert "| 3 |" in (tmp_path / "README.md").read_text()
    assert (tmp_path / "queue.md").read_text() == before[
        tmp_path / "queue.md"
    ].decode().splitlines(True)[1]


def test_refusals(library, monkeypatch):
    monkeypatch.setattr(read, "download", lambda url, path: path.write_bytes(b"html"))
    with pytest.raises(ToolError, match="not a PDF"):
        read.main(ARGS + ["--yes"])
    assert not library.exists()
    library.write_bytes(b"keep")
    with pytest.raises(ToolError, match="already exists"):
        read.main(ARGS + ["--yes"])
    assert library.read_bytes() == b"keep"


def test_refused_download(library, monkeypatch):
    from urllib.error import HTTPError

    def refuse(url, path):
        raise HTTPError(url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(read, "download", refuse)
    with pytest.raises(ToolError, match="refused the download"):
        read.install("https://eprint.iacr.org/2013/258.pdf", library)
    assert not library.exists()

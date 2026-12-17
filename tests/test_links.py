import socket
from urllib.error import URLError

import pytest

from csscripts import links


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.delenv("CS_READING_LIST", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    for kind in ("CONFIG", "DATA", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{kind}_HOME", str(tmp_path / kind))


def test_extract():
    text = """[wiki](https://wiki.test/A_(B)). <https://x.test>
`https://skip.test` https://y.test.,;:)
~~~python
https://skip.test
~~~
```
https://skip.test
```
`span
https://skip.test`
http://localhost http://127.0.0.1 https://example.net"""
    assert list(links.extract(text)) == [
        (1, "https://wiki.test/A_(B)"),
        (1, "https://x.test"),
        (2, "https://y.test"),
    ]


@pytest.mark.parametrize(
    "value,kind",
    [
        (404, "broken"),
        (410, "broken"),
        (URLError(socket.gaierror()), "broken"),
        (ConnectionRefusedError(), "broken"),
        (TimeoutError(), "unverified"),
        (429, "unverified"),
        (403, "unverified"),
        (503, "unverified"),
        (204, "ok"),
    ],
)
def test_status(monkeypatch, value, kind):
    def request(*args):
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(links, "request", request)
    assert links.check("https://site.test", 20)[0] == kind
    assert links.check("https://bad:port", 20)[0] == "broken"


def test_main(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "test.md"
    path.write_text("https://x.test\nhttps://x.test")
    calls = []

    def request(url, method, timeout):
        calls.append(method)
        return 405 if method == "HEAD" else 403

    monkeypatch.setattr(links, "request", request)
    assert links.main([]) == 0
    assert calls == ["HEAD", "GET"]
    out = capsys.readouterr().out
    assert "test.md:1 (+1 more)" in out
    assert "1 links: 0 broken, 1 unverified" in out
    monkeypatch.setattr(links, "request", lambda *args: 404)
    assert links.main([str(path)]) == 1


def test_certificate_errors_are_unverified(monkeypatch):
    import ssl
    from urllib.error import URLError

    from csscripts import links

    def fail(url, method, timeout):
        raise URLError(ssl.SSLCertVerificationError("certificate verify failed"))

    monkeypatch.setattr(links, "request", fail)
    assert links.check("https://example.edu/", 5)[0] == "unverified"


def test_github_404_is_unverified(monkeypatch):
    from urllib.error import HTTPError

    from csscripts import links

    def missing(url, method, timeout):
        raise HTTPError(url, 404, "Not Found", {}, None)

    monkeypatch.setattr(links, "request", missing)
    assert links.check("https://github.com/a/b/releases/tag/x", 5)[0] == "unverified"
    assert links.check("https://example.edu/gone", 5)[0] == "broken"

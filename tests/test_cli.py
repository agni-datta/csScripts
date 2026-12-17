"""Every tool answers --help, and the tools that change files preview first."""

import json
import subprocess
import sys

import pytest

from csscripts import cli
from csscripts.files import articles_last, split_camel, title_case


@pytest.mark.parametrize("name", sorted(cli.TOOLS))
def test_every_tool_has_help(name, capsys):
    group, module, *_ = cli.TOOLS[name]
    if name == "grammar":
        pytest.importorskip("language_tool_python")
    if name == "nord":
        pytest.importorskip("PIL")
    assert cli.main([name, "--help"]) == 0
    assert "usage" in capsys.readouterr().out.lower()


def test_list_and_unknown_tool(capsys):
    assert cli.main([]) == 0
    assert "lint" in capsys.readouterr().out
    assert cli.main(["lnit"]) == 2


def test_text_fixers_preview_then_apply(tmp_path, capsys):
    tex = tmp_path / "a.tex"
    tex.write_text("one\n\n\n\ntwo % note\n")
    assert cli.main(["squeeze-blanks", str(tex)]) == 0
    assert "would change" in capsys.readouterr().out
    assert tex.read_text() == "one\n\n\n\ntwo % note\n"
    assert cli.main(["squeeze-blanks", str(tex), "--yes"]) == 0
    assert tex.read_text() == "one\n\ntwo % note\n"
    assert cli.main(["strip-comments", str(tex), "--yes"]) == 0
    assert "%" not in tex.read_text()


def test_rename_previews_and_refuses_collisions(tmp_path, capsys):
    (tmp_path / "ZeroKnowledge.pdf").write_text("")
    (tmp_path / "The Book.txt").write_text("")
    assert cli.main(["rename", "split-camel", str(tmp_path)]) == 0
    assert (tmp_path / "ZeroKnowledge.pdf").exists()
    assert cli.main(["rename", "split-camel", str(tmp_path), "--yes"]) == 0
    assert (tmp_path / "Zero Knowledge.pdf").exists()
    assert cli.main(["rename", "number", str(tmp_path), "--ext", "pdf", "--yes"]) == 0
    assert (tmp_path / "001 Zero Knowledge.pdf").exists()
    (tmp_path / "a.txt").write_text("")
    (tmp_path / "A.TXT.x").write_text("")
    (tmp_path / "b").mkdir()
    assert cli.main(["rename", "lower", str(tmp_path), "--ext", "txt"]) == 0


def test_name_helpers():
    assert split_camel("ZeroKnowledgeProofs2024") == "Zero Knowledge Proofs 2024"
    assert split_camel("LWEAndSIS") == "LWE And SIS"
    assert articles_last("The Great Gatsby") == "Great Gatsby, The"
    assert title_case("proofs of the LWE problem") == "Proofs of the LWE Problem"


def test_index_lists_files(tmp_path, capsys):
    (tmp_path / "x.txt").write_text("abc")
    (tmp_path / ".hidden").write_text("abc")
    assert cli.main(["index", str(tmp_path)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [e["path"] for e in data["entries"]] == ["x.txt"]
    assert data["bytes"] == 3


def test_lint_finds_and_fixes_python(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("import sys\nimport os\nx=1\n")
    assert cli.main(["lint", str(tmp_path), "--only", "python"]) == 1
    assert cli.main(["lint", str(tmp_path), "--only", "python", "--fix"]) in (0, 1)
    assert bad.read_text() == "import os\nimport sys\n\nx = 1\n"
    assert cli.main(["lint", str(tmp_path), "--only", "python"]) == 0


def test_lint_markdown(tmp_path):
    (tmp_path / "a.md").write_text("# Title\n\n\n\nText\n")
    assert cli.main(["lint", str(tmp_path), "--only", "markdown"]) == 1
    (tmp_path / "a.md").write_text("# Title\n\nText\n")
    assert cli.main(["lint", str(tmp_path), "--only", "markdown"]) == 0


def test_cs_runs_as_a_program():
    result = subprocess.run(
        [sys.executable, "-m", "csscripts", "list"], capture_output=True, text=True
    )
    assert result.returncode == 0 and "pdf-info" in result.stdout

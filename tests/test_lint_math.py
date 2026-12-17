"""Tests for the check of display math in Markdown."""

from csscripts.lint import math_problems


def check(tmp_path, text):
    path = tmp_path / "note.md"
    path.write_text(text)
    return [line.split(": MATH: ")[1] for line in math_problems(path)]


def test_clean_math(tmp_path):
    text = "# Note\n\nInline $x_i$ and\n\n$$\na_i\n= b^*\n$$\n"
    assert check(tmp_path, text) == []


def test_formatter_damage(tmp_path):
    text = "$$\nA\n\n=\n- B\n1. C\n# D\nx\\_i\n$$\nand $y\\*z$\n"
    assert check(tmp_path, text) == [
        "a blank line inside $$ math",
        "a lone = or - inside $$ math",
        "a math line that reads as a list item or heading",
        "a math line that reads as a list item or heading",
        "a math line that reads as a list item or heading",
        "an escaped \\_ or \\* in math",
        "an escaped \\_ or \\* in math",
    ]


def test_code_and_unclosed(tmp_path):
    assert check(tmp_path, "```\n$$\n\n```\n") == []
    assert check(tmp_path, "text\n$$\nx\n") == ["$$ is never closed"]

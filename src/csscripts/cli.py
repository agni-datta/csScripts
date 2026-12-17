"""The cs command: one entry point for every tool, listed by `cs` or `cs list`."""

from __future__ import annotations

import importlib
import sys

from . import __version__
from .common import ToolError

# name: (group, module, function, one-line help, takes argv)
# Older tools read sys.argv themselves, so cs hands them their arguments there.
TOOLS = {
    "lint": (
        "Check",
        "lint",
        "main",
        "lint Python, LaTeX, Markdown and Rust files (--fix rewrites)",
        True,
    ),
    "british": (
        "Check",
        "british",
        "main",
        "list British spellings in LaTeX files",
        False,
    ),
    "links": ("Check", "links", "main", "check external Markdown links", True),
    "spelling": ("Check", "spelling", "main", "spell-check LaTeX files", False),
    "grammar": (
        "Check",
        "grammar",
        "main",
        "grammar-check LaTeX files with LanguageTool (needs the grammar extra)",
        False,
    ),
    "join-lines": (
        "Text",
        "textfix",
        "join-lines",
        "join hard-wrapped lines into one line per paragraph",
        True,
    ),
    "squeeze-blanks": (
        "Text",
        "textfix",
        "squeeze-blanks",
        "collapse runs of blank lines",
        True,
    ),
    "strip-comments": (
        "Text",
        "textfix",
        "strip-comments",
        "remove % comments from LaTeX files",
        True,
    ),
    "pdf-info": (
        "PDF",
        "pdf",
        "info",
        "show metadata and fonts, flag fonts that are not embedded",
        True,
    ),
    "pdf-linearize": (
        "PDF",
        "pdf",
        "linearize",
        "linearise PDFs for fast web view (qpdf)",
        True,
    ),
    "pdf-sign": ("PDF", "pdf", "sign", "write detached GPG signatures", True),
    "pdf-to-eps": ("PDF", "pdf", "to_eps", "convert PDFs to EPS (Ghostscript)", True),
    "ps-to-pdf": (
        "PDF",
        "pdf",
        "ps_to_pdf",
        "convert PostScript to PDF (Ghostscript)",
        True,
    ),
    "rename": (
        "Files",
        "files",
        "rename",
        "rename files or folders: number, case, split-camel, articles-last",
        True,
    ),
    "index": ("Files", "files", "index", "write a JSON index of a folder", True),
    "extensions": (
        "Files",
        "extensions",
        "main",
        "find files with doubled, wrong-case or missing extensions",
        False,
    ),
    "compress": (
        "Files",
        "compress",
        "main",
        "compress a folder into a .7z archive (7-Zip)",
        False,
    ),
    "nfo": ("Files", "nfo", "main", "rename .nfo files to match their video", False),
    "read": ("Reading", "read", "main", "list and file queued papers", True),
    "note": ("Reading", "notes", "main", "create and find notes in csNotes", True),
    "feeds": (
        "Reading",
        "feeds",
        "main",
        "read RSS and Atom feeds and write a daily digest",
        True,
    ),
    "nord": (
        "Images",
        "nord",
        "main",
        "recolour an image with the Nord palette (needs the image extra)",
        False,
    ),
}


def usage() -> str:
    lines = [
        f"cs {__version__}: small command-line tools for papers, PDFs and files.",
        "",
        "usage: cs TOOL [ARGS...]    cs TOOL --help    cs list",
        "",
    ]
    width = max(map(len, TOOLS))
    group = None
    for name, (section, _, _, text, _) in TOOLS.items():
        if section != group:
            lines.append(f"{section}:")
            group = section
        lines.append(f"  {name:<{width}}  {text}")
    lines += [
        "",
        "Tools that change files show what they would do first; add --yes (or --fix for lint) to apply.",
    ]
    return "\n".join(lines)


def resolve(name: str):
    group, module_name, attribute, _, takes_argv = TOOLS[name]
    module = importlib.import_module(f"csscripts.{module_name}")
    if module_name == "textfix":
        return module.make_main(attribute), True
    return getattr(module, attribute), takes_argv


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in {"list", "-h", "--help", "help"}:
        print(usage())
        return 0
    if argv[0] in {"--version", "-V"}:
        print(f"cs {__version__}")
        return 0
    name, rest = argv[0], argv[1:]
    if name not in TOOLS:
        close = [t for t in TOOLS if t.startswith(name[:3])]
        print(
            f"cs: no tool named {name!r}."
            + (f" Did you mean {', '.join(close)}?" if close else " Run `cs list`."),
            file=sys.stderr,
        )
        return 2
    try:
        function, takes_argv = resolve(name)
    except ImportError as error:
        print(
            f"cs {name}: a dependency is missing ({error.name}). Install csScripts with its extras, as the README explains.",
            file=sys.stderr,
        )
        return 1
    try:
        if takes_argv:
            result = function(rest)
        else:
            saved = sys.argv
            sys.argv = [f"cs {name}", *rest]
            try:
                result = function()
            finally:
                sys.argv = saved
    except ToolError as error:
        print(f"cs {name}: {error}", file=sys.stderr)
        return 1
    except SystemExit as exit_:
        return (
            exit_.code
            if isinstance(exit_.code, int)
            else (0 if exit_.code is None else 1)
        )
    except KeyboardInterrupt:
        print(f"\ncs {name}: stopped.", file=sys.stderr)
        return 130
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    raise SystemExit(main())

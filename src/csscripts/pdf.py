"""PDF tools: inspect, linearise, sign and convert with qpdf, gpg and Ghostscript."""

from __future__ import annotations

import argparse
from pathlib import Path

from .common import ToolError, require, run, walk


def _pdfs(paths: list[str]) -> list[Path]:
    found = list(walk(paths, {".pdf"}))
    if not found:
        raise ToolError("No PDF files found.")
    return found


def info(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs pdf-info",
        description="Show a PDF's metadata, page count and fonts, and flag fonts that are not embedded.",
    )
    parser.add_argument("paths", nargs="+", metavar="PDF", help="PDF files or folders")
    args = parser.parse_args(argv)
    from pypdf import PdfReader

    problems = 0
    for path in _pdfs(args.paths):
        reader = PdfReader(path)
        meta = reader.metadata or {}
        print(f"{path}\n  pages     {len(reader.pages)}")
        for key in ("/Title", "/Author", "/Creator", "/Producer", "/CreationDate"):
            if meta.get(key):
                print(f"  {key[1:].lower():<9} {meta[key]}")
        fonts: dict[str, bool] = {}
        for page in reader.pages:
            resources = page.get("/Resources") or {}
            for font in (resources.get("/Font") or {}).values():
                font = font.get_object()
                name = str(font.get("/BaseFont", "?")).lstrip("/")
                descriptor = font.get("/FontDescriptor")
                if descriptor is None and "/DescendantFonts" in font:
                    descriptor = (
                        font["/DescendantFonts"][0].get_object().get("/FontDescriptor")
                    )
                descriptor = descriptor.get_object() if descriptor is not None else {}
                embedded = any(
                    k in descriptor for k in ("/FontFile", "/FontFile2", "/FontFile3")
                )
                fonts[name] = (
                    fonts.get(name, False)
                    or embedded
                    or font.get("/Subtype") == "/Type3"
                )
        for name, embedded in sorted(fonts.items()):
            print(f"  font      {name}{'' if embedded else '  NOT EMBEDDED'}")
            problems += not embedded
    return 1 if problems else 0


def linearize(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs pdf-linearize",
        description="Linearise PDFs with qpdf so viewers can show the first page before the whole file arrives.",
    )
    parser.add_argument("paths", nargs="+", metavar="PDF", help="PDF files or folders")
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="rewrite the files instead of listing them",
    )
    args = parser.parse_args(argv)
    qpdf = require(
        "qpdf", "Install it with `brew install qpdf` or your package manager."
    )
    for path in _pdfs(args.paths):
        if run([qpdf, "--check-linearization", str(path)]).returncode == 0:
            print(f"already linear  {path}")
        elif not args.yes:
            print(f"would linearise {path}")
        else:
            result = run([qpdf, "--linearize", "--replace-input", str(path)])
            if result.returncode not in (0, 3):  # 3 means warnings only
                raise ToolError(f"qpdf failed on {path}: {result.stderr.strip()}")
            print(f"linearised      {path}")
    if not args.yes:
        print("Run the same command with --yes to rewrite them.")
    return 0


def sign(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs pdf-sign",
        description="Write a detached GPG signature FILE.pdf.sig next to each PDF.",
    )
    parser.add_argument("paths", nargs="+", metavar="PDF", help="PDF files or folders")
    parser.add_argument("--key", help="GPG key ID or email (default: your default key)")
    parser.add_argument(
        "--force", action="store_true", help="replace existing signatures"
    )
    args = parser.parse_args(argv)
    gpg = require(
        "gpg", "Install GnuPG with `brew install gnupg` or your package manager."
    )
    for path in _pdfs(args.paths):
        signature = path.with_suffix(path.suffix + ".sig")
        if signature.exists() and not args.force:
            print(f"exists  {signature}")
            continue
        command = [gpg, "--batch", "--yes", "--detach-sign", "--output", str(signature)]
        if args.key:
            command += ["--local-user", args.key]
        result = run(command + [str(path)], capture=False)
        if result.returncode:
            raise ToolError(f"gpg could not sign {path}.")
        print(f"signed  {path}")
    print("Check a signature with `gpg --verify FILE.pdf.sig FILE.pdf`.")
    return 0


def _ghostscript(device_args: list[str], source: Path, target: Path) -> None:
    gs = require(
        "gs",
        "Install Ghostscript with `brew install ghostscript` or your package manager.",
    )
    result = run(
        [
            gs,
            "-q",
            "-dNOPAUSE",
            "-dBATCH",
            "-dSAFER",
            *device_args,
            f"-sOutputFile={target}",
            str(source),
        ]
    )
    if result.returncode:
        raise ToolError(f"Ghostscript failed on {source}: {result.stderr.strip()}")
    print(f"wrote {target}")


def to_eps(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs pdf-to-eps",
        description="Convert each PDF to an EPS file next to it with Ghostscript.",
    )
    parser.add_argument("paths", nargs="+", metavar="PDF", help="PDF files or folders")
    parser.add_argument(
        "--force", action="store_true", help="replace existing EPS files"
    )
    args = parser.parse_args(argv)
    for path in _pdfs(args.paths):
        target = path.with_suffix(".eps")
        if target.exists() and not args.force:
            print(f"exists {target}")
            continue
        _ghostscript(["-sDEVICE=eps2write"], path, target)
    return 0


def ps_to_pdf(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs ps-to-pdf",
        description="Convert PostScript files to PDF with embedded, subset fonts (prepress quality).",
    )
    parser.add_argument("paths", nargs="+", metavar="PS", help=".ps files or folders")
    parser.add_argument(
        "--force", action="store_true", help="replace existing PDF files"
    )
    args = parser.parse_args(argv)
    found = list(walk(args.paths, {".ps", ".eps"}))
    if not found:
        raise ToolError("No PostScript files found.")
    for path in found:
        target = path.with_suffix(".pdf")
        if target.exists() and not args.force:
            print(f"exists {target}")
            continue
        _ghostscript(
            [
                "-sDEVICE=pdfwrite",
                "-dPDFSETTINGS=/prepress",
                "-dEmbedAllFonts=true",
                "-dSubsetFonts=true",
            ],
            path,
            target,
        )
    return 0

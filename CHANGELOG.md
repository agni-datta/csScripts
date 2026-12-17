# Changelog

## Version 2.2.0—2026-12-17

### Additions

- `cs links` checks the web links in Markdown files.
- `cs note find --pdf` also searches the pages of PDFs in the notes and the reading list.
- `cs read` files a paper from the reading queue in its topic folder.
- `cs lint` reports display math that Markdown would misread.
- We use `cs note` to create, index and search Markdown notes in csNotes.
- We number posts in each digest so we can save them to our reading queue with `cs feeds save`.

### Changes

- `cs lint` reads YAML front matter and lets files in `templates` folders start below the top heading. It no longer reports issues with emphasis style or ChkTeX warning 3.

## Version 2.1.0—2026-12-17

### Additions

- Use `cs feeds` to import OPML subscriptions, check RSS and Atom feeds and schedule a daily HTML digest.

## Version 2.0.0—2026-12-17

### Breaking Changes

- One command, `cs`, replaces the separate `cs-*` commands and the interactive launcher `script_launcher.py`.
- We moved the Python package from `scripts/` to `src/csscripts/`.
- csScripts now requires Python 3.11 or later.
- We removed the LaTeX cleaners and generators, the book generator and the code formatters.
- We removed file search, `fileops`, the mirror shell, the Chocolatey installer, GNOME templates and package housekeeping tools.
- We removed the Git reset, squash and submodule tools and the repository tracker.
- Use `cs rename articles-last` in place of the directory renamer.

### Additions

- We added `cs lint` with black, isort, ChkTeX, PyMarkdown, rustfmt and Clippy.
- Every tool that changes files now previews the changes before you apply them with `--yes` or, for `cs lint`, `--fix`.
- We rewrote the PDF and rename tools to accept command-line arguments instead of prompting for input.
- We added tests for every tool's `--help` output and run the tests in CI on Ubuntu and macOS.

## Version 1.1.0—2026-04-21

- Commands took hyphenated names, `pyproject.toml` replaced `setup.py`, and the British spelling, grammar and spelling checks became working command-line tools with tests.

## Version 1.0.0—2025-07-17

- First release, a collection of separate scripts for LaTeX, PDF and file chores.

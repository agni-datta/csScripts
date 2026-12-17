# csScripts

csScripts is one command, `cs`, that runs small tools for papers, PDFs and files.
Run `cs` to list the tools or `cs TOOL --help` for help with one tool.

Tools that change files show a preview and leave the files alone until you add `--yes`.
For `cs lint`, use `--fix` to apply the changes.

## Install

Run this command from the cloned repository with Python 3.11 or later.

```sh
uv tool install --editable .
```

This puts `cs` on your `PATH` so you can use it from any folder in future sessions.
The command installs csScripts, black, isort and PyMarkdown together in an isolated environment.

For `cs grammar`, install the `grammar` extra and make sure Java is available for LanguageTool.
For `cs nord`, install the `image` extra.

```sh
uv tool install --editable '.[grammar]'
uv tool install --editable '.[image]'
```

Some tools need programs that you install separately.
If a program is missing, the tool names it and explains how to install it.

| Program | Used by | Install |
| --- | --- | --- |
| ChkTeX | `cs lint` (LaTeX) | Included in TeX Live |
| cargo, rustfmt, Clippy | `cs lint` (Rust) | rustup or `brew install rust` |
| qpdf | `cs pdf-linearize` | `brew install qpdf` |
| Ghostscript | `cs pdf-to-eps`, `cs ps-to-pdf` | `brew install ghostscript` |
| GnuPG | `cs pdf-sign` | `brew install gnupg` |
| 7-Zip | `cs compress` | `brew install sevenzip` |

## Linting

Run `cs lint` to check the current folder or `cs lint PATH...` to check specific files or folders.
To limit the checks, add `--only` followed by one or more of `python`, `latex`, `markdown` and `rust`.

```sh
cs lint
cs lint paper/ --only latex
```

When we search subfolders, we skip `.git`, virtual environments, `node_modules` and build output in `target`, `build` and `dist`.
Use `--fix` to let black, isort, PyMarkdown and rustfmt rewrite files.

| Kind | Files | Checker | Notes |
| --- | --- | --- | --- |
| Python | `.py` | isort (black profile), then black | Both use the project's `pyproject.toml` settings. |
| LaTeX | `.tex` | ChkTeX | Reports only. We use the project's `.chktexrc` when present. Otherwise we mute warnings 1, 3, 8, 12, 13, 24, 36 and 44 because they flag correct LaTeX far more often than mistakes. We skip `.sty` files because they contain package code rather than prose. |
| Markdown | `.md` | PyMarkdown | We allow long lines (`md013`) and inline HTML (`md033`), and we skip the emphasis style (`md049`) because it reads subscripts in math as emphasis. We read YAML front matter as metadata, not as a heading, and a file in a `templates` folder may start below the top heading level because it is part of another file. |
| Rust | `.rs` | rustfmt and Clippy | We run `cargo fmt` and `cargo clippy -D warnings` in each crate. For standalone `.rs` files we run only rustfmt. |

The command exits with status 1 when anything needs attention, so you can use it in CI and Git hooks.

## Markdown links

The command `cs links` checks every web link in the Markdown files under the current folder, or under the files and folders that you name, as in `cs links README.md docs`. It skips code, checks each address once and prints the first place where a broken or doubtful link appears. A page that is gone (404 or 410) or a host that no longer exists counts as broken, and only then does the command exit with status 1. GitHub is the exception, because it answers 404 for private repositories as well. Sites that block scripts or have certificate trouble often answer 401, 403 or 429, so we list those as unverified and leave the verdict to you. The options `--workers` (8 by default) and `--timeout` (20 seconds) tune the speed.

## Notes

We use `cs note new` to create a Markdown note and add it to the folder index.
With `cs note find`, we find lines that contain all the search words.
We look for notes in the folder given by `--root`, then in `CS_NOTES`, then in `~/Drive/Repositories/Knowledge/csNotes`.

```sh
cs note new "Lattice Reduction" --in subjects/lattices --description "Bases, LLL and BKZ"
cs note find git branches
cs note find --pdf --open rational proofs
```

A search reads the `.tex` notes as well. With `--pdf`, it also covers every page of the PDFs in the notes and in the reading list, and it prints the file, the page and a short snippet. The text comes from `pdftotext` (part of Poppler, `brew install poppler`), and a cache in `~/.cache/csscripts/pdf-text/` makes every search after the first one fast. Results stop at 200. Together with `--open`, a PDF that you pick in `fzf` opens in the system viewer.

## Feeds

Import your subscriptions from an OPML file and check that the feeds work.
By default, `cs feeds` saves subscriptions in `~/.config/csscripts/feeds.opml` and reading history in `~/.local/state/csscripts/feeds.json`.
It writes a dated HTML file in `~/.local/share/csscripts/digests/` whenever it finds new posts.
The digest uses the Nord palette and DM Sans when installed (`brew install --cask font-dm-sans`), falling back to the system font.
We number posts from 1 in the order they appear in each digest.
We use `cs feeds save 2 5` to add posts 2 and 5 from the latest digest to our reading queue.
The daily job posts a notification and opens the digest in your browser.

```sh
cs feeds import ~/Downloads/subscriptions.opml
cs feeds check
cs feeds digest
cs feeds schedule on --at 08:00
```

## Reading list

Once a paper from the queue is read, `cs read` files it in the reading list. On its own, the command lists the queue by number. The reading list is found through `--root`, then `CS_READING_LIST`, then `~/Drive/Repositories/Knowledge/csResearch`, and the queue through `--queue` or `CS_READING_QUEUE`.

```sh
cs read
cs read file 2 --topic zero-knowledge-proofs
cs read file 2 --topic zero-knowledge-proofs --yes
```

Without `--yes`, the command only shows the file name, the new row of the topic table and the queue row that it would remove. For ePrint and arXiv links it works out the PDF, the year and the venue by itself, while other links need `--pdf` (a URL or a local file) and perhaps `--year` and `--venue`. Some sites, ePrint among them, refuse downloads by scripts, so save the PDF in the browser and pass its path with `--pdf`. With `--yes`, the PDF goes into the topic folder, the row goes in by year, both paper counts go up and the queue row disappears.

## Tools

### Check

| Tool | What it does |
| --- | --- |
| `links` | Check external links in Markdown files. |
| `lint` | Check Python, LaTeX, Markdown and Rust files. |
| `british` | List British spellings in LaTeX files for venues that require American English. |
| `spelling` | Check spelling in LaTeX files. |
| `grammar` | Check grammar with LanguageTool (requires the `grammar` extra). |

### Text

| Tool | What it does |
| --- | --- |
| `join-lines` | Put each paragraph on one line. |
| `squeeze-blanks` | Reduce consecutive blank lines to one in `.tex`, `.md`, `.txt` and `.bib` files. |
| `strip-comments` | Remove LaTeX `%` comments and keep escaped percent signs (`\%`). |

### PDF

| Tool | What it does |
| --- | --- |
| `pdf-info` | Show metadata, page count and fonts. Flag fonts that are not embedded and exit with status 1, since publishers reject PDFs with these fonts. |
| `pdf-linearize` | Use qpdf to prepare a PDF for fast web viewing. |
| `pdf-sign` | Create a detached GPG signature named `FILE.pdf.sig`. |
| `pdf-to-eps` | Convert PDF to EPS. |
| `ps-to-pdf` | Convert PostScript to PDF with prepress settings and embedded fonts. |

### Files

| Tool | What it does |
| --- | --- |
| `rename` | Rename files with `number`, `lower`, `upper`, `title`, `split-camel` or `articles-last`. Use `--ext` to filter by extension and `--folders` for folders. Refuse any rename that would cause a name collision. |
| `index` | List files in JSON with each file's size and modification time. |
| `extensions` | Find doubled or missing extensions and extensions with the wrong case. |
| `compress` | Create a `.7z` archive. |
| `nfo` | Rename each `.nfo` file to match its video. |

### Reading

| Tool | What it does |
| --- | --- |
| `note` | Create Markdown notes and search notes and PDFs. |
| `read` | List queued papers and file them by topic. |
| `feeds` | Read RSS and Atom feeds and write a daily digest. |

### Images

| Tool | What it does |
| --- | --- |
| `nord` | Recolour images with the Nord palette (requires the `image` extra). |

## Examples

```sh
cs pdf-info paper.pdf                             # Check the fonts
cs join-lines sections/                           # Preview paragraph changes
cs join-lines sections/ --yes                     # Apply those changes
cs rename split-camel ~/Downloads/papers --ext pdf # Preview new PDF names
cs lint --fix                                     # Apply available fixes
```

## Development

Run `uv run --extra dev pytest` to run the tests locally.
In CI, we run the tests on Ubuntu and macOS.
We also run `cs lint` on this repository and check that every tool responds to `--help`.

To add a tool, write a module in `src/csscripts/` with a `main(argv)` function that uses `argparse`.
Register the tool in the `TOOLS` collection in `src/csscripts/cli.py`.

## What changed in 2.0

We removed the separate `cs-*` commands, the interactive launcher and many one-off scripts.
We moved LaTeX cleanup and scaffolding to csLaTeXMCP and package backups to csBackup.
We removed the Git reset, squash and push, and submodule tools because they rewrite history.
You can still find the code for the removed tools in the Git history.

## License

MIT. See [LICENSE](LICENSE).

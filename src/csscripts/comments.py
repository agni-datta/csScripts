"""Remove LaTeX ``%`` comments while keeping escaped ``\\%``.

Run it as ``cs strip-comments FILE...``; it previews a diff unless you pass ``--yes``.
"""

import re
from pathlib import Path

_COMMENT_RE: re.Pattern[str] = re.compile(r"(?<!\\)(?:\\\\)*%")


class CommentRemover:
    """Strips LaTeX % comments from source files.

    Handles escaped percent signs (\\%) correctly and removes lines that
    are comment-only (no code before the %).
    """

    def process(self, content: str) -> str:
        """Remove LaTeX comments from content.

        Args:
            content: Full LaTeX file text.

        Returns:
            Content with comment text stripped, trailing newline preserved.
        """
        result: list[str] = []
        for line in content.splitlines():
            match = _COMMENT_RE.search(line)
            if match:
                code_part = line[: match.start()]
                if code_part.strip():
                    result.append(code_part.rstrip())
            else:
                result.append(line)
        return "\n".join(result) + "\n"

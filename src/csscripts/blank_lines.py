"""Collapse runs of blank lines into one blank line.

Run it as ``cs squeeze-blanks FILE...``; it previews a diff unless you pass ``--yes``.
"""

from pathlib import Path


class BlankLineCollapser:
    """Collapses runs of blank lines to exactly one blank line.

    Also strips leading and trailing blank lines from the file.
    """

    def process(self, content: str) -> str:
        """Collapse consecutive blank lines in content.

        Args:
            content: Full file text.

        Returns:
            Cleaned text with at most one consecutive blank line,
            trailing newline preserved.
        """
        lines = content.splitlines()
        result: list[str] = []
        last_blank = False

        for line in lines:
            blank = not line.strip()
            if blank:
                if not last_blank:
                    result.append("")
                last_blank = True
            else:
                result.append(line)
                last_blank = False

        while result and not result[0]:
            result.pop(0)
        while result and not result[-1]:
            result.pop()

        return "\n".join(result) + "\n"

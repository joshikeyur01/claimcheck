"""The small amount of Markdown structure claimcheck needs: tables, cells, line numbers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .compare import MINUS

_DELIM = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_COMMENT = re.compile(r"<!--.*?-->", re.S)


@dataclass(frozen=True)
class Row:
    cells: tuple[str, ...]
    line: int


@dataclass(frozen=True)
class Table:
    header: tuple[str, ...]
    rows: tuple[Row, ...]
    section: str
    preamble: str
    line: int

    @property
    def context(self) -> str:
        """The text a table claim's ``anchor`` is matched against."""
        return "\n".join([self.section, self.preamble, " | ".join(self.header)])


def split_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells = re.split(r"(?<!\\)\|", stripped)
    return [c.strip().replace("\\|", "|") for c in cells]


def parse_tables(text: str) -> list[Table]:
    """Every pipe table, tagged with the heading above it and the prose in between.

    Fenced code blocks are skipped, so example tables inside ```` ``` ```` never count.
    """
    lines = text.splitlines()
    tables: list[Table] = []
    section = ""
    since_heading: list[str] = []
    fence: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            i += 1
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fence = stripped[:3]
            i += 1
            continue
        if re.match(r"^#{1,6}\s", line):
            section = stripped
            since_heading = []
            i += 1
            continue
        is_table = stripped.startswith("|") and i + 1 < len(lines) and bool(_DELIM.match(lines[i + 1]))
        if not is_table:
            since_heading.append(line)
            i += 1
            continue
        header = tuple(split_row(line))
        start = i
        i += 2
        rows: list[Row] = []
        while i < len(lines) and lines[i].strip().startswith("|"):
            rows.append(Row(cells=tuple(split_row(lines[i])), line=i + 1))
            i += 1
        tables.append(Table(header, tuple(rows), section, "\n".join(since_heading), start + 1))
        since_heading = []
    return tables


def clean(cell: str) -> str:
    """A cell as a reader sees it: no comments, emphasis, code ticks, arrows or notes.

    Parenthetical notes go too: ``17.37 (best)`` is a value plus commentary.
    """
    out = _COMMENT.sub(" ", cell)
    out = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", out)  # [text](link) -> text
    out = re.sub(r"\((?:[^()]*)\)", " ", out)
    for mark in ("**", "__", "*", "`", "\u2193", "\u2191", "~~"):
        out = out.replace(mark, " ")
    out = out.replace(MINUS, "-")
    return " ".join(out.split())


def flexible_space(pattern: str) -> str:
    """Let each literal space in a regex match any whitespace run, newlines included.

    Docs are hard-wrapped. Without this, re-wrapping a paragraph silently unguards the
    number in it, which is exactly the failure claimcheck exists to prevent. Escaped
    spaces and spaces inside character classes are left alone.
    """
    out: list[str] = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern):
            out.append(pattern[i : i + 2])
            i += 2
            continue
        if c == "[":
            end = pattern.find("]", i + 1)
            end = len(pattern) if end == -1 else end + 1
            out.append(pattern[i:end])
            i = end
            continue
        out.append(r"\s+" if c == " " else c)
        i += 1
    return "".join(out)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def strip_fences(text: str) -> str:
    """Blank out fenced code blocks, keeping line numbers, so examples are not checked."""
    out: list[str] = []
    fence: str | None = None
    for line in text.split("\n"):
        stripped = line.strip()
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            out.append("")
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fence = stripped[:3]
            out.append("")
            continue
        out.append(line)
    return "\n".join(out)

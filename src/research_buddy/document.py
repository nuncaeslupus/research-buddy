"""The one parser of a v2 document's structure.

Every command asks a `Document` where things are: fenced code, HTML comments,
`<!-- @kind: NAME -->` markers, sections, entries, table rows. No other module may
match those itself (`tests/test_document.py` checks), so commands can't disagree
about what a file contains.

Positions are 0-based indexes into `Document.lines`; joining `lines` with newlines
gives the source back, so an edit that replaces a line range leaves the rest as is.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from functools import cached_property
from typing import NamedTuple

FRAMEWORK_START = "<!-- @anchor: framework.core -->"
FRAMEWORK_END = "<!-- @end: framework.reference -->"

_FENCE_RE = re.compile(r"`{3,}|~{3,}")
# As in Markdown, a comment starts at the start of a line and ends with the line that
# holds its `-->`; a `<!--` anywhere else is text.
_OPEN_COMMENT_RE = re.compile(r" {0,3}<!--(?!.*-->)")
_LIST_ITEM_RE = re.compile(r"\s*([-*+]|\d+[.)])\s")
_MARKER_RE = re.compile(r"^\s*<!-- @(anchor|end|rule|da|session):\s*(\S+)\s*-->\s*$")
_SEPARATOR_ROW_RE = re.compile(r"\|(\s*:?-+:?\s*\|)*\s*:?-+:?\s*\|?")


_WRAPPER_RE = re.compile(r"<[^<>]*>|\*\*")
_LINK_RE = re.compile(r"\[([^\[\]]*)\]\([^()]*\)")


class Marker(NamedTuple):
    line: int
    kind: str  # anchor | end | rule | da | session
    name: str


class Row(NamedTuple):
    line: int
    cells: list[str]
    header: list[str]

    @property
    def id(self) -> str:
        """The first cell without HTML tags, bold or the link around it."""
        return _LINK_RE.sub(r"\1", _WRAPPER_RE.sub("", self.cells[0])).strip()


class Fence(NamedTuple):
    line: int
    opener: str


def parse_marker(line: str) -> tuple[str, str] | None:
    """`(kind, name)` of a line holding only a `<!-- @kind: NAME -->` marker."""
    m = _MARKER_RE.match(line)
    return (m[1], m[2]) if m else None


def is_separator_row(line: str) -> bool:
    return bool(_SEPARATOR_ROW_RE.fullmatch(line.strip()))


def split_row(line: str) -> list[str]:
    """Cells of a table row; an escaped pipe (`\\|`) doesn't end a cell."""
    inner = line.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", inner)]


class Document:
    """A source text (or a part of one) and where its structure is."""

    def __init__(self, source: str | Sequence[str]) -> None:
        self.lines = source.split("\n") if isinstance(source, str) else list(source)
        self.in_fence: list[bool] = []  # per line: part of a fenced code block
        self.in_comment: list[bool] = []  # per line: starts inside an HTML comment
        self.unclosed_fence: Fence | None = None
        self._scan()

    def _scan(self) -> None:
        fence: Fence | None = None
        comment = in_list = False
        for i, line in enumerate(self.lines):
            stripped = line.strip()
            if not fence and stripped and (not line[0].isspace() or _LIST_ITEM_RE.match(line)):
                in_list = bool(_LIST_ITEM_RE.match(line))
            # Four spaces in, a fence is itself code, unless a list item holds it.
            indented = line.expandtabs(4).startswith("    ") and not in_list
            self.in_comment.append(comment)
            if fence:
                self.in_fence.append(True)
                # A closer repeats the opener's character, at least as many times.
                if len(stripped) >= len(fence.opener) and not stripped.strip(fence.opener[0]):
                    fence = None
            elif not comment and not indented and (m := _FENCE_RE.match(stripped)):
                self.in_fence.append(True)
                fence = Fence(i, m[0])
            else:
                self.in_fence.append(False)
                comment = "-->" not in line if comment else bool(_OPEN_COMMENT_RE.match(line))
        self.unclosed_fence = fence

    # ── frontmatter ────────────────────────────────────────────────────────

    @cached_property
    def frontmatter_end(self) -> int | None:
        """Line of the closing `---`, or None without a (closed) frontmatter."""
        if self.lines[0].rstrip() != "---":
            return None
        closers = (i for i, line in enumerate(self.lines) if i and line.rstrip() == "---")
        return next(closers, None)

    # ── markers, sections, entries ─────────────────────────────────────────

    @cached_property
    def markers(self) -> list[Marker]:
        """Live markers: alone on their line and outside fenced code."""
        return [
            Marker(i, *found)
            for i, line in enumerate(self.lines)
            if not self.in_fence[i] and (found := parse_marker(line))
        ]

    def names(self, *kinds: str) -> set[str]:
        return {m.name for m in self.markers if m.kind in kinds}

    def _span(self, anchor: str, end: str) -> tuple[int, int] | None:
        start = next((m.line for m in self.markers if m[1:] == ("anchor", anchor)), None)
        if start is None:
            return None
        closers = (m.line for m in self.markers if m.line > start and m[1:] == ("end", end))
        stop = next(closers, None)
        return None if stop is None else (start, stop)

    def section_span(self, name: str) -> tuple[int, int] | None:
        """Lines of the section's `@anchor` and `@end` markers."""
        return self._span(name, name)

    @cached_property
    def framework_span(self) -> tuple[int, int] | None:
        return self._span("framework.core", "framework.reference")

    def section_text(self, name: str) -> str | None:
        """What lies between a section's markers, from newline to newline."""
        span = self.section_span(name)
        if span is None:
            return None
        return "\n" + "".join(f"{line}\n" for line in self.lines[span[0] + 1 : span[1]])

    def section(self, name: str) -> Document:
        """The section's contents as a document of its own; empty if there is none."""
        return Document(self.section_text(name) or "")

    def replace(self, start: int, stop: int, new_lines: Sequence[str]) -> str:
        """The text with lines `start` up to (not including) `stop` replaced."""
        return "\n".join([*self.lines[:start], *new_lines, *self.lines[stop:]])

    def entries(self, kind: str) -> dict[str, list[str]]:
        """`{id: lines}` of each `@rule` / `@da` / `@session`, up to the next marker."""
        found: dict[str, list[str]] = {}
        stops = [*(m.line for m in self.markers[1:]), len(self.lines)]
        for marker, stop in zip(self.markers, stops, strict=False):
            if marker.kind == kind:
                found.setdefault(marker.name, self.lines[marker.line + 1 : stop])
        return found

    def subsections(self) -> list[tuple[str, list[str]]]:
        """`(heading, lines)` of each H3, in order."""
        found: list[tuple[str, list[str]]] = []
        for i, line in enumerate(self.lines):
            if line.startswith("### ") and not self.in_fence[i]:
                found.append((line[4:].strip(), []))
            elif found:
                found[-1][1].append(line)
        return found

    # ── tables ─────────────────────────────────────────────────────────────

    @cached_property
    def table_lines(self) -> list[int]:
        """Every live line of a table: header, separator or row."""
        return [
            i
            for i, line in enumerate(self.lines)
            if line.lstrip().startswith("|") and not self.in_fence[i] and not self.in_comment[i]
        ]

    @cached_property
    def rows(self) -> list[Row]:
        """Body rows of every table. Blank lines and comments (such as the queue's
        commented-out examples) don't end a table; any other text does."""
        table = set(self.table_lines)
        found: list[Row] = []
        header: list[str] | None = None
        body = -1  # first line after the current table's separator
        for i, line in enumerate(self.lines):
            if i in table:
                starts_table = header is None or i - 1 not in table
                if starts_table and i + 1 in table and is_separator_row(self.lines[i + 1]):
                    header, body = split_row(line), i + 2
                elif header is not None and i >= body:
                    found.append(Row(i, split_row(line), header))
            elif not self.in_comment[i] and not line.lstrip().startswith("<!--") and line.strip():
                header = None
        return found


def line_in_fence(lines: Sequence[str]) -> list[bool]:
    """Per line: is it part of a fenced code block?"""
    return Document(lines).in_fence

"""Find edits to entries that must not change between versions.

An entry may grow (new lines, a link added around an id, an empty field filled in),
but what it said in the prior version must still be there. The rules don't look at
wording, except for the `Status` / `Superseded by` names, so they hold for
documents written in any language.
"""

from __future__ import annotations

import re
from collections import defaultdict

from research_buddy.md_common import line_in_fence

_MARKER_RE = re.compile(r"^\s*<!-- @(anchor|end|rule|da|session):\s*(\S+)\s*-->\s*$")
_IN_PAGE_LINK_RE = re.compile(r"\[([^\]]+)\]\(#[^)]*\)")
_SUPERSEDED_RE = re.compile(r"(\bsuperseded by:).*", re.IGNORECASE)
_DASHES = "\u2014\u2013-"  # em dash, en dash, hyphen: an empty field
_EMPTY_FIELD_RE = re.compile(rf"^(.*:\**)\s*(?:[{_DASHES}]|none|n/a)\.?$", re.IGNORECASE)
_SEPARATOR_ROW_RE = re.compile(r"^\|\s*[-:]+")


def marked_entries(text: str, kind: str) -> dict[str, list[str]]:
    """`{id: lines}` of each `<!-- @kind: ID -->` entry, up to the next marker."""
    lines = text.splitlines()
    in_fence = line_in_fence(lines)
    entries: dict[str, list[str]] = {}
    current: list[str] | None = None
    for i, line in enumerate(lines):
        m = None if in_fence[i] else _MARKER_RE.match(line)
        if m:
            current = entries.setdefault(m.group(2), []) if m.group(1) == kind else None
        elif current is not None:
            current.append(line)
    return entries


def headed_entries(section: str) -> dict[str, list[list[str]]]:
    """`{heading: [lines, …]}` of each H3 subsection (a heading may repeat)."""
    lines = section.splitlines()
    in_fence = line_in_fence(lines)
    entries: dict[str, list[list[str]]] = defaultdict(list)
    current: list[str] | None = None
    for i, line in enumerate(lines):
        if not in_fence[i] and line.startswith("### "):
            current = []
            entries[line[4:].strip()].append(current)
        elif current is not None:
            current.append(line)
    return dict(entries)


def table_rows(section: str) -> dict[str, list[str]]:
    """`{first cell: other cells}` of every table row, without `Status` columns."""
    rows: dict[str, list[str]] = {}
    previous: list[str] = []
    status: set[int] = set()
    in_table = False
    for line in section.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            in_table = False
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", s.removeprefix("|").removesuffix("|"))]
        if _SEPARATOR_ROW_RE.match(s):
            in_table = True
            status = {i for i, name in enumerate(previous) if name.lower() == "status"}
        elif in_table:
            rows[cells[0]] = [c for i, c in enumerate(cells) if i > 0 and i not in status]
        previous = cells
    return rows


def _normalize(line: str) -> str:
    line = _IN_PAGE_LINK_RE.sub(r"\1", " ".join(line.split()))
    return _SUPERSEDED_RE.sub(r"\1", line)


def _kept(prior: str, new: str) -> bool:
    if prior == new:
        return True
    empty_field = _EMPTY_FIELD_RE.match(prior)
    return bool(empty_field and new.startswith(empty_field.group(1)))


def first_edited_line(prior: list[str], new: list[str]) -> str | None:
    """The first line of `prior` that `new` no longer has (in order), or None.

    Blank lines, `---` rules and lines with a `{{placeholder}}` still to be filled
    are ignored.
    """
    remaining = iter([_normalize(line) for line in new])
    for line in prior:
        wanted = _normalize(line)
        if not wanted or wanted == "---" or "{{" in wanted:
            continue
        if not any(_kept(wanted, candidate) for candidate in remaining):
            return line.strip()
    return None


def first_edited_cell(prior: list[str], new: list[str]) -> str | None:
    """The first cell of `prior` that no cell of `new` starts with, or None."""
    candidates = [_normalize(cell) for cell in new]
    for cell in prior:
        wanted = _normalize(cell)
        if wanted in {"", *_DASHES} or "{{" in wanted:
            continue
        if not any(candidate.startswith(wanted) for candidate in candidates):
            return cell
    return None

"""Find edits to entries that must not change between versions.

An entry may grow (new lines, a link added around an id, an empty field filled in),
but what it said in the prior version must still be there. The rules don't look at
wording, except for the `Status` / `Superseded by` names, so they hold for
documents written in any language.
"""

from __future__ import annotations

import re
from itertools import zip_longest

from research_buddy.document import Document, is_separator_row

_IN_PAGE_LINK_RE = re.compile(r"\[([^\]]+)\]\(#[^)]*\)")
_CHECKBOX_RE = re.compile(r"^([-*+] )\[[ xX]\] ")
_DASHES = "\u2014\u2013-"  # em dash, en dash, hyphen: an empty field
_EMPTY = rf"(?:[{_DASHES}]|none|n/a)"
_ID = r"[A-Z]+(?:-\w+)+"  # R-CHUNK-4, DA-Q016-1
_SUPERSEDED_RE = re.compile(
    rf"(\bsuperseded by:\**)\s*(?:{_EMPTY}(?!\w)|{_ID}(?:\s*(?:,|;|&|and)\s*{_ID})*)", re.IGNORECASE
)
_EMPTY_FIELD_RE = re.compile(rf"(?<=[:*])\s*{_EMPTY}\.?$", re.IGNORECASE)
# A `{{placeholder}}` still to be filled; inline code is matched first, so that
# `{{ var }}` in backticks is ordinary text.
_PLACEHOLDER_RE = re.compile(r"\{\{.*?(?:\}\}|$)|(`[^`]*`)")
_TOKEN_GOES_ON_RE = re.compile(r"\w|[.,]\d")


def table_rows(section: Document) -> dict[str, list[str]]:
    """`{first cell: other cells}` of every table row, without `Status` columns."""
    return {
        row.cells[0]: [
            cell
            for name, cell in zip_longest(row.header[1:], row.cells[1:], fillvalue="")
            if name.lower() != "status"
        ]
        for row in section.rows
    }


def _normalize(line: str) -> str:
    line = _IN_PAGE_LINK_RE.sub(r"\1", " ".join(line.split()))
    line = _CHECKBOX_RE.sub(r"\1", line)
    return _SUPERSEDED_RE.sub(r"\1", line)


def _fixed_parts(prior: str) -> list[str]:
    """The text of a normalized prior line that must survive, split wherever anything
    may have been filled in: its placeholders and a trailing empty `Field: —`."""
    empty_field = _EMPTY_FIELD_RE.search(prior)
    if empty_field:
        prior = prior[: empty_field.start()]
    parts, pos = [""], 0
    for m in _PLACEHOLDER_RE.finditer(prior):
        parts[-1] += prior[pos : m.start()] + (m[1] or "")
        if not m[1]:
            parts.append("")
        pos = m.end()
    parts[-1] += prior[pos:]
    return [*parts, ""] if empty_field else parts


def _fits(parts: list[str], new: str, *, may_continue: bool) -> bool:
    """True if `new` is `parts` in order with anything between them (plain searches,
    not a regex: many placeholders in one line would backtrack badly).

    With `may_continue`, text may follow, but not so that `limit 5` becomes
    `limit 50` or `v1.1` becomes `v1.1.2`.
    """
    first, *rest = parts
    if not new.startswith(first):
        return False
    if not rest:
        tail = new[len(first) :]
        return not tail or (may_continue and not _TOKEN_GOES_ON_RE.match(tail))
    pos = len(first)
    for part in rest[:-1]:
        pos = new.find(part, pos)
        if pos < 0:
            return False
        pos += len(part)
    last = rest[-1]
    if not may_continue:
        return len(new) - len(last) >= pos and new.endswith(last)
    while last and (pos := new.find(last, pos)) >= 0:
        if not _TOKEN_GOES_ON_RE.match(new, pos + len(last)):
            return True
        pos += 1
    return not last


def first_edited_line(prior: list[str], new: list[str]) -> str | None:
    """The first line of `prior` that `new` no longer has (in order), or None.

    Blank lines, `---` rules and table separator rows are ignored.
    """
    remaining = iter([_normalize(line) for line in new])
    for line in prior:
        wanted = _normalize(line)
        if not wanted or wanted == "---" or is_separator_row(wanted):
            continue
        parts = _fixed_parts(wanted)
        if not any(_fits(parts, candidate, may_continue=False) for candidate in remaining):
            return line.strip()
    return None


def first_edited_cell(prior: list[str], new: list[str]) -> str | None:
    """The first cell of `prior` that no cell of `new` starts with, or None."""
    candidates = [_normalize(cell) for cell in new]
    for cell in prior:
        wanted = _normalize(cell)
        if wanted in {"", *_DASHES}:
            continue
        parts = _fixed_parts(wanted)
        if not any(_fits(parts, candidate, may_continue=True) for candidate in candidates):
            return cell
    return None

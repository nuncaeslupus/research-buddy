"""`validate --prior`: append-only entries may grow, but not change."""

from __future__ import annotations

import pytest

from research_buddy.entry_diff import first_edited_cell, first_edited_line
from research_buddy.validator_md import _check_append_only

_DOC = r"""
<!-- @anchor: tracker -->
| ID | Topic | Finding | Status | Version |
|----|-------|---------|--------|---------|
| Q-001 | Cache | Use a \| b | done | v1.0 |
<!-- @end: tracker -->

<!-- @anchor: discarded -->
<!-- @da: DA-1 -->
<a id="da-1"></a>

**DA-1.** Redis. Rationale: too slow. Rejected in: v1.0. Superseded by: —.

<!-- @end: discarded -->

<!-- @anchor: sessions -->
<!-- @session: Q-001 -->
### Q-001: Cache

**Decisions.** Adopted R-1.

Jinja `{{ var }}` is unsafe.

- [ ] Tell ops

| H | Outcome |
|---|---|
| H1 | ok |

**Impact.** {{which sections}}
<!-- @end: sessions -->

<!-- @anchor: changelog -->
### v1.0: Start

Picked a cache.
<!-- @end: changelog -->
"""


def _codes(old: str, new: str) -> list[str]:
    assert old in _DOC
    return [i.code for i in _check_append_only(_DOC, _DOC.replace(old, new))]


@pytest.mark.parametrize(
    ("old", "new", "code"),
    [
        ("too slow", "too expensive", "da-edited"),
        ("Adopted R-1.", "Adopted R-2.", "session-edited"),
        ("Picked a cache.", "Picked a queue.", "changelog-entry-edited"),
        ("Picked a cache.", "", "changelog-entry-edited"),
        (r"a \| b", r"a \| c", "tracker-row-edited"),
        ("| Cache |", "| Queue |", "tracker-row-edited"),
        ("| v1.0 |", "| v1.01 |", "tracker-row-edited"),
        ("| v1.0 |", "| v1.0.1 |", "tracker-row-edited"),
        ("Superseded by: —.", "Superseded by: nothing, it was right.", "da-edited"),
        ("`{{ var }}` is unsafe", "`{{ var }}` is fine", "session-edited"),
        ("**Impact.** {{which", "**Effect.** {{which", "session-edited"),
    ],
)
def test_edits_are_reported(old: str, new: str, code: str) -> None:
    assert _codes(old, new) == [code]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Superseded by: —.", "Superseded by: [R-2](#r-2)."),
        ("Superseded by: —.", "Superseded by: —.\n\nNote (v1.1): see R-2."),
        ("Adopted R-1.", "Adopted  [R-1](#r-1)."),
        ("{{which sections}}", "Rules."),
        ("| done |", "| superseded |"),
        ("- [ ] Tell ops", "- [x] Tell ops"),
        ("|---|---|", "| --- | --- |"),
        ("Rejected in: v1.0. Superseded by: —.", "Rejected in: v1.0. Superseded by: R-2, R-3."),
        ("| Q-001 | Cache | Use a \\| b |", "| Q-001 | Cache | Use a \\| b (see Q-9) |"),
        ("### v1.0: Start", "### v1.1: Next\n\nMore.\n\n### v1.0: Start"),
    ],
)
def test_growth_is_allowed(old: str, new: str) -> None:
    assert _codes(old, new) == []


def test_superseded_by_can_be_followed_by_more_fields() -> None:
    prior = _DOC.replace("Superseded by: —.", "Superseded by: —. Risk: high.")
    assert _check_append_only(prior, prior.replace("by: —", "by: R-2")) == []
    edited = prior.replace("Risk: high", "Risk: low")
    assert [i.code for i in _check_append_only(prior, edited)] == ["da-edited"]


def test_empty_field_can_be_filled_in_any_language() -> None:
    prior = _DOC.replace("Superseded by:", "Reemplazada por:")
    new = prior.replace("Reemplazada por: —.", "Reemplazada por: R-2.")
    assert _check_append_only(prior, new) == []
    edited = new.replace("too slow", "fine")
    assert [i.code for i in _check_append_only(prior, edited)] == ["da-edited"]


@pytest.mark.parametrize(
    ("prior", "new", "line_ok", "cell_ok"),
    [
        ("a {{x}} b {{y}} c", "a 1 b 2 c", True, True),
        ("a {{x}} b {{y}} c", "a 1 b 2 c more", False, True),
        ("a {{x}} b {{y}} c", "a 1 c", False, False),
        ("{{x}} v1", "z v12", False, False),
        ("{{x}} v1", "v12 v1", True, True),
        ("ab{{x}}b", "ab", False, False),
    ],
)
def test_placeholders_are_the_only_gaps(prior: str, new: str, line_ok: bool, cell_ok: bool) -> None:
    assert (first_edited_line([prior], [new]) is None) is line_ok
    assert (first_edited_cell([prior], [new]) is None) is cell_ok


def test_many_placeholders_stay_fast() -> None:
    prior = "a{{x}}" * 200
    assert first_edited_line([prior], ["a" * 5000 + "b"]) is None
    assert first_edited_line([prior + "z"], ["a" * 5000]) is not None


def _tracker(*rows: str) -> str:
    table = "\n".join(["| ID | Finding |", "|---|---|", *rows])
    return f"<!-- @anchor: tracker -->\n{table}\n<!-- @end: tracker -->\n"


@pytest.mark.parametrize(
    "linked", ['<a id="q-001"></a>[Q-001](#q-001)', "[Q-001](#q-001)", "**Q-001**"]
)
def test_a_linked_row_id_is_the_same_id(linked: str) -> None:
    def codes(old: str, new: str) -> list[str]:
        return [i.code for i in _check_append_only(_tracker(old), _tracker(new))]

    row = f"| {linked} | a |"
    assert codes("| Q-001 | a |", row) == []
    assert codes(row, f"| {linked} | b |") == ["tracker-row-edited"]
    assert codes(row, "") == ["tracker-row-removed"]


def test_rows_of_dashes_are_not_entries() -> None:
    assert _check_append_only(_tracker("| - | a |"), _tracker("| - | b |")) == []

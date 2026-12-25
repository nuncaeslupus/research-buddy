"""`validate --prior`: append-only entries may grow, but not change."""

from __future__ import annotations

import pytest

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
        ("### v1.0: Start", "### v1.1: Next\n\nMore.\n\n### v1.0: Start"),
    ],
)
def test_growth_is_allowed(old: str, new: str) -> None:
    assert _codes(old, new) == []


def test_empty_field_can_be_filled_in_any_language() -> None:
    prior = _DOC.replace("Superseded by:", "Reemplazada por:")
    new = prior.replace("Reemplazada por: —.", "Reemplazada por: R-2.")
    assert _check_append_only(prior, new) == []
    edited = new.replace("too slow", "fine")
    assert [i.code for i in _check_append_only(prior, edited)] == ["da-edited"]

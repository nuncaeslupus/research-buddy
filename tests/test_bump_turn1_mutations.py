"""Targeted tests that kill mutmut survivors in `research_buddy.bump` and
`research_buddy.turn1`: exact skeleton output, comment-mask edge cases, and
the row-parsing boundaries."""

from __future__ import annotations

import pytest

from research_buddy.bump import (
    BumpError,
    _append_before_end,
    _changelog_entry,
    _get_section_body,
    _prepend_subsection,
    _references_entry,
    _session_skeleton,
    _set_section_body,
    append_tracker_row,
    bump_md_text,
    next_minor_version,
    pop_queue_row,
)
from research_buddy.document import Document, is_separator_row, split_row
from research_buddy.turn1 import (
    BRIEF_END,
    BRIEF_START,
    Turn1Error,
    _accepted_sources,
    _parse_frontmatter,
    _project_description,
    build_brief_skeleton,
    first_queue_row,
)

# ---------------------------------------------------------------------------
# bump: version arithmetic and section surgery
# ---------------------------------------------------------------------------


class TestNextMinor:
    def test_values(self) -> None:
        assert next_minor_version("1.0") == "1.1"
        assert next_minor_version(" 2.9 ") == "2.10"
        assert next_minor_version("3") == "3.1"
        assert next_minor_version("1.4.7") == "1.5"

    def test_error_message_mentions_version(self) -> None:
        with pytest.raises(BumpError, match=r"cannot parse version 'x\.y' as MAJOR\.MINOR"):
            next_minor_version("x.y")

    @pytest.mark.parametrize("bad", ["1.2.3.4", "-1.0", "1.-1", "", "1..2", "1.0a", "1234567890.0"])
    def test_rejects(self, bad: str) -> None:
        with pytest.raises(BumpError):
            next_minor_version(bad)

    def test_nine_digit_parts_accepted(self) -> None:
        assert next_minor_version("999999999.999999999") == "999999999.1000000000"


class TestSections:
    def test_get_missing_message(self) -> None:
        with pytest.raises(BumpError, match=r"section 'queue' not found.*@anchor/@end"):
            _get_section_body("nothing", "queue")

    def test_set_replaces_only_first_occurrence_and_literal_backrefs(self) -> None:
        t = "<!-- @anchor: a -->\nX\n<!-- @end: a -->\n<!-- @anchor: a -->\nY\n<!-- @end: a -->\n"
        out = _set_section_body(t, "a", "\n\\1 NEW\n")
        assert out.count("\\1 NEW") == 1
        assert "\nY\n" in out
        assert out.startswith("<!-- @anchor: a -->\n\\1 NEW\n<!-- @end: a -->")

    def test_get_returns_inner_body(self) -> None:
        t = "pre\n<!-- @anchor: a -->\nX\n<!-- @end: a -->\npost"
        assert _get_section_body(t, "a") == "\nX\n"


class TestCommentMask:
    def test_multiline_comment(self) -> None:
        assert Document(["a", "<!-- x", "y", "z -->", "b"]).in_comment == [
            False,
            False,
            True,
            True,
            False,
        ]

    def test_single_line_comment_closes(self) -> None:
        assert Document(["<!-- x -->", "b"]).in_comment == [False, False]

    def test_open_after_close_on_same_line(self) -> None:
        assert Document(["<!-- a --> <!-- b", "c", "d -->", "e"]).in_comment == [
            False,
            True,
            True,
            False,
        ]

    def test_back_to_back_comments(self) -> None:
        assert Document(["<!-- a --><!-- b", "c"]).in_comment == [False, True]
        assert Document(["<!-- a --><!-- b -->", "c"]).in_comment == [False, False]

    def test_close_at_column_zero(self) -> None:
        assert Document(["<!--", "--> text", "next"]).in_comment == [False, True, False]

    def test_open_at_column_zero_then_text_before(self) -> None:
        assert Document(["text <!-- x", "y"]).in_comment == [False, True]

    def test_open_marker_overlapping_close(self) -> None:
        # '<!-->' opens a comment: its '-->' overlaps the opener and must not close it
        assert Document(["<!-->", "inside"]).in_comment == [False, True]

    def test_minimal_empty_comment(self) -> None:
        assert Document(["<!---->", "outside"]).in_comment == [False, False]

    def test_close_without_open_is_ignored(self) -> None:
        assert Document(["--> x", "y"]).in_comment == [False, False]

    def test_empty(self) -> None:
        assert Document([]).in_comment == []

    def test_first_open_close_pairing_uses_forward_search(self) -> None:
        # opener found left-to-right, closer found after the opener
        assert Document(["<!-- a --> x <!-- b --> y <!-- c", "z"]).in_comment == [False, True]
        assert Document(["--> <!-- a", "z"]).in_comment == [False, True]

    def test_close_search_starts_after_open(self) -> None:
        # '-->' before '<!--' on the same line must not close the new comment
        assert Document(["--> <!-- a", "z"]).in_comment == [False, True]
        assert Document(["<!-- a -->  -->  <!-- b", "z"]).in_comment == [False, True]


_HEADER = "| ID | Topic | Objective |\n|---|---|---|\n"


class TestRowHelpers:
    def testsplit_row(self) -> None:
        assert split_row("| a | b \\| c | d |") == ["a", "b \\| c", "d"]
        assert split_row("|X-1|x|") == ["X-1", "x"]
        assert split_row("  | a |  ") == ["a"]

    def test_separator_row(self) -> None:
        assert is_separator_row("|---|---|") is True
        assert is_separator_row("  | :---: | --: |") is True
        assert is_separator_row("| abc |") is False
        assert is_separator_row("x |---|") is False
        assert is_separator_row("") is False

    def test_pop_queue_row(self) -> None:
        body = "\n| ID | T |\n|---|---|\n| Q-001 | First | obj |\n| Q-002 | Second |\n\n"
        new, topic = pop_queue_row(body, "Q-002")
        assert topic == "Second"
        assert "Q-002" not in new and "Q-001" in new
        assert new.endswith("\n\n")

    def test_pop_queue_row_case_insensitive_id_cell(self) -> None:
        _, topic = pop_queue_row(_HEADER + "| q-001 | T |\n", "Q-001")
        assert topic == "T"

    def test_pop_row_without_topic_cell(self) -> None:
        new, topic = pop_queue_row(_HEADER + "| Q-001 |\n| Q-002 | x |\n", "Q-001")
        assert topic == ""
        assert new == _HEADER + "| Q-002 | x |\n"

    def test_pop_row_exactly_two_cells(self) -> None:
        _, topic = pop_queue_row(_HEADER + "| Q-001 | Only |\n", "Q-001")
        assert topic == "Only"

    def test_pop_ignores_commented_rows(self) -> None:
        body = _HEADER + "<!--\n| Q-001 | commented |\n-->\n| Q-001 | live |\n"
        new, topic = pop_queue_row(body, "Q-001")
        assert topic == "live"
        assert "commented" in new

    def test_pop_ignores_non_table_lines_and_separators(self) -> None:
        with pytest.raises(BumpError):
            pop_queue_row(_HEADER + "Q-001\n", "Q-001")
        with pytest.raises(BumpError):
            pop_queue_row("|---|---|\n", "---")

    def test_pop_error_message(self) -> None:
        with pytest.raises(BumpError) as ei:
            pop_queue_row(_HEADER + "| Q-001 | x |\n", "Q-009")
        assert str(ei.value) == (
            "Q-009 is not a live row in the Open Research Queue "
            "(already researched, or never queued?)"
        )

    def test_pop_commented_row_does_not_match(self) -> None:
        with pytest.raises(BumpError):
            pop_queue_row(_HEADER + "<!--\n| Q-001 | c |\n-->\n", "Q-001")

    def test_append_tracker_row_after_last_table_row(self) -> None:
        body = "\n| ID |\n|---|\n| Q-001 |\n\ntext\n"
        out = append_tracker_row(body, "| NEW |")
        assert out == "\n| ID |\n|---|\n| Q-001 |\n| NEW |\n\ntext\n"

    def test_append_tracker_row_after_header_only_at_index_zero(self) -> None:
        # the table's only line is the very first line: index 0 is a valid anchor
        assert append_tracker_row("| ID |\ntext", "| NEW |") == "| ID |\n| NEW |\ntext"

    def test_append_tracker_skips_commented_rows(self) -> None:
        body = "| ID |\n|---|\n<!--\n| Q-9 |\n-->\n"
        assert append_tracker_row(body, "| NEW |") == "| ID |\n|---|\n| NEW |\n<!--\n| Q-9 |\n-->\n"

    def test_append_tracker_no_table(self) -> None:
        with pytest.raises(BumpError) as ei:
            append_tracker_row("just text\n", "| NEW |")
        assert str(ei.value) == "Research Tracker has no table to append to"

    def test_append_tracker_only_commented_table(self) -> None:
        with pytest.raises(BumpError):
            append_tracker_row("<!--\n| x |\n-->\n", "| NEW |")

    def test_append_before_end(self) -> None:
        assert _append_before_end("a\n\n\n", "B") == "a\n\nB\n\n"
        assert _append_before_end("a b  \n", "B") == "a b  \n\nB\n\n"
        assert _append_before_end("abcXX\n", "B") == "abcXX\n\nB\n\n"

    def test_prepend_subsection(self) -> None:
        assert _prepend_subsection("intro\n### old\nx\n", "NEW") == "intro\nNEW\n\n### old\nx\n"
        assert _prepend_subsection("intro\n", "NEW") == "intro\n\nNEW\n\n"
        # '### ' only counts at the start of a line
        assert _prepend_subsection("a ### b\n", "NEW") == "a ### b\n\nNEW\n\n"


# ---------------------------------------------------------------------------
# bump: block builders (exact output)
# ---------------------------------------------------------------------------


class TestBuilders:
    def test_session_skeleton_exact(self) -> None:
        assert _session_skeleton("Q-003", "Chunking", "2026-06-01") == "\n".join(
            [
                "<!-- @session: Q-003 -->",
                '<a id="q-003"></a>',
                "",
                "### Q-003: Chunking (2026-06-01)",
                "",
                "**Pre-registration.** {{Hypotheses, PASS metric, FAIL/REJECT metric "
                "— written before consulting sources.}}",
                "",
                "**Hypothesis resolution.**",
                "",
                "| Hypothesis | Pre-registered metric | Outcome | Evidence |",
                "|---|---|---|---|",
                "| {{H1}} | {{PASS and FAIL/REJECT metrics}} | {{VALIDATED / PROPOSED / REJECTED}} "
                "| {{Tier-1 citation}} |",
                "",
                "**Sources consulted.**",
                "",
                "| Source | Tier | Verification | Disposition |",
                "|---|---|---|---|",
                "| {{...}} | {{...}} | {{...}} | {{...}} |",
                "",
                "**Decisions adopted.** {{Bulleted list; link each adopted rule by ID, "
                "e.g. R-XXX-N.}}",
                "",
                "**Rejected claims.** {{Bulleted list; link each DA by ID, e.g. DA-XXX.}}",
                "",
                "**Second-opinion evaluation.** {{Per submitted source, by label: main "
                "claims; ≥3-source verification; agreements / disagreements / "
                "unverifiables; incorporate-or-discard with rationale.}}",
                "",
                "**Cross-section impact.** {{Which sections this write touched and why.}}",
                "",
                "**Compliance validation.** {{`research-buddy validate` output (or the "
                "mental-simulation checklist) — PASS is required before delivery.}}",
            ]
        )

    def test_session_skeleton_empty_topic_placeholder(self) -> None:
        assert "### Q-001: {{topic}} (2026-06-01)" in _session_skeleton("Q-001", "", "2026-06-01")

    def test_changelog_entry_exact(self) -> None:
        assert _changelog_entry("Q-004", "1.5", "2026-06-02") == (
            "### v1.5: {{summary}} — 2026-06-02\n"
            "\n"
            "{{What changed in v1.5. Decisions adopted, rejected "
            "alternatives, contradiction-check result, second opinions reviewed. "
            "Closes [Q-004](#q-004).}}"
        )

    def test_references_entry_exact(self) -> None:
        assert _references_entry("1.5", "2026-06-02") == (
            "### v1.5 — 2026-06-02\n"
            "\n"
            "- {{Sources newly cited this version: Title, Author(s), Year, Venue, URL/DOI.}}"
        )


_DOC = """\
---
version: "1.0"
date: "2026-01-01"
---
<!-- @anchor: queue -->
| ID | Topic | Objective |
|---|---|---|
| Q-001 | Alpha | a? |
| Q-002 |  | b? |
<!-- @end: queue -->
<!-- @anchor: tracker -->
| ID | Topic | Decision | Ver |
|---|---|---|---|
| T-000 | seed | x | v1.0 |
<!-- @end: tracker -->
<!-- @anchor: sessions -->
<!-- @end: sessions -->
<!-- @anchor: changelog -->
### v1.0: init — 2026-01-01
<!-- @end: changelog -->
<!-- @anchor: references -->
### v1.0 — 2026-01-01
<!-- @end: references -->
"""


class TestBumpMdText:
    def test_changes_list_and_topic(self) -> None:
        new, topic, changes = bump_md_text(_DOC, "Q-001", "1.1", "2026-06-01")
        assert topic == "Alpha"
        assert changes == [
            "queue: removed row Q-001 (Alpha)",
            "tracker: appended row Q-001 (v1.1)",
            "sessions: inserted skeleton for Q-001",
            "changelog: prepended v1.1 entry",
            "references: prepended v1.1 subsection",
            "frontmatter: version → 1.1, date → 2026-06-01",
        ]
        assert 'version: "1.1"' in new and 'date: "2026-06-01"' in new
        assert "### Q-001: Alpha (2026-06-01)" in new
        assert "### v1.1: {{summary}} — 2026-06-01" in new
        assert "### v1.1 — 2026-06-01" in new

    def test_tracker_row_exact_and_placement(self) -> None:
        new, _, _ = bump_md_text(_DOC, "Q-001", "1.1", "2026-06-01")
        tr = _get_section_body(new, "tracker")
        assert tr.splitlines()[-1] == "| Q-001 | Alpha | {{Decision / finding}} | v1.1 |"
        assert "| Q-001 | Alpha | a? |" not in new

    def test_empty_topic_uses_placeholder_everywhere(self) -> None:
        new, topic, changes = bump_md_text(_DOC, "Q-002", "1.1", "2026-06-01")
        assert topic == "{{topic}}"
        assert changes[0] == "queue: removed row Q-002 ({{topic}})"
        assert "| Q-002 | {{topic}} | {{Decision / finding}} | v1.1 |" in new
        assert "### Q-002: {{topic}} (2026-06-01)" in new

    def test_newest_first_changelog_and_references(self) -> None:
        new, _, _ = bump_md_text(_DOC, "Q-001", "1.1", "2026-06-01")
        cl = _get_section_body(new, "changelog")
        assert cl.index("### v1.1:") < cl.index("### v1.0:")
        rf = _get_section_body(new, "references")
        assert rf.index("### v1.1 —") < rf.index("### v1.0 —")

    def test_session_inserted_before_end_marker(self) -> None:
        new, _, _ = bump_md_text(_DOC, "Q-001", "1.1", "2026-06-01")
        body = _get_section_body(new, "sessions")
        assert body.startswith("\n\n<!-- @session: Q-001 -->")
        assert body.endswith("\n\n")

    def test_unknown_id_raises_and_leaves_input(self) -> None:
        with pytest.raises(BumpError):
            bump_md_text(_DOC, "Q-099", "1.1", "2026-06-01")

    def test_missing_section_raises(self) -> None:
        with pytest.raises(BumpError, match="'tracker' not found"):
            bump_md_text(_DOC.replace("tracker", "trackr"), "Q-001", "1.1", "2026-06-01")


# ---------------------------------------------------------------------------
# turn1
# ---------------------------------------------------------------------------


def _fm(**project: str) -> str:
    proj = "\n".join(f"  {k}: {v}" for k, v in project.items())
    return f"---\ndoc_format_version: 2\nagent_state: ready\nproject:\n{proj}\n---\n"


_QUEUE = (
    "<!-- @anchor: queue -->\n| ID | Topic | Objective |\n|---|---|---|\n"
    "| Q-001 | Alpha | What is alpha? |\n<!-- @end: queue -->\n"
)


class TestParseFrontmatter:
    def test_missing(self) -> None:
        for t in ("", "body\n", "  ---\na: 1\n---\n"):
            with pytest.raises(Turn1Error) as ei:
                _parse_frontmatter(t)
            assert str(ei.value) == "missing YAML frontmatter"

    def test_unterminated(self) -> None:
        with pytest.raises(Turn1Error) as ei:
            _parse_frontmatter("---\na: 1\n")
        assert str(ei.value) == "frontmatter missing closing '---' delimiter"

    def test_not_mapping(self) -> None:
        with pytest.raises(Turn1Error) as ei:
            _parse_frontmatter("---\n- a\n---\n")
        assert str(ei.value) == "frontmatter is not a YAML mapping"

    def test_yaml_error(self) -> None:
        with pytest.raises(Turn1Error, match="frontmatter YAML parse error: "):
            _parse_frontmatter("---\na: : b\n  c\n---\n")

    def test_value_and_trailing_space_delimiters(self) -> None:
        assert _parse_frontmatter("---  \na: 1\n---  \nbody") == {"a": 1}

    def test_first_key_on_line_one_is_read(self) -> None:
        assert _parse_frontmatter("---\na: 1\nb: 2\n---\n") == {"a": 1, "b": 2}

    def test_indented_closer_not_a_delimiter(self) -> None:
        with pytest.raises(Turn1Error, match="closing"):
            _parse_frontmatter("---\na: 1\n  ---\n")

    def test_empty_frontmatter_is_not_a_mapping(self) -> None:
        with pytest.raises(Turn1Error, match="not a YAML mapping"):
            _parse_frontmatter("---\n---\n")


class TestFirstQueueRow:
    def _q(self, *rows: str) -> str:
        return "<!-- @anchor: queue -->\n" + _HEADER + "\n".join(rows) + "\n<!-- @end: queue -->\n"

    def test_three_cells(self) -> None:
        assert first_queue_row(self._q("| Q-001 | T | O |")) == ("Q-001", "T", "O")

    def test_one_cell(self) -> None:
        assert first_queue_row(self._q("| Q-001 |")) == ("Q-001", "", "")

    def test_two_cells(self) -> None:
        assert first_queue_row(self._q("| Q-001 | T |")) == ("Q-001", "T", "")

    def test_no_section(self) -> None:
        assert first_queue_row("nothing") is None

    def test_no_live_rows(self) -> None:
        assert first_queue_row(self._q("| ID | T |", "|---|---|")) is None

    def test_commented_row_skipped(self) -> None:
        q = self._q("<!--", "| Q-009 | c | c |", "-->", "| Q-001 | T | O |")
        assert first_queue_row(q) == ("Q-001", "T", "O")

    def test_non_table_line_with_id_skipped(self) -> None:
        q = self._q("Q-007", *_HEADER.splitlines(), "| Q-001 | T | O |")
        assert first_queue_row(q) == ("Q-001", "T", "O")

    def test_malformed_ids_skipped_then_first_live(self) -> None:
        q = self._q("| X-1 | a | b |", "| Q-1a | a | b |", "| t-005 | Tt | Oo |")
        assert first_queue_row(q) == ("t-005", "Tt", "Oo")

    def test_separator_row_never_returned(self) -> None:
        assert first_queue_row(self._q("|---|---|---|")) is None


class TestDescriptions:
    def test_project_description_variants(self) -> None:
        assert _project_description({}) == "{{PROJECT_AND_BASIC_CHARACTERISTICS}}"
        assert _project_description({"project": {"domain": ""}}) == (
            "{{PROJECT_AND_BASIC_CHARACTERISTICS}}"
        )
        assert _project_description({"project": {"domain": "ML"}}) == "ML"
        assert (
            _project_description({"project": {"domain": "ML", "deliverable_type": "doc"}})
            == "ML (deliverable: doc)"
        )
        assert (
            _project_description({"project": {"domain": "ML", "final_goal": "rules"}})
            == "ML (goal: rules)"
        )
        assert (
            _project_description(
                {"project": {"domain": "ML", "deliverable_type": "doc", "final_goal": "rules"}}
            )
            == "ML (deliverable: doc; goal: rules)"
        )

    def test_accepted_sources_variants(self) -> None:
        default = "{{TIER_1_AND_TIER_2_DEFINITIONS_FOR_THIS_DOMAIN}}"
        assert _accepted_sources({}) == default
        assert _accepted_sources({"project": {"source_tiers": "bad"}}) == default
        assert _accepted_sources({"project": {"source_tiers": {"tier_1": "A"}}}) == (
            "Tier 1 (primary, supports VALIDATED): A"
        )
        assert _accepted_sources({"project": {"source_tiers": {"tier_2": "B"}}}) == (
            "Tier 2 (official secondary): B"
        )
        assert _accepted_sources({"project": {"source_tiers": {"tier_1": "A", "tier_2": "B"}}}) == (
            "Tier 1 (primary, supports VALIDATED): A. Tier 2 (official secondary): B"
        )


_NEVER = (
    "anonymous content, AI-generated overviews without human authorship, "
    "unverifiable PDFs, and sources without traceable authorship"
)


class TestBuildBrief:
    def _full(self) -> str:
        return (
            _fm(
                domain="ML",
                deliverable_type="doc",
                final_goal="rules",
                source_tiers="\n    tier_1: A\n    tier_2: B",
            )
            + _QUEUE
        )

    def test_exact_brief_and_notes(self) -> None:
        brief, notes = build_brief_skeleton(self._full())
        assert brief == "\n".join(
            [
                BRIEF_START,
                "I am working on a ML (deliverable: doc; goal: rules). I'm trying to decide Alpha.",
                "",
                "I need you to do a deep research that allows you to answer these "
                "questions: What is alpha?.",
                "",
                "Your research must be "
                "{{RESEARCH_EXCELLENCE_LEVEL_AND_STYLE_QUANTIFIED_AND_PROVED}}.",
                "",
                "Accepted sources will be: Tier 1 (primary, supports VALIDATED): A. "
                "Tier 2 (official secondary): B.",
                f"Automatically rejected: {_NEVER}.",
                "",
                "Context that bounds the answer space — please respect these unless "
                "you have new Tier-1 evidence that overturns them:",
                "",
                "Already-rejected approaches (do not re-propose unless you bring new "
                "Tier-1 evidence; mark any revisit explicitly):",
                "{{RELEVANT_DISCARDED_ALTERNATIVES}}",
                "",
                "Related prior research already settled in this project (use as "
                "background; flag only if your findings contradict):",
                "{{RELATED_PRIOR_TRACKER_ROWS}}",
                "",
                "Active rules that constrain new conclusions (a recommendation that "
                "violates these needs to either narrow itself to fit or argue "
                "explicitly for revision):",
                "{{ACTIVE_CONSTRAINING_RULES}}",
                "",
                "Pre-registered hypotheses (the agent has these on record; you do "
                "not need to align with them — independent answers are the point):",
                "{{PRE_REGISTERED_HYPOTHESES_BY_NAME_ONLY}}",
                "",
                "Please cite all claims inline with Title, Author, Year, Venue, "
                "DOI/URL in the same sentence as the claim — not at the end and not "
                "via links to other parts of the answer. Distinguish what is "
                "validated vs. proposed/experimental.",
                BRIEF_END,
            ]
        )
        assert notes == [
            "pre-filled from the top queue row Q-001 (Alpha).",
            "still to fill from preflight: {{RELEVANT_DISCARDED_ALTERNATIVES}}, "
            "{{RELATED_PRIOR_TRACKER_ROWS}}, {{ACTIVE_CONSTRAINING_RULES}} (write "
            '"None." if preflight surfaced nothing relevant), '
            "{{PRE_REGISTERED_HYPOTHESES_BY_NAME_ONLY}}, and the excellence bar.",
        ]

    def test_no_queue_row_uses_placeholders_and_note(self) -> None:
        brief, notes = build_brief_skeleton(_fm(domain="ML"))
        assert "I'm trying to decide {{RESEARCH_TOPIC_IN_CONTEXT}}." in brief
        assert "questions: {{LIST_OF_QUESTIONS_TO_BE_RESEARCHED_AND_ANSWERED}}." in brief
        assert (
            "Accepted sources will be: {{TIER_1_AND_TIER_2_DEFINITIONS_FOR_THIS_DOMAIN}}." in brief
        )
        assert notes[0] == (
            "note: the Open Research Queue has no live row — fill the topic and "
            "questions manually, or add a queue item before researching."
        )
        assert len(notes) == 2

    def test_blank_topic_and_objective_cells_fall_back(self) -> None:
        q = "<!-- @anchor: queue -->\n" + _HEADER + "| Q-001 | | |\n<!-- @end: queue -->\n"
        brief, notes = build_brief_skeleton(_fm(domain="ML") + q)
        assert "decide {{RESEARCH_TOPIC_IN_CONTEXT}}." in brief
        assert "questions: {{LIST_OF_QUESTIONS_TO_BE_RESEARCHED_AND_ANSWERED}}." in brief
        assert (
            notes[0] == "pre-filled from the top queue row Q-001 ({{RESEARCH_TOPIC_IN_CONTEXT}})."
        )

    def test_starter_file_rejected(self) -> None:
        with pytest.raises(Turn1Error) as ei:
            build_brief_skeleton(_fm(domain="null"))
        assert "this is a starter file (project.domain is null) — run session zero first" in str(
            ei.value
        )
        assert "there is no queue topic to brief on yet" in str(ei.value)

    def test_missing_project_rejected_as_starter(self) -> None:
        with pytest.raises(Turn1Error, match="starter file"):
            build_brief_skeleton("---\nagent_state: ready\n---\n")

    def test_complete_state_rejected(self) -> None:
        text = self._full().replace("agent_state: ready", "agent_state: complete")
        with pytest.raises(Turn1Error) as ei:
            build_brief_skeleton(text)
        msg = str(ei.value)
        assert "project is marked complete (agent_state: complete)" in msg
        assert "no research sessions are expected." in msg
        assert "To continue, add a queue item and set agent_state: ready" in msg

    def test_other_states_allowed(self) -> None:
        for state in ("ready", "needs_session_zero"):
            text = self._full().replace("agent_state: ready", f"agent_state: {state}")
            build_brief_skeleton(text)

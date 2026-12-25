"""Targeted tests that kill mutmut survivors in `research_buddy.validator_md`.

Existing tests mostly assert that *an* issue with a given code is produced.
These pin the full contract of each `_check_*` function: severity, code,
a stable message substring, the reported line, and both branches of every
boolean condition.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from research_buddy.build_md import document_references
from research_buddy.document import Document
from research_buddy.validator_md import (
    Issue,
    _check_anchor_pairing,
    _check_anchor_preservation,
    _check_append_only,
    _check_brief_context_slots,
    _check_cross_links,
    _check_dangerous_html,
    _check_entry_link_targets,
    _check_filename_version,
    _check_frontmatter,
    _check_id_uniqueness,
    _check_unclosed_fence,
    _reference_bullets,
    _section_has_entries,
    main,
    validate_md,
)


def _lines(text: str) -> list[str]:
    return text.splitlines()


def _fm(_tail: str = "", **over: object) -> str:
    base: dict[str, str] = {
        "doc_format_version": "2",
        "research_buddy_version": '"1.4.0"',
        "version": '"1.0"',
        "date": '"2026-05-07"',
        "file_name": '"demo"',
        "title": '"Demo"',
    }
    for k, v in over.items():
        base[k] = str(v)
    body = "\n".join(f"{k}: {v}" for k, v in base.items() if v != "<drop>")
    tail = _tail or "language:\n  code: en\nproject:\n  domain: demo\n"
    return f"---\n{body}\n{tail}---\n"


def _only(issues: list[Issue], code: str) -> Issue:
    found = [i for i in issues if i.code == code]
    assert len(found) == 1, issues
    return found[0]


# ---------------------------------------------------------------------------
# Issue.format
# ---------------------------------------------------------------------------


def _first_column(section: str) -> list[str]:
    return [row.cells[0] for row in Document(section).rows]


def _cross_links(text: str) -> list[Issue]:
    return _check_cross_links(text, Document(text), document_references(text)[0])


class TestIssueFormat:
    def test_with_filename_and_line(self) -> None:
        out = Issue("error", "some-code", "boom", 7).format("a.md")
        assert out == f"  {'a.md:7':>20}  [ERROR] some-code: boom"

    def test_line_without_filename(self) -> None:
        out = Issue("warning", "c", "m", 7).format()
        assert out == f"  {'line 7':>20}  [WARNING] c: m"

    def test_no_line_has_blank_location(self) -> None:
        out = Issue("info", "c", "m", 0).format("a.md")
        assert out == f"  {'':>20}  [INFO] c: m"

    def test_default_line_is_zero(self) -> None:
        assert Issue("error", "c", "m").line == 0


# ---------------------------------------------------------------------------
# _check_unclosed_fence
# ---------------------------------------------------------------------------


class TestUnclosedFence:
    def test_unclosed_reports_opener_line_and_fence(self) -> None:
        issues = _check_unclosed_fence(Document(_lines("text\n\n```python\ncode\n")))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "unclosed-fence", 3)
        assert "'```'" in i.message

    def test_closed_fence_ok(self) -> None:
        assert _check_unclosed_fence(Document(_lines("```\nx\n```\n"))) == []

    def test_longer_closer_closes(self) -> None:
        assert _check_unclosed_fence(Document(_lines("```\nx\n`````\n"))) == []

    def test_shorter_closer_does_not_close(self) -> None:
        issues = _check_unclosed_fence(Document(_lines("````\nx\n```\n")))
        assert len(issues) == 1
        assert issues[0].line == 1

    def test_different_char_does_not_close(self) -> None:
        issues = _check_unclosed_fence(Document(_lines("```\nx\n~~~\n")))
        assert len(issues) == 1

    def test_closer_with_trailing_text_does_not_close(self) -> None:
        issues = _check_unclosed_fence(Document(_lines("```\nx\n``` more\n")))
        assert len(issues) == 1

    def test_closer_with_trailing_whitespace_closes(self) -> None:
        assert _check_unclosed_fence(Document(_lines("```\nx\n```   \n"))) == []

    def test_indented_opener_and_closer(self) -> None:
        assert _check_unclosed_fence(Document(_lines("  ```\nx\n  ```\n"))) == []

    def test_blank_line_inside_fence_does_not_close(self) -> None:
        issues = _check_unclosed_fence(Document(_lines("```\n\nx\n")))
        assert len(issues) == 1

    def test_second_fence_after_closed_one(self) -> None:
        issues = _check_unclosed_fence(Document(_lines("```\na\n```\n\n~~~\nb\n")))
        assert len(issues) == 1
        assert issues[0].line == 5
        assert "'~~~'" in issues[0].message


# ---------------------------------------------------------------------------
# _check_frontmatter
# ---------------------------------------------------------------------------


class TestCheckFrontmatter:
    def test_missing_frontmatter(self) -> None:
        issues = _check_frontmatter("# nothing\n", Path("x.md"))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "frontmatter-parse", 1)
        assert "frontmatter" in i.message

    def test_valid_project_has_no_issues(self) -> None:
        assert _check_frontmatter(_fm(), Path("x.md")) == []

    def test_legacy_key_warns_with_line_and_is_accepted(self) -> None:
        text = _fm(doc_format_version="<drop>", format_version=2)
        issues = _check_frontmatter(text, Path("x.md"))
        assert [i.code for i in issues] == ["deprecated-format-version-key"]
        i = issues[0]
        assert i.severity == "warning"
        assert "format_version" in i.message
        assert i.line == len(text.splitlines())

    def test_legacy_key_ignored_when_new_key_present(self) -> None:
        text = _fm(format_version=1)
        assert _check_frontmatter(text, Path("x.md")) == []

    def test_neither_key_is_wrong_version_none(self) -> None:
        text = _fm(doc_format_version="<drop>")
        issues = _check_frontmatter(text, Path("x.md"))
        assert [i.code for i in issues] == ["wrong-format-version"]
        assert "None" in issues[0].message

    def test_wrong_version_reports_value_line_and_stops(self) -> None:
        text = _fm(doc_format_version=3)
        issues = _check_frontmatter(text, Path("x.md"))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code) == ("error", "wrong-format-version")
        assert "3" in i.message and "expected 2" in i.message
        assert i.line == len(text.splitlines())

    def test_legacy_wrong_value_still_wrong(self) -> None:
        text = _fm(doc_format_version="<drop>", format_version=1)
        codes = [i.code for i in _check_frontmatter(text, Path("x.md"))]
        assert codes == ["deprecated-format-version-key", "wrong-format-version"]

    def test_missing_field_error_names_field_and_line(self) -> None:
        text = _fm(title="<drop>")
        issues = _check_frontmatter(text, Path("x.md"))
        i = _only(issues, "frontmatter-missing-field")
        assert i.severity == "error"
        assert "'title'" in i.message
        assert i.line == len(text.splitlines())

    def test_missing_nested_field_uses_dotted_path(self) -> None:
        text = _fm(_tail="language:\n  label: English\nproject:\n  domain: d\n")
        issues = _check_frontmatter(text, Path("x.md"))
        i = _only(issues, "frontmatter-missing-field")
        assert "'language.code'" in i.message

    def test_missing_field_does_not_also_report_null(self) -> None:
        text = _fm(title="<drop>")
        codes = [i.code for i in _check_frontmatter(text, Path("x.md"))]
        assert "frontmatter-null-in-project" not in codes

    def test_null_in_project_mode_errors(self) -> None:
        text = _fm(title="null")
        issues = _check_frontmatter(text, Path("x.md"))
        i = _only(issues, "frontmatter-null-in-project")
        assert i.severity == "error"
        assert "'title'" in i.message
        assert i.line == len(text.splitlines())

    def test_null_in_starter_mode_ok(self) -> None:
        text = _fm(title="null", _tail="language:\n  code: en\nproject:\n  domain: null\n")
        assert _check_frontmatter(text, Path("x.md")) == []

    def test_missing_project_domain_is_missing_error_not_starter(self) -> None:
        text = _fm(_tail="language:\n  code: en\nproject:\n  other: 1\n")
        issues = _check_frontmatter(text, Path("x.md"))
        assert "frontmatter-missing-field" in [i.code for i in issues]

    def test_unknown_agent_state_warns(self) -> None:
        text = _fm(agent_state="bogus")
        issues = _check_frontmatter(text, Path("x.md"))
        i = _only(issues, "unknown-agent-state")
        assert i.severity == "warning"
        assert "'bogus'" in i.message
        assert "complete, needs_session_zero, ready" in i.message
        assert i.line == len(text.splitlines())

    def test_valid_agent_states_ok(self) -> None:
        for state in ("needs_session_zero", "ready", "complete"):
            assert _check_frontmatter(_fm(agent_state=state), Path("x.md")) == []

    def test_null_agent_state_ok(self) -> None:
        assert _check_frontmatter(_fm(agent_state="null"), Path("x.md")) == []


# ---------------------------------------------------------------------------
# _check_anchor_pairing
# ---------------------------------------------------------------------------


class TestAnchorPairing:
    def test_paired_ok(self) -> None:
        assert (
            _check_anchor_pairing(Document(_lines("<!-- @anchor: a -->\nx\n<!-- @end: a -->")))
            == []
        )

    def test_duplicate_anchor(self) -> None:
        ls = _lines("<!-- @anchor: a -->\n<!-- @anchor: a -->\n<!-- @end: a -->")
        issues = _check_anchor_pairing(Document(ls))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "duplicate-anchor", 2)
        assert "@anchor: a" in i.message and "line 1" in i.message

    def test_duplicate_end(self) -> None:
        ls = _lines("<!-- @anchor: a -->\n<!-- @end: a -->\n\n<!-- @end: a -->")
        issues = _check_anchor_pairing(Document(ls))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "duplicate-end", 4)
        assert "@end: a" in i.message and "line 2" in i.message

    def test_anchor_without_end(self) -> None:
        issues = _check_anchor_pairing(Document(_lines("x\n<!-- @anchor: a -->\n")))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "anchor-no-end", 2)
        assert "@anchor: a" in i.message

    def test_end_without_anchor(self) -> None:
        issues = _check_anchor_pairing(Document(_lines("x\ny\n<!-- @end: a -->\n")))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "end-no-anchor", 3)
        assert "@end: a" in i.message

    def test_unmatched_reported_sorted_by_name(self) -> None:
        ls = _lines("<!-- @anchor: b -->\n<!-- @anchor: a -->")
        issues = _check_anchor_pairing(Document(ls))
        assert [i.message.split()[1] for i in issues] == ["a", "b"]
        assert [i.line for i in issues] == [2, 1]

    def test_anchors_in_fence_ignored(self) -> None:
        ls = _lines("```\n<!-- @anchor: a -->\n<!-- @end: z -->\n```")
        assert _check_anchor_pairing(Document(ls)) == []

    def test_markers_must_stand_alone(self) -> None:
        assert _check_anchor_pairing(Document(_lines("text <!-- @anchor: a -->"))) == []
        assert _check_anchor_pairing(Document(_lines("<!-- @anchor: a --> trailing"))) == []

    def test_indented_markers_match(self) -> None:
        ls = _lines("  <!-- @anchor: a -->  \n  <!-- @end: a -->  ")
        assert _check_anchor_pairing(Document(ls)) == []

    def test_first_declared_line_is_kept_for_unmatched(self) -> None:
        # Duplicate must not overwrite the recorded first line.
        ls = _lines("<!-- @anchor: a -->\nx\n<!-- @anchor: a -->")
        issues = _check_anchor_pairing(Document(ls))
        no_end = _only(issues, "anchor-no-end")
        assert no_end.line == 1

    def test_first_end_line_is_kept(self) -> None:
        ls = _lines("<!-- @end: a -->\nx\n<!-- @end: a -->")
        issues = _check_anchor_pairing(Document(ls))
        assert _only(issues, "end-no-anchor").line == 1


# ---------------------------------------------------------------------------
# _check_entry_link_targets
# ---------------------------------------------------------------------------


class TestEntryLinkTargets:
    def test_ok(self) -> None:
        ls = _lines('<!-- @rule: R-AB-1 -->\n<a id="r-ab-1"></a>\n')
        assert _check_entry_link_targets(Document(ls)) == []

    def test_all_kinds_checked(self) -> None:
        for kind in ("rule", "da", "session"):
            ls = _lines(f"<!-- @{kind}: X-1 -->\nno target\n")
            issues = _check_entry_link_targets(Document(ls))
            assert [i.code for i in issues] == ["entry-no-link-target"], kind

    def test_unknown_kind_ignored(self) -> None:
        assert _check_entry_link_targets(Document(_lines("<!-- @other: X-1 -->\n"))) == []

    def test_no_target_message_and_line(self) -> None:
        ls = _lines("intro\n<!-- @da: DA-Q1-1 -->\nbody\n")
        issues = _check_entry_link_targets(Document(ls))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "entry-no-link-target", 2)
        assert "@da: DA-Q1-1" in i.message and 'id="da-q1-1"' in i.message

    def test_target_within_three_lines_ok(self) -> None:
        ls = _lines('<!-- @rule: R-1 -->\n\n\n<a id="r-1"></a>\n')
        assert _check_entry_link_targets(Document(ls)) == []

    def test_target_four_lines_away_not_found(self) -> None:
        ls = _lines('<!-- @rule: R-1 -->\n\n\n\n<a id="r-1"></a>\n')
        assert [i.code for i in _check_entry_link_targets(Document(ls))] == ["entry-no-link-target"]

    def test_target_on_marker_line_itself_not_counted(self) -> None:
        ls = _lines('<!-- @rule: R-1 -->\nx\ny\nz\n<a id="r-1"></a>')
        assert [i.code for i in _check_entry_link_targets(Document(ls))] == ["entry-no-link-target"]

    def test_target_on_last_line_found(self) -> None:
        ls = _lines('<!-- @rule: R-1 -->\n<a id="r-1"></a>')
        assert _check_entry_link_targets(Document(ls)) == []

    def test_fenced_target_does_not_count(self) -> None:
        ls = _lines('<!-- @rule: R-1 -->\n```\n<a id="r-1"></a>\n```\n')
        assert [i.code for i in _check_entry_link_targets(Document(ls))] == ["entry-no-link-target"]

    def test_id_mismatch_reports_target_line(self) -> None:
        ls = _lines('<!-- @rule: R-1 -->\n\n<a id="r-2"></a>\n')
        issues = _check_entry_link_targets(Document(ls))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "entry-id-mismatch", 3)
        assert 'id="r-1"' in i.message and 'id="r-2"' in i.message

    def test_id_match_is_case_insensitive_on_marker(self) -> None:
        ls = _lines('<!-- @rule: R-AB-1 -->\n<a id="r-ab-1"></a>')
        assert _check_entry_link_targets(Document(ls)) == []

    def test_duplicate_entry_flagged_once_and_skips_lookahead(self) -> None:
        ls = _lines('<!-- @rule: R-1 -->\n<a id="r-1"></a>\n<!-- @rule: r-1 -->\nnothing\n')
        issues = _check_entry_link_targets(Document(ls))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "duplicate-entry", 3)
        assert "@rule: r-1" in i.message and "line 1" in i.message

    def test_duplicate_across_kinds(self) -> None:
        ls = _lines('<!-- @rule: X-1 -->\n<a id="x-1"></a>\n<!-- @da: X-1 -->\n<a id="x-1"></a>')
        assert [i.code for i in _check_entry_link_targets(Document(ls))] == ["duplicate-entry"]

    def test_first_line_preserved_across_multiple_duplicates(self) -> None:
        ls = _lines(
            '<!-- @rule: R-1 -->\n<a id="r-1"></a>\n<!-- @rule: R-1 -->\n<!-- @rule: R-1 -->\n'
        )
        issues = _check_entry_link_targets(Document(ls))
        assert [i.line for i in issues] == [3, 4]
        assert all("line 1" in i.message for i in issues)

    def test_fenced_marker_ignored(self) -> None:
        ls = _lines("```\n<!-- @rule: R-1 -->\n```\n")
        assert _check_entry_link_targets(Document(ls)) == []


# ---------------------------------------------------------------------------
# _check_cross_links
# ---------------------------------------------------------------------------

_STARTER_FM = _fm(_tail="language:\n  code: en\nproject:\n  domain: null\n")


class TestCrossLinks:
    def test_heading_slug_resolves(self) -> None:
        text = _fm() + "## My Heading\n\nsee [x](#my-heading)\n"
        assert _cross_links(text) == []

    def test_duplicate_heading_slugs_disambiguated(self) -> None:
        text = _fm() + "## Dup\n## Dup\n## Dup\n\n[a](#dup) [b](#dup-1) [c](#dup-2) [d](#dup-3)\n"
        issues = _cross_links(text)
        assert len(issues) == 1
        assert "[d](#dup-3)" in issues[0].message

    def test_heading_levels_1_to_6_and_not_7(self) -> None:
        text = _fm() + "# a1\n###### a6\n####### a7\n\n[x](#a1) [y](#a6) [z](#a7)\n"
        issues = _cross_links(text)
        assert len(issues) == 1 and "#a7" in issues[0].message

    def test_a_id_resolves(self) -> None:
        text = _fm() + '<a id="foo"></a>\n[x](#foo)\n'
        assert _cross_links(text) == []

    def test_multiple_a_ids_on_one_line(self) -> None:
        text = _fm() + '<a id="foo"></a> <a id="bar"></a>\n[x](#foo) [y](#bar)\n'
        assert _cross_links(text) == []

    def test_broken_link_error_fields(self) -> None:
        text = _fm() + "\nsee [the thing](#nope) ok\n"
        ls = _lines(text)
        issues = _cross_links(text)
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code) == ("error", "broken-cross-link")
        assert "[the thing](#nope)" in i.message
        assert i.line == len(ls)

    def test_each_broken_link_on_line_reported(self) -> None:
        text = _fm() + "[a](#x) [b](#y)\n"
        assert len(_cross_links(text)) == 2

    def test_inline_code_span_ignored(self) -> None:
        text = _fm() + "use `[a](#x)` syntax\n"
        assert _cross_links(text) == []

    def test_fenced_link_ignored(self) -> None:
        text = _fm() + "```\n[a](#x)\n```\n"
        assert _cross_links(text) == []

    def test_fenced_heading_is_not_a_target(self) -> None:
        text = _fm() + "```\n## Hidden\n```\n[a](#hidden)\n"
        assert len(_cross_links(text)) == 1

    def test_fenced_a_id_is_not_a_target(self) -> None:
        text = _fm() + '```\n<a id="hid"></a>\n```\n[a](#hid)\n'
        assert len(_cross_links(text)) == 1

    def test_starter_illustrative_targets_downgraded_to_info(self) -> None:
        for target in ("r-chunk-4", "r-xxx-a", "da-q1-2", "da-xxx", "q-001"):
            text = _STARTER_FM + f"[x](#{target})\n"
            issues = _cross_links(text)
            assert [i.severity for i in issues] == ["info"], target

    def test_starter_non_illustrative_still_error(self) -> None:
        text = _STARTER_FM + "[x](#real-thing)\n"
        assert [i.severity for i in _cross_links(text)] == ["error"]

    def test_starter_illustrative_pattern_is_anchored(self) -> None:
        for target in ("pre-r-chunk-4", "r-chunk-4-post", "q-0001", "da-q1-x"):
            text = _STARTER_FM + f"[x](#{target})\n"
            issues = _cross_links(text)
            assert [i.severity for i in issues] == ["error"], target

    def test_project_mode_illustrative_target_is_error(self) -> None:
        text = _fm() + "[x](#r-chunk-4)\n"
        assert [i.severity for i in _cross_links(text)] == ["error"]

    def test_no_frontmatter_is_not_starter(self) -> None:
        text = "[x](#r-chunk-4)\n"
        assert [i.severity for i in _cross_links(text)] == ["error"]


# ---------------------------------------------------------------------------
# _check_filename_version
# ---------------------------------------------------------------------------


def _doc(
    *, file_name: str = '"demo"', version: str = '"1.0"', extra: str = "", domain: str = "demo"
) -> str:
    return (
        "---\n"
        "doc_format_version: 2\n"
        f"version: {version}\n"
        f"file_name: {file_name}\n"
        f"project:\n  domain: {domain}\n"
        "---\n" + extra
    )


class TestFilenameVersion:
    def test_no_frontmatter_no_issues(self) -> None:
        assert _check_filename_version(Path("x.md"), "# hi\n") == []

    def test_starter_skips_checks(self) -> None:
        text = _doc(domain="null", extra="<!-- @anchor: changelog -->\n### v9\n")
        assert _check_filename_version(Path("wrong.md"), text) == []

    def test_clean_view_name_ok(self) -> None:
        assert _check_filename_version(Path("demo_v1.0.md"), _doc()) == []

    def test_clean_view_name_mismatch(self) -> None:
        issues = _check_filename_version(Path("other.md"), _doc())
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "filename-mismatch", 0)
        assert "'other.md'" in i.message and "'demo_v1.0.md'" in i.message

    def test_source_name_ok_and_mismatch(self) -> None:
        text = _doc(extra="<!-- @anchor: framework.core -->\n")
        assert _check_filename_version(Path("demo_v1.0-source.md"), text) == []
        issues = _check_filename_version(Path("demo_v1.0.md"), text)
        assert len(issues) == 1
        assert "'demo_v1.0-source.md'" in issues[0].message

    def test_missing_file_name_skips_filename_check(self) -> None:
        text = _doc(file_name="null")
        assert _check_filename_version(Path("anything.md"), text) == []

    def test_missing_version_skips_filename_check(self) -> None:
        text = _doc(version="null")
        assert _check_filename_version(Path("anything.md"), text) == []

    def test_empty_file_name_skips(self) -> None:
        assert _check_filename_version(Path("x.md"), _doc(file_name='""')) == []

    def test_file_name_key_absent_skips(self) -> None:
        text = '---\ndoc_format_version: 2\nversion: "1.0"\nproject:\n  domain: d\n---\n'
        assert _check_filename_version(Path("x.md"), text) == []

    def test_non_string_version_error(self) -> None:
        text = _doc(version="1.10")
        issues = _check_filename_version(Path("demo_v1.1.md"), text)
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "version-not-string", 0)
        assert "1.1" in i.message and "quoted" in i.message

    def test_int_version_error(self) -> None:
        issues = _check_filename_version(Path("x.md"), _doc(version="2"))
        assert [i.code for i in issues] == ["version-not-string"]

    def test_changelog_top_entry_mismatch(self) -> None:
        extra = (
            "<!-- @anchor: changelog -->\n\n### v0.9 — old\n### v1.0 — new\n"
            "<!-- @end: changelog -->\n"
        )
        issues = _check_filename_version(Path("demo_v1.0.md"), _doc(extra=extra))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "changelog-version-mismatch", 0)
        assert "v0.9" in i.message and "v1.0" in i.message

    def test_changelog_top_entry_match(self) -> None:
        extra = "<!-- @anchor: changelog -->\n### v1.0 — first\n<!-- @end: changelog -->\n"
        assert _check_filename_version(Path("demo_v1.0.md"), _doc(extra=extra)) == []

    def test_changelog_heading_before_anchor_ignored(self) -> None:
        extra = (
            "### v0.1 — before\n<!-- @anchor: changelog -->\n### v1.0 — first\n"
            "<!-- @end: changelog -->\n"
        )
        assert _check_filename_version(Path("demo_v1.0.md"), _doc(extra=extra)) == []

    def test_changelog_without_h3_ok(self) -> None:
        extra = "<!-- @anchor: changelog -->\nnothing\n<!-- @end: changelog -->\n"
        assert _check_filename_version(Path("demo_v1.0.md"), _doc(extra=extra)) == []

    def test_changelog_check_runs_even_with_wrong_filename(self) -> None:
        extra = "<!-- @anchor: changelog -->\n### v2.0\n<!-- @end: changelog -->\n"
        codes = [i.code for i in _check_filename_version(Path("bad.md"), _doc(extra=extra))]
        assert codes == ["filename-mismatch", "changelog-version-mismatch"]

    def test_changelog_anchor_must_be_alone_on_line(self) -> None:
        extra = "x <!-- @anchor: changelog -->\n### v9\n"
        assert _check_filename_version(Path("demo_v1.0.md"), _doc(extra=extra)) == []

    def test_changelog_anchor_inside_fenced_text_still_regex_matched_at_line_start(self) -> None:
        extra = "<!-- @anchor: changelog -->   \n### v1.0   \n"
        assert _check_filename_version(Path("demo_v1.0.md"), _doc(extra=extra)) == []


# ---------------------------------------------------------------------------
# section text / table rows / _check_id_uniqueness
# ---------------------------------------------------------------------------


class TestSections:
    def test_extract_section_returns_inner_text(self) -> None:
        t = "a\n<!-- @anchor: s -->\nbody\n<!-- @end: s -->\nz\n"
        assert Document(t).section_text("s") == "\nbody\n"

    def test_extract_section_missing(self) -> None:
        assert Document("nothing").section_text("s") is None

    def test_extract_section_regex_chars_escaped(self) -> None:
        t = "<!-- @anchor: a.b -->\nx\n<!-- @end: a.b -->\n"
        assert Document(t).section_text("a.b") == "\nx\n"
        assert Document(t).section_text("aXb") is None

    def test_extract_section_requires_end_with_same_id(self) -> None:
        t = "<!-- @anchor: s -->\nbody\n<!-- @end: other -->\n"
        assert Document(t).section_text("s") is None

    def test_extract_section_indented_markers(self) -> None:
        t = "\t<!-- @anchor: s -->\nb\n  <!-- @end: s -->\n"
        assert Document(t).section_text("s") == "\nb\n"

    def test_table_first_column_basic(self) -> None:
        sec = "| ID | Name |\n|---|---|\n| Q-001 | a |\n| Q-002 | b |\n"
        assert _first_column(sec) == ["Q-001", "Q-002"]

    def test_table_header_row_excluded(self) -> None:
        sec = "| ID |\n| --- |\n| x |\n"
        assert _first_column(sec) == ["x"]

    def test_table_separator_with_colons(self) -> None:
        sec = "| A | B |\n|:--|--:|\n| x | y |\n"
        assert _first_column(sec) == ["x"]

    def test_rows_before_separator_not_collected(self) -> None:
        assert _first_column("| a | b |\n| c | d |\n") == []

    def test_table_ends_at_non_table_line(self) -> None:
        sec = "|a|\n|-|\n| x |\ntext\n| y |\n"
        assert _first_column(sec) == ["x"]

    def test_two_tables(self) -> None:
        sec = "|a|\n|-|\n|x|\n\n|b|\n|-|\n|y|\n"
        assert _first_column(sec) == ["x", "y"]

    def test_cells_stripped(self) -> None:
        sec = "|a|\n|-|\n|   x   | z |\n"
        assert _first_column(sec) == ["x"]

    def test_indented_table_lines(self) -> None:
        sec = "  |a|\n  |-|\n  |x|\n"
        assert _first_column(sec) == ["x"]


def _sec(name: str, rows: list[str]) -> str:
    body = "\n".join(f"| {r} | desc |" for r in rows)
    return f"<!-- @anchor: {name} -->\n| ID | D |\n|---|---|\n{body}\n<!-- @end: {name} -->\n"


class TestIdUniqueness:
    def test_clean(self) -> None:
        text = _sec("queue", ["Q-001", "Q-002"]) + _sec("tracker", ["Q-003", "T-000"])
        assert _check_id_uniqueness(Document(text)) == []

    def test_duplicate_queue_id(self) -> None:
        text = _sec("queue", ["Q-001", "Q-001"])
        issues = _check_id_uniqueness(Document(text))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "duplicate-queue-id", 0)
        assert "Q-001" in i.message

    def test_triple_queue_id_reports_twice(self) -> None:
        text = _sec("queue", ["Q-001", "Q-001", "Q-001"])
        assert len(_check_id_uniqueness(Document(text))) == 2

    def test_non_q_rows_ignored_in_queue(self) -> None:
        text = _sec("queue", ["T-001", "T-001", "foo", "foo"])
        assert _check_id_uniqueness(Document(text)) == []

    def test_queue_id_pattern_anchored(self) -> None:
        text = _sec("queue", ["Q-1a", "Q-1a", "xQ-1", "xQ-1", "Q-", "Q-"])
        assert _check_id_uniqueness(Document(text)) == []

    def test_duplicate_tracker_id_q_and_t(self) -> None:
        text = _sec("tracker", ["T-001", "T-001", "Q-002", "Q-002"])
        issues = _check_id_uniqueness(Document(text))
        assert [i.code for i in issues] == ["duplicate-tracker-id"] * 2
        assert issues[0].severity == "error"
        assert "T-001" in issues[0].message and "Q-002" in issues[1].message

    def test_tracker_id_pattern_anchored(self) -> None:
        text = _sec("tracker", ["X-001", "X-001", "T-", "T-"])
        assert _check_id_uniqueness(Document(text)) == []

    def test_tracker_word_ids(self) -> None:
        text = _sec("tracker", ["T-abc_1", "T-abc_1"])
        assert [i.code for i in _check_id_uniqueness(Document(text))] == ["duplicate-tracker-id"]

    def test_overlap_between_queue_and_tracker(self) -> None:
        text = _sec("queue", ["Q-001", "Q-002"]) + _sec("tracker", ["Q-002", "Q-001"])
        issues = _check_id_uniqueness(Document(text))
        assert [i.code for i in issues] == ["id-in-queue-and-tracker"] * 2
        assert issues[0].severity == "error"
        assert "Q-001" in issues[0].message and "Q-002" in issues[1].message
        assert "both the queue and the tracker" in issues[0].message

    def test_t_ids_do_not_overlap(self) -> None:
        text = _sec("tracker", ["T-001"])
        assert _check_id_uniqueness(Document(text)) == []

    def test_no_sections(self) -> None:
        assert _check_id_uniqueness(Document("nothing")) == []

    def test_duplicates_in_each_section_independent(self) -> None:
        # A queue id and a tracker id with the same value is overlap, not duplicate.
        text = _sec("queue", ["Q-005"]) + _sec("tracker", ["Q-005"])
        codes = [i.code for i in _check_id_uniqueness(Document(text))]
        assert codes == ["id-in-queue-and-tracker"]

    def test_queue_header_not_counted(self) -> None:
        text = (
            "<!-- @anchor: queue -->\n| Q-001 | h |\n|---|---|\n| Q-001 | r |\n"
            "<!-- @end: queue -->\n"
        )
        # header row Q-001 precedes the separator, so only one counted
        assert _check_id_uniqueness(Document(text)) == []


# ---------------------------------------------------------------------------
# Anchor preservation and append-only
# ---------------------------------------------------------------------------


class TestAnchorPreservation:
    def test_removed_anchor(self) -> None:
        prior = "<!-- @anchor: a -->\n<!-- @end: a -->\n"
        issues = _check_anchor_preservation(Document(prior), Document(""))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "anchor-removed", 0)
        assert "'a'" in i.message

    def test_all_entry_kinds_tracked(self) -> None:
        prior = "<!-- @rule: R-1 -->\n<!-- @da: D-1 -->\n<!-- @session: S-1 -->\n"
        issues = _check_anchor_preservation(Document(prior), Document(""))
        assert [i.message.split("'")[1] for i in issues] == ["D-1", "R-1", "S-1"]

    def test_unchanged_ok_and_additions_ok(self) -> None:
        prior = "<!-- @anchor: a -->\n"
        assert (
            _check_anchor_preservation(Document(prior), Document(prior + "<!-- @anchor: b -->\n"))
            == []
        )

    def test_living_anchor_exempt_but_others_not(self) -> None:
        prior = "<!-- @anchor: synthesis -->\n<!-- @anchor: synthesis2 -->\n"
        issues = _check_anchor_preservation(Document(prior), Document(""))
        assert [i.message.split("'")[1] for i in issues] == ["synthesis2"]

    def test_fenced_anchor_not_collected(self) -> None:
        prior = "```\n<!-- @anchor: a -->\n<!-- @rule: R-1 -->\n```\n"
        assert _check_anchor_preservation(Document(prior), Document("")) == []

    def test_non_standalone_marker_not_collected(self) -> None:
        prior = "text <!-- @anchor: a -->\n"
        assert _check_anchor_preservation(Document(prior), Document("")) == []


def _refs(*lines: str) -> str:
    return "<!-- @anchor: references -->\n" + "\n".join(lines) + "\n<!-- @end: references -->\n"


def _cl(*lines: str) -> str:
    return "<!-- @anchor: changelog -->\n" + "\n".join(lines) + "\n<!-- @end: changelog -->\n"


class TestAppendOnly:
    def test_identical_ok(self) -> None:
        t = _refs("### v1", "- a") + _cl("### v1.0")
        assert _check_append_only(t, t) == []

    def test_da_removed(self) -> None:
        prior = "<!-- @da: DA-1 -->\n<!-- @da: DA-2 -->\n"
        issues = _check_append_only(prior, "<!-- @da: DA-2 -->\n")
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "da-removed", 0)
        assert "'DA-1'" in i.message and "append-only" in i.message

    def test_da_added_ok(self) -> None:
        assert _check_append_only("", "<!-- @da: DA-1 -->\n") == []

    def test_references_h3_removed(self) -> None:
        prior = _refs("### Round 1", "### Round 2")
        new = _refs("### Round 2")
        issues = _check_append_only(prior, new)
        assert [i.code for i in issues] == ["references-entry-removed"]
        i = issues[0]
        assert i.severity == "error"
        assert "References entry 'Round 1'" in i.message
        assert i.line == 0

    def test_changelog_h3_removed(self) -> None:
        prior = _cl("### v1.0", "### v0.9")
        new = _cl("### v1.0")
        issues = _check_append_only(prior, new)
        assert [i.code for i in issues] == ["changelog-entry-removed"]
        assert "Changelog entry 'v0.9'" in issues[0].message

    def test_section_missing_in_new_removes_all_h3s(self) -> None:
        prior = _cl("### v1.0") + _refs("### R")
        issues = _check_append_only(prior, "")
        assert sorted(i.code for i in issues) == [
            "changelog-entry-removed",
            "references-entry-removed",
        ]

    def test_h3_renamed_counts_as_removed(self) -> None:
        issues = _check_append_only(_cl("### v1.0"), _cl("### v1.0b"))
        assert [i.code for i in issues] == ["changelog-entry-removed"]

    def test_h3_added_ok(self) -> None:
        assert _check_append_only(_cl("### v0.9"), _cl("### v1.0", "### v0.9")) == []

    def test_h3_only_in_other_section_not_counted(self) -> None:
        prior = _refs("### R") + _cl("### C")
        new = _refs("### C") + _cl("### R")
        codes = sorted(i.code for i in _check_append_only(prior, new))
        assert codes == ["changelog-entry-removed", "references-entry-removed"]

    def test_h4_not_counted_as_h3(self) -> None:
        assert _check_append_only(_cl("#### deep"), _cl("")) == []

    def test_tracker_row_removed(self) -> None:
        prior = _sec("tracker", ["T-001", "Q-002"])
        new = _sec("tracker", ["Q-002"])
        issues = _check_append_only(prior, new)
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "tracker-row-removed", 0)
        assert "T-001" in i.message and "append-only" in i.message

    def test_tracker_rows_reported_sorted(self) -> None:
        prior = _sec("tracker", ["Q-003", "Q-001", "T-002"])
        issues = _check_append_only(prior, "")
        assert [i.message.split()[2] for i in issues] == ["Q-001", "Q-003", "T-002"]

    def test_tracker_seed_placeholder_exempt(self) -> None:
        prior = _sec("tracker", ["T-000", "Q-001"])
        new = _sec("tracker", ["Q-001"])
        assert _check_append_only(prior, new) == []

    def test_tracker_non_matching_ids_ignored(self) -> None:
        prior = _sec("tracker", ["foo", "X-1", "Q-"])
        assert _check_append_only(prior, "") == []

    def test_tracker_row_added_ok(self) -> None:
        assert (
            _check_append_only(_sec("tracker", ["Q-001"]), _sec("tracker", ["Q-001", "Q-2"])) == []
        )

    def test_reference_bullet_removed(self) -> None:
        prior = _refs("- source A", "- source B")
        new = _refs("- source B")
        issues = _check_append_only(prior, new)
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("error", "references-bullet-removed", 0)
        assert "reference '- source A'" in i.message

    def test_reference_bullet_truncated_over_60(self) -> None:
        long = "- " + "x" * 80
        issues = _check_append_only(_refs(long), _refs("- other"))
        msg = issues[0].message
        assert "…" in msg
        shown = long[:57] + "…"
        assert f"'{shown}'" in msg

    def test_reference_bullet_exactly_60_not_truncated(self) -> None:
        exact = "- " + "y" * 58
        assert len(exact) == 60
        issues = _check_append_only(_refs(exact), _refs("- other"))
        assert f"'{exact}'" in issues[0].message
        assert "…" not in issues[0].message

    def test_reference_bullet_61_truncated(self) -> None:
        s = "- " + "y" * 59
        assert len(s) == 61
        issues = _check_append_only(_refs(s), _refs("- other"))
        assert f"'{s[:57]}…'" in issues[0].message

    def test_reference_bullets_sorted(self) -> None:
        issues = _check_append_only(_refs("- b", "- a"), _refs("- c"))
        assert "- a" in issues[0].message and "- b" in issues[1].message

    def test_issue_order_da_then_sections_then_tracker_then_bullets(self) -> None:
        prior = (
            "<!-- @da: D-1 -->\n"
            + _refs("### R", "- ref")
            + _cl("### C")
            + _sec("tracker", ["Q-001"])
        )
        codes = [i.code for i in _check_append_only(prior, "")]
        assert codes == [
            "da-removed",
            "references-entry-removed",
            "changelog-entry-removed",
            "tracker-row-removed",
            "references-bullet-removed",
        ]


class TestReferenceBullets:
    def test_markers(self) -> None:
        sec = "- a\n* b\n+ c\n• d\n"
        assert _reference_bullets(Document(sec)) == {"- a", "* b", "+ c", "• d"}

    def test_thematic_break_and_ordered_excluded(self) -> None:
        assert _reference_bullets(Document("---\n1. one\n-nospace\n**bold**\n")) == set()

    def test_fenced_excluded(self) -> None:
        assert _reference_bullets(Document("```\n- a\n```\n- b\n")) == {"- b"}

    def test_indented_bullet_is_stripped(self) -> None:
        assert _reference_bullets(Document("   - nested\n")) == {"- nested"}

    def test_empty_line_not_a_bullet(self) -> None:
        assert _reference_bullets(Document("\n\n")) == set()


# ---------------------------------------------------------------------------
# Brief context slots
# ---------------------------------------------------------------------------


def _brief(slot: str, value: str) -> str:
    return f"<!-- @brief-start -->\nintro\n\n{slot}\n{value}\n\nnext\n<!-- @brief-end -->\n"


_DA_SECTION = (
    '<!-- @anchor: discarded -->\n<!-- @da: DA-1 -->\n<a id="da-1"></a>\n<!-- @end: discarded -->\n'
)
_RULE_SECTION = "<!-- @anchor: rules -->\n<!-- @rule: R-1 -->\n<!-- @end: rules -->\n"


class TestBriefSlots:
    def _run(self, text: str) -> list[Issue]:
        return _check_brief_context_slots(text, Document(text))

    def test_no_brief(self) -> None:
        assert self._run(_DA_SECTION) == []

    def test_none_with_live_da_warns(self) -> None:
        text = "top\n" + _brief("Already-rejected approaches:", "None.") + _DA_SECTION
        issues = self._run(text)
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == (
            "warning",
            "brief-slot-empty-but-section-non-empty",
            2,
        )
        assert "'Already-rejected approaches'" in i.message
        assert "[discarded]" in i.message and "'None.'" in i.message

    def test_rule_slot(self) -> None:
        text = _brief("Active rules that constrain new conclusions:", "None") + _RULE_SECTION
        issues = self._run(text)
        assert len(issues) == 1
        assert "[rules]" in issues[0].message
        assert "'None'" in issues[0].message

    def test_tracker_slot(self) -> None:
        text = _brief("Related prior research already settled:", "None.") + _sec(
            "tracker", ["Q-001"]
        )
        issues = self._run(text)
        assert len(issues) == 1 and "[tracker]" in issues[0].message

    def test_tracker_seed_only_is_empty(self) -> None:
        text = _brief("Related prior research already settled:", "None.") + _sec(
            "tracker", ["T-000"]
        )
        assert self._run(text) == []

    def test_empty_value_warns(self) -> None:
        text = (
            "<!-- @brief-start -->\nAlready-rejected approaches:<!-- @brief-end -->\n" + _DA_SECTION
        )
        issues = self._run(text)
        assert len(issues) == 1 and "('')" in issues[0].message

    def test_filled_value_ok(self) -> None:
        text = _brief("Already-rejected approaches:", "DA-1 covers it.") + _DA_SECTION
        assert self._run(text) == []

    def test_placeholder_value_ok(self) -> None:
        text = _brief("Already-rejected approaches:", "{{fill me}}") + _DA_SECTION
        assert self._run(text) == []

    def test_none_but_section_empty_ok(self) -> None:
        text = _brief("Already-rejected approaches:", "None.") + (
            "<!-- @anchor: discarded -->\n<!-- @end: discarded -->\n"
        )
        assert self._run(text) == []

    def test_none_but_section_missing_ok(self) -> None:
        assert self._run(_brief("Already-rejected approaches:", "None.")) == []

    def test_slot_missing_from_brief_skipped(self) -> None:
        text = _brief("Unrelated heading:", "None.") + _DA_SECTION
        assert self._run(text) == []

    def test_wrong_marker_kind_not_counted(self) -> None:
        text = _brief("Already-rejected approaches:", "None.") + (
            "<!-- @anchor: discarded -->\n<!-- @rule: R-1 -->\n<!-- @end: discarded -->\n"
        )
        assert self._run(text) == []

    def test_multiple_slots_all_reported(self) -> None:
        brief = (
            "<!-- @brief-start -->\n"
            "Already-rejected approaches:\nNone.\n\n"
            "Active rules that constrain new conclusions:\nNone.\n"
            "<!-- @brief-end -->\n"
        )
        issues = self._run(brief + _DA_SECTION + _RULE_SECTION)
        assert len(issues) == 2

    def test_brief_line_is_one_indexed_start_marker_line(self) -> None:
        text = "a\nb\nc\n" + _brief("Already-rejected approaches:", "None.") + _DA_SECTION
        assert self._run(text)[0].line == 4

    def test_brief_at_line_one(self) -> None:
        text = _brief("Already-rejected approaches:", "None.") + _DA_SECTION
        assert self._run(text)[0].line == 1

    def test_section_has_entries_unknown_marker(self) -> None:
        assert not _section_has_entries(Document(_DA_SECTION), "discarded", "@rule")
        assert _section_has_entries(Document(_DA_SECTION), "discarded", "@da")
        assert not _section_has_entries(Document(_DA_SECTION), "nope", "@da")


# ---------------------------------------------------------------------------
# Dangerous HTML
# ---------------------------------------------------------------------------


class TestDangerousHtml:
    def test_script(self) -> None:
        issues = _check_dangerous_html(Document(_lines("ok\n<script>alert(1)</script>\n")))
        assert len(issues) == 1
        i = issues[0]
        assert (i.severity, i.code, i.line) == ("warning", "unsafe-html-script", 2)
        assert "<script>" in i.message

    def test_script_case_and_space(self) -> None:
        assert len(_check_dangerous_html(Document(_lines("< SCRIPT src=x>")))) == 1

    def test_scripture_word_boundary(self) -> None:
        assert _check_dangerous_html(Document(_lines("<scripture>"))) == []

    def test_event_handler(self) -> None:
        issues = _check_dangerous_html(Document(_lines('<img src=x onerror="alert(1)">')))
        assert [(i.severity, i.code, i.line) for i in issues] == [
            ("warning", "unsafe-html-event-handler", 1)
        ]
        assert "on" in issues[0].message

    def test_event_handler_after_slash(self) -> None:
        issues = _check_dangerous_html(Document(_lines("<img/onerror=alert(1)>")))
        assert [i.code for i in issues] == ["unsafe-html-event-handler"]

    def test_event_handler_with_space_before_equals(self) -> None:
        assert len(_check_dangerous_html(Document(_lines("<a onclick = x>")))) == 1

    def test_plain_text_with_on_not_flagged(self) -> None:
        assert _check_dangerous_html(Document(_lines("<b>one=1</b> and on=3"))) == []

    def test_js_uri_attr(self) -> None:
        issues = _check_dangerous_html(Document(_lines('<a href="javascript:alert(1)">x</a>')))
        assert [(i.severity, i.code, i.line) for i in issues] == [
            ("warning", "unsafe-html-js-uri", 1)
        ]
        assert "javascript:" in issues[0].message

    def test_js_uri_markdown_link(self) -> None:
        issues = _check_dangerous_html(Document(_lines("[x](javascript:alert(1))")))
        assert [i.code for i in issues] == ["unsafe-html-js-uri"]

    def test_js_uri_single_quote_src_and_action(self) -> None:
        assert len(_check_dangerous_html(Document(_lines("<img src='JavaScript:x'>")))) == 1
        assert len(_check_dangerous_html(Document(_lines("<form action=javascript:x>")))) == 1

    def test_inline_code_ignored(self) -> None:
        assert _check_dangerous_html(Document(_lines("use `<script>` carefully"))) == []

    def test_fence_ignored(self) -> None:
        assert _check_dangerous_html(Document(_lines("```\n<script>\n```\n"))) == []

    def test_multiple_kinds_one_line_all_reported_in_order(self) -> None:
        line = '<script></script><a onclick=x href="javascript:y">'
        codes = [i.code for i in _check_dangerous_html(Document([line]))]
        assert codes == ["unsafe-html-script", "unsafe-html-event-handler", "unsafe-html-js-uri"]

    def test_line_numbers_per_issue(self) -> None:
        issues = _check_dangerous_html(Document(_lines("a\n<script>\nb\n[x](javascript:y)\n")))
        assert [i.line for i in issues] == [2, 4]


# ---------------------------------------------------------------------------
# validate_md orchestration and CLI
# ---------------------------------------------------------------------------


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


class TestValidateMd:
    def test_frontmatter_parse_bails_early(self, tmp_path: Path) -> None:
        p = _write(tmp_path / "x.md", "<!-- @anchor: a -->\n<script>\n")
        assert [i.code for i in validate_md(p)] == ["frontmatter-parse"]

    def test_wrong_version_bails_early(self, tmp_path: Path) -> None:
        p = _write(tmp_path / "x.md", "---\ndoc_format_version: 9\n---\n<script>\n")
        assert [i.code for i in validate_md(p)] == ["wrong-format-version"]

    def test_warning_only_frontmatter_does_not_bail(self, tmp_path: Path) -> None:
        text = _fm(doc_format_version="<drop>", format_version=2) + "<script>x\n"
        p = _write(tmp_path / "demo_v1.0.md", text)
        codes = [i.code for i in validate_md(p)]
        assert "deprecated-format-version-key" in codes
        assert "unsafe-html-script" in codes

    def test_all_checks_wired(self, tmp_path: Path) -> None:
        body = "```\nunclosed\n"  # unclosed-fence (also hides the rest) -> keep separate below
        text = _fm() + (
            "<!-- @anchor: a -->\n"  # anchor-no-end
            "<!-- @rule: R-1 -->\n"  # entry-no-link-target
            "[x](#missing)\n"  # broken-cross-link
            "<script>\n"  # unsafe-html-script
            + _sec("queue", ["Q-001", "Q-001"])  # duplicate-queue-id
            + "<!-- @brief-start -->\nAlready-rejected approaches:\nNone.\n<!-- @brief-end -->\n"
            + _DA_SECTION
        )
        p = _write(tmp_path / "wrong-name.md", text)  # filename-mismatch
        codes = {i.code for i in validate_md(p)}
        assert {
            "anchor-no-end",
            "entry-no-link-target",
            "broken-cross-link",
            "unsafe-html-script",
            "duplicate-queue-id",
            "brief-slot-empty-but-section-non-empty",
            "filename-mismatch",
        } <= codes
        assert body  # keep var used

    def test_unclosed_fence_wired(self, tmp_path: Path) -> None:
        p = _write(tmp_path / "demo_v1.0.md", _fm() + "```\nopen\n")
        assert "unclosed-fence" in [i.code for i in validate_md(p)]

    def test_prior_enables_diff_checks(self, tmp_path: Path) -> None:
        prior = _fm() + "<!-- @anchor: a -->\n<!-- @end: a -->\n<!-- @da: D-1 -->\n"
        new = _fm()
        pp = _write(tmp_path / "p.md", prior)
        np_ = _write(tmp_path / "demo_v1.0.md", new)
        codes = [i.code for i in validate_md(np_, pp)]
        assert "anchor-removed" in codes
        assert "da-removed" in codes
        assert "anchor-removed" not in [i.code for i in validate_md(np_)]

    def test_prior_identical_clean(self, tmp_path: Path) -> None:
        p = _write(tmp_path / "demo_v1.0.md", _fm())
        assert validate_md(p, p) == []


class TestMain:
    def _good(self, tmp_path: Path) -> Path:
        return _write(tmp_path / "demo_v1.0.md", _fm())

    def test_missing_file_returns_2(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main([str(tmp_path / "nope.md")]) == 2
        err = capsys.readouterr().err
        assert "not found" in err and "nope.md" in err

    def test_missing_prior_returns_2(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main([str(self._good(tmp_path)), "--prior", str(tmp_path / "gone.md")]) == 2
        err = capsys.readouterr().err
        assert "--prior" in err and "gone.md" in err

    def test_directory_is_not_a_file(self, tmp_path: Path) -> None:
        assert main([str(tmp_path)]) == 2

    def test_pass_human(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main([str(self._good(tmp_path))]) == 0
        out = capsys.readouterr().out
        assert "demo_v1.0.md" in out and "all mechanical checks passed" in out

    def test_errors_human(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        p = _write(tmp_path / "bad.md", _fm())
        assert main([str(p)]) == 1
        out = capsys.readouterr().out
        assert "1 error(s), 0 warning(s), 0 info" in out
        assert "filename-mismatch" in out
        assert "1 error(s)." in out

    def test_warnings_only_returns_zero(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        p = _write(tmp_path / "demo_v1.0.md", _fm() + "<script>\n")
        assert main([str(p)]) == 0
        out = capsys.readouterr().out
        assert "0 error(s), 1 warning(s), 0 info" in out
        assert "no errors (warnings/info only)" in out

    def test_info_counted(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        text = _STARTER_FM + "[x](#r-chunk-1)\n"
        p = _write(tmp_path / "s.md", text)
        assert main([str(p)]) == 0
        assert "0 error(s), 0 warning(s), 1 info" in capsys.readouterr().out

    def test_json_output(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        import json

        p = _write(tmp_path / "bad.md", _fm() + "<script>\n")
        assert main([str(p), "--json"]) == 1
        data = json.loads(capsys.readouterr().out)
        assert data["file"] == str(p)
        assert data["prior"] is None
        assert data["passed"] is False
        assert data["counts"] == {"error": 1, "warning": 1, "info": 0}
        by_code = {i["code"]: i for i in data["issues"]}
        assert by_code["unsafe-html-script"]["severity"] == "warning"
        assert by_code["unsafe-html-script"]["line"] > 0
        assert set(by_code["filename-mismatch"]) == {"severity", "code", "message", "line"}

    def test_json_passed_true_and_prior(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import json

        p = self._good(tmp_path)
        assert main([str(p), "--prior", str(p), "--json"]) == 0
        data = json.loads(capsys.readouterr().out)
        assert data["passed"] is True
        assert data["prior"] == str(p)
        assert data["issues"] == []

    def test_prior_flag_runs_diff(self, tmp_path: Path) -> None:
        prior = _write(tmp_path / "prior.md", _fm() + "<!-- @da: D-1 -->\n")
        new = self._good(tmp_path)
        assert main([str(new), "--prior", str(prior)]) == 1


# ---------------------------------------------------------------------------
# Second pass: survivors from the first mutmut run
# ---------------------------------------------------------------------------


class TestSecondPass:
    def test_indented_unclosed_fence_detected(self) -> None:
        issues = _check_unclosed_fence(Document(_lines("   ```\ncode\n")))
        assert [(i.code, i.line) for i in issues] == [("unclosed-fence", 1)]

    def test_every_missing_field_reported(self) -> None:
        text = _fm(title="<drop>", date="<drop>")
        issues = _check_frontmatter(text, Path("x.md"))
        missing = [i.message for i in issues if i.code == "frontmatter-missing-field"]
        assert len(missing) == 2
        assert any("'date'" in m for m in missing) and any("'title'" in m for m in missing)

    def test_message_texts(self) -> None:
        assert "unparseable" in _check_frontmatter("x", Path("x"))[0].message
        legacy = _check_frontmatter(_fm(doc_format_version="<drop>", format_version=2), Path("x"))
        assert "deprecated key 'format_version'" in legacy[0].message
        assert "rename to 'doc_format_version'" in legacy[0].message
        wrong = _check_frontmatter(_fm(doc_format_version=3), Path("x"))
        assert "v2 Markdown only" in wrong[0].message
        v = _check_filename_version(Path("x.md"), _doc(version="1.10"))
        assert 'version: "1.10"' in v[0].message and "MINOR 10" in v[0].message

    def test_entry_scan_continues_after_fenced_marker(self) -> None:
        ls = _lines("```\n<!-- @rule: R-9 -->\n```\n<!-- @rule: R-1 -->\nnothing\n")
        issues = _check_entry_link_targets(Document(ls))
        assert [(i.code, i.line) for i in issues] == [("entry-no-link-target", 4)]

    def test_lookahead_skips_fenced_lines_and_continues(self) -> None:
        ls = _lines('<!-- @rule: R-1 -->\n```\n```\n<a id="r-1"></a>\n')
        assert _check_entry_link_targets(Document(ls)) == []

    def test_link_whose_label_is_only_inline_code_is_ignored(self) -> None:
        text = _fm() + "[`code`](#nope)\n"
        assert _cross_links(text) == []

    def test_inline_code_removed_from_label_in_message(self) -> None:
        text = _fm() + "[`c` text](#nope)\n"
        issues = _cross_links(text)
        assert "[ text](#nope)" in issues[0].message

    def test_first_column_with_spaces_and_x_edges(self) -> None:
        assert _first_column("|a|\n|-|\n|my id|x|\n") == ["my id"]
        assert _first_column("|a|\n|-|\n|X-1|x|\n") == ["X-1"]

    def test_id_overlap_message(self) -> None:
        text = _sec("queue", ["Q-001"]) + _sec("tracker", ["Q-001"])
        msg = _check_id_uniqueness(Document(text))[0].message
        assert "done items must leave the queue" in msg

    def test_append_only_message_texts(self) -> None:
        da = _check_append_only("<!-- @da: D -->\n", "")[0].message
        assert "Discarded Alternatives are append-only" in da
        ch = _check_append_only(_cl("### v1"), "")[0].message
        assert ch.endswith("— append-only")
        tr = _check_append_only(_sec("tracker", ["Q-1"]), "")[0].message
        assert "the Research Tracker is append-only" in tr
        rf = _check_append_only(_refs("- a"), "")[0].message
        assert "References are append-only" in rf

    def test_collect_anchors_continues_past_fence(self) -> None:
        prior = "```\n<!-- @anchor: hidden -->\n```\n<!-- @anchor: real -->\n"
        issues = _check_anchor_preservation(Document(prior), Document(""))
        assert [i.message.split("'")[1] for i in issues] == ["real"]

    def test_brief_later_slot_checked_after_earlier_skipped(self) -> None:
        # first slot filled (skipped), second flagged: `continue` must not become `break`
        brief = (
            "<!-- @brief-start -->\n"
            "Already-rejected approaches:\nDA-1 covers it.\n\n"
            "Active rules that constrain new conclusions:\nNone.\n"
            "<!-- @brief-end -->\n"
        )
        text = brief + _DA_SECTION + _RULE_SECTION
        issues = _check_brief_context_slots(text, Document(text))
        assert len(issues) == 1 and "[rules]" in issues[0].message

    def test_brief_later_slot_checked_after_placeholder(self) -> None:
        brief = (
            "<!-- @brief-start -->\n"
            "Already-rejected approaches:\n{{fill}}\n\n"
            "Active rules that constrain new conclusions:\nNone.\n"
            "<!-- @brief-end -->\n"
        )
        text = brief + _DA_SECTION + _RULE_SECTION
        issues = _check_brief_context_slots(text, Document(text))
        assert len(issues) == 1 and "[rules]" in issues[0].message

    def test_brief_message_text(self) -> None:
        text = _brief("Already-rejected approaches:", "None.") + _DA_SECTION
        msg = _check_brief_context_slots(text, Document(text))[0].message
        assert "preflight may have been skipped" in msg
        assert "'None relevant.'" in msg
        assert "one-line reason" in msg
        assert "none of the live entries are relevant" in msg

    def test_html_scanning_continues_after_fence(self) -> None:
        issues = _check_dangerous_html(Document(_lines("```\n<script>\n```\n<script>\n")))
        assert [i.line for i in issues] == [4]

    def test_inline_code_removed_before_html_scan(self) -> None:
        issues = _check_dangerous_html(Document(["<img `x`onerror=alert(1)>"]))
        assert [i.code for i in issues] == ["unsafe-html-event-handler"]

    def test_html_message_texts(self) -> None:
        for line, needle in (
            ("<script>", "executes when the HTML is opened"),
            ("<a onclick=x>", "event handler (on…=)"),
            ("[x](javascript:y)", "javascript: URI"),
        ):
            msg = _check_dangerous_html(Document([line]))[0].message
            assert needle in msg
            assert msg.endswith("remove it or move it inside a fenced code block")

    def test_missing_field_does_not_stop_later_checks(self, tmp_path: Path) -> None:
        text = _fm(title="<drop>") + "<script>\n"
        p = _write(tmp_path / "demo_v1.0.md", text)
        codes = [i.code for i in validate_md(p)]
        assert "frontmatter-missing-field" in codes
        assert "unsafe-html-script" in codes

    def test_help_text(self, capsys: pytest.CaptureFixture[str]) -> None:

        with pytest.raises(SystemExit) as ei:
            main(["--help"])
        assert ei.value.code == 0
        out = " ".join(capsys.readouterr().out.split())
        assert "Validate a Research Buddy v2 Markdown research document." in out
        assert "Path to the .md file to validate" in out
        assert "Optional prior version of the same file" in out
        assert "append-only checks" in out
        assert "Emit machine-readable JSON instead of a human-readable report" in out

    def test_json_is_indented_two_spaces(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        p = _write(tmp_path / "demo_v1.0.md", _fm())
        main([str(p), "--json"])
        assert capsys.readouterr().out.startswith('{\n  "file"')

    def test_human_issue_lines_use_file_name_and_line(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        p = _write(tmp_path / "demo_v1.0.md", _fm() + "<script>\n")
        main([str(p)])
        out = capsys.readouterr().out
        n = len((_fm() + "<script>").splitlines())
        assert f"demo_v1.0.md:{n}" in out
        assert "[WARNING] unsafe-html-script" in out

    def test_exact_no_error_footer(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        p = _write(tmp_path / "demo_v1.0.md", _fm() + "<script>\n")
        main([str(p)])
        assert "✔  no errors (warnings/info only)." in capsys.readouterr().out.splitlines()

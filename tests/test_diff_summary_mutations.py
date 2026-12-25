"""Targeted tests that kill mutmut survivors in `research_buddy.diff_summary`
and `research_buddy.md_common`.

They use small synthetic documents so the exact summary output (ordering,
separators, wording of each bullet) is pinned.
"""

from __future__ import annotations

from research_buddy.diff_summary import (
    _entry_blocks,
    _queue_ids,
    _tracker_ids,
    _version,
    build_downstream_action,
    build_summary,
    has_append_only_violation,
)
from research_buddy.document import line_in_fence
from research_buddy.md_common import (
    parse_frontmatter,
    set_frontmatter_scalar,
    slugify,
)


def _table(name: str, rows: list[str]) -> str:
    body = "\n".join(f"| {r} | x |" for r in rows)
    return f"<!-- @anchor: {name} -->\n| ID | D |\n|---|---|\n{body}\n<!-- @end: {name} -->\n"


def _entries(anchor: str, kind: str, items: dict[str, str]) -> str:
    out = f"<!-- @anchor: {anchor} -->\n"
    for eid, body in items.items():
        out += f'<!-- @{kind}: {eid} -->\n<a id="{eid.lower()}"></a>\n{body}\n\n'
    return out + f"<!-- @end: {anchor} -->\n"


def _doc(
    version: str = "1.0",
    queue: list[str] | None = None,
    tracker: list[str] | None = None,
    rules: dict[str, str] | None = None,
    das: dict[str, str] | None = None,
    sessions: dict[str, str] | None = None,
) -> str:
    return (
        f'---\ndoc_format_version: 2\nversion: "{version}"\n---\n'
        + _table("queue", queue or [])
        + _table("tracker", tracker or [])
        + _entries("rules", "rule", rules or {})
        + _entries("discarded", "da", das or {})
        + _entries("sessions", "session", sessions or {})
    )


class TestEntryBlocks:
    def test_blocks_span_marker_to_next_marker(self) -> None:
        text = _doc(rules={"R-A": "alpha body", "R-B": "beta body"})
        blocks = _entry_blocks(text, "rule", "rules")
        assert list(blocks) == ["R-A", "R-B"]
        assert "@rule" not in blocks["R-A"]
        assert "alpha body" in blocks["R-A"]
        assert "R-B" not in blocks["R-A"] and "beta body" not in blocks["R-A"]
        assert "beta body" in blocks["R-B"]
        assert "<!-- @end" not in blocks["R-B"]

    def test_three_blocks_each_bounded_by_next(self) -> None:
        text = _doc(rules={"R-A": "aaa", "R-B": "bbb", "R-C": "ccc"})
        blocks = _entry_blocks(text, "rule", "rules")
        assert "bbb" not in blocks["R-A"] and "ccc" not in blocks["R-A"]
        assert "aaa" not in blocks["R-B"] and "ccc" not in blocks["R-B"]
        assert "ccc" in blocks["R-C"]

    def test_missing_section_empty(self) -> None:
        assert _entry_blocks("nothing", "rule", "rules") == {}

    def test_other_kinds_ignored(self) -> None:
        text = _doc(das={"DA-1": "x"})
        assert _entry_blocks(text, "rule", "discarded") == {}


class TestIdHelpers:
    def test_queue_ids_filtered(self) -> None:
        text = _doc(queue=["Q-001", "junk", "Q-002"])
        assert _queue_ids(text) == ["Q-001", "Q-002"]

    def test_tracker_ids_filtered(self) -> None:
        text = _doc(tracker=["Q-001", "T-000", "junk"])
        assert _tracker_ids(text) == ["Q-001", "T-000"]

    def test_missing_sections_empty(self) -> None:
        assert _queue_ids("x") == [] and _tracker_ids("x") == []

    def test_version_default_question_mark(self) -> None:
        assert _version("no frontmatter") == "?"
        assert _version("---\ndoc_format_version: 2\n---\n") == "?"
        assert _version(_doc("2.3")) == "2.3"


class TestBuildSummaryExact:
    def test_no_changes_exact(self) -> None:
        d = _doc()
        assert build_summary(d, d) == (
            "<!-- @summary-start -->\n"
            "{{Narrative — 1-3 plain-language sentences on what this version "
            "accomplished. Reference rules / DAs / sessions by linked ID.}}\n\n"
            "- Version: v1.0 → v1.0\n"
            "- Append-only invariant: PASS\n"
            "<!-- @summary-end -->"
        )

    def test_queue_moves_added_and_dropped_exact_separator(self) -> None:
        old = _doc(queue=["Q-001", "Q-002", "Q-003"])
        new = _doc("1.1", queue=["Q-003", "Q-004", "Q-005"], tracker=["Q-001"])
        out = build_summary(old, new)
        assert "- Queue: Q-001 → tracker; Q-002 dropped; +Q-004; +Q-005." in out
        assert "- Version: v1.0 → v1.1\n" in out

    def test_queue_unchanged_has_no_queue_line(self) -> None:
        d = _doc(queue=["Q-001"])
        assert "- Queue:" not in build_summary(d, d)

    def test_only_added_queue_rows(self) -> None:
        out = build_summary(_doc(queue=["Q-001"]), _doc(queue=["Q-001", "Q-002"]))
        assert "- Queue: +Q-002." in out
        assert "tracker" not in out.split("- Queue:")[1].splitlines()[0]

    def test_rules_added_and_revised_exact(self) -> None:
        old = _doc(rules={"R-A": "same", "R-B": "old text"})
        new = _doc(rules={"R-A": "same", "R-B": "new text", "R-C": "fresh", "R-D": "fresh2"})
        out = build_summary(old, new)
        assert "- Adopted rules: +R-C; +R-D; revised R-B." in out

    def test_unchanged_rule_not_revised(self) -> None:
        d = _doc(rules={"R-A": "same"})
        assert "Adopted rules" not in build_summary(d, d)

    def test_removed_rule_not_listed_as_added(self) -> None:
        out = build_summary(_doc(rules={"R-A": "x"}), _doc())
        assert "Adopted rules" not in out

    def test_das_added_exact(self) -> None:
        old = _doc(das={"DA-1": "x"})
        new = _doc(das={"DA-1": "x", "DA-2": "y", "DA-3": "z"})
        out = build_summary(old, new)
        assert "- Discarded alternatives: +DA-2, +DA-3." in out

    def test_da_only_in_old_not_reported_added(self) -> None:
        out = build_summary(_doc(das={"DA-1": "x"}), _doc(das={"DA-1": "x"}))
        assert "Discarded alternatives" not in out

    def test_das_use_discarded_section_not_others(self) -> None:
        # a DA marker inside the rules section must not count
        new = _doc(rules={"R-A": "<!-- @da: DA-9 -->"})
        assert "Discarded alternatives" not in build_summary(_doc(), new)

    def test_sessions_added_exact(self) -> None:
        old = _doc(sessions={"S-1": "x"})
        new = _doc(sessions={"S-1": "x", "S-2": "y", "S-3": "z"})
        out = build_summary(old, new)
        assert "- Session notes: +S-2, +S-3." in out

    def test_sessions_use_sessions_section(self) -> None:
        new = _doc(rules={"R-A": "<!-- @session: S-9 -->"})
        assert "Session notes" not in build_summary(_doc(), new)

    def test_violation_fail_line_joins_messages(self) -> None:
        old = _doc(das={"DA-1": "x", "DA-2": "y"})
        new = _doc()
        out = build_summary(old, new)
        assert "- Append-only invariant: FAIL — " in out
        fail = next(ln for ln in out.splitlines() if "FAIL" in ln)
        assert "'DA-1'" in fail and "'DA-2'" in fail
        assert "append-only; DA 'DA-2'" in fail
        assert "PASS" not in out

    def test_order_of_bullets(self) -> None:
        old = _doc(queue=["Q-001"])
        new = _doc(
            "1.1",
            tracker=["Q-001"],
            rules={"R-A": "x"},
            das={"DA-1": "x"},
            sessions={"S-1": "x"},
        )
        lines = build_summary(old, new).splitlines()
        heads = [ln.split(":")[0] for ln in lines if ln.startswith("- ")]
        assert heads == [
            "- Version",
            "- Queue",
            "- Adopted rules",
            "- Discarded alternatives",
            "- Session notes",
            "- Append-only invariant",
        ]


class TestDownstreamAction:
    def test_none_when_no_new_rules(self) -> None:
        d = _doc(rules={"R-A": "x"})
        assert build_downstream_action(d, d) is None

    def test_revised_only_is_none(self) -> None:
        assert build_downstream_action(_doc(rules={"R-A": "x"}), _doc(rules={"R-A": "y"})) is None

    def test_exact_block(self) -> None:
        old = _doc(rules={"R-A": "x"})
        new = _doc("1.1", rules={"R-A": "x", "R-NEW-1": "n", "R-NEW-2": "m"})
        assert build_downstream_action(old, new) == (
            "<!-- downstream-action-start -->\n"
            "**Downstream action required (v1.1).** "
            "New decisions adopted this session may require propagation"
            " to implementation specs or plans:\n\n"
            "- [ ] [R-NEW-1](#r-new-1) — {{downstream files or specs to update}}\n"
            "- [ ] [R-NEW-2](#r-new-2) — {{downstream files or specs to update}}\n"
            "<!-- downstream-action-end -->"
        )


class TestHasViolation:
    def test_true_and_false(self) -> None:
        old = _doc(das={"DA-1": "x"})
        assert has_append_only_violation(old, _doc()) is True
        assert has_append_only_violation(old, old) is False


# ---------------------------------------------------------------------------
# md_common
# ---------------------------------------------------------------------------


class TestSetFrontmatterScalar:
    def test_sets_value_quoted(self) -> None:
        text = "---\ntitle: null\n---\nbody\n"
        assert set_frontmatter_scalar(text, "title", "Hi") == '---\ntitle: "Hi"\n---\nbody\n'

    def test_no_frontmatter_unchanged(self) -> None:
        for t in ("", "body\ntitle: null\n", "  ---\ntitle: null\n---\n"):
            assert set_frontmatter_scalar(t, "title", "X") == t

    def test_first_line_trailing_space_still_frontmatter(self) -> None:
        out = set_frontmatter_scalar("---  \ntitle: null\n---\n", "title", "X")
        assert 'title: "X"' in out

    def test_unterminated_frontmatter_unchanged(self) -> None:
        t = "---\ntitle: null\nbody\n"
        assert set_frontmatter_scalar(t, "title", "X") == t

    def test_closing_delimiter_with_trailing_space_and_indent(self) -> None:
        out = set_frontmatter_scalar("---\ntitle: null\n---  \nbody\n", "title", "X")
        assert 'title: "X"' in out
        t = "---\ntitle: null\n  ---\ntitle: null\n"
        # an indented '---' is not a closer: file is unterminated -> unchanged
        assert set_frontmatter_scalar(t, "title", "X") == t

    def test_empty_frontmatter_block(self) -> None:
        t = "---\n---\ntitle: null\n"
        assert set_frontmatter_scalar(t, "title", "X") == t

    def test_key_only_in_body_not_touched(self) -> None:
        t = "---\nother: 1\n---\ntitle: null\n"
        assert set_frontmatter_scalar(t, "title", "X") == t

    def test_key_on_closing_boundary_line_not_touched(self) -> None:
        # key search stops before the closing delimiter
        t = "---\nother: 1\n---\n"
        assert set_frontmatter_scalar(t, "other2", "X") == t

    def test_only_first_occurrence_changed(self) -> None:
        t = "---\ntitle: null\ntitle: null\n---\n"
        out = set_frontmatter_scalar(t, "title", "X")
        assert out == '---\ntitle: "X"\ntitle: null\n---\n'

    def test_key_must_be_at_line_start(self) -> None:
        t = "---\n  title: null\nproject:\n  title: null\n---\n"
        assert set_frontmatter_scalar(t, "title", "X") == t

    def test_escapes_backslash_and_quote(self) -> None:
        out = set_frontmatter_scalar("---\nt: null\n---\n", "t", 'a\\b "c"')
        assert 't: "a\\\\b \\"c\\""' in out
        parsed, _ = parse_frontmatter(out)
        assert parsed == {"t": 'a\\b "c"'}

    def test_value_containing_colon_and_hash(self) -> None:
        out = set_frontmatter_scalar("---\nt: null\n---\n", "t", "a: b # c")
        parsed, _ = parse_frontmatter(out)
        assert parsed == {"t": "a: b # c"}

    def test_trailing_comment_preserved_and_normalised(self) -> None:
        out = set_frontmatter_scalar("---\nt: null #   why\n---\n", "t", "X")
        assert out == '---\nt: "X"  # why\n---\n'

    def test_comment_with_multiple_hashes_kept_whole(self) -> None:
        out = set_frontmatter_scalar("---\nt: null # a # b\n---\n", "t", "X")
        assert out == '---\nt: "X"  # a # b\n---\n'

    def test_comment_trailing_whitespace_stripped(self) -> None:
        out = set_frontmatter_scalar("---\nt: null # why   \n---\n", "t", "X")
        assert out == '---\nt: "X"  # why\n---\n'

    def test_no_comment_has_no_trailing_space(self) -> None:
        out = set_frontmatter_scalar("---\nt: null\n---\n", "t", "X")
        assert out.splitlines()[1] == 't: "X"'

    def test_key_with_colon_in_existing_value(self) -> None:
        out = set_frontmatter_scalar('---\nt: "a:b"\n---\n', "t", "X")
        assert out == '---\nt: "X"\n---\n'

    def test_preserves_trailing_newline_or_not(self) -> None:
        assert set_frontmatter_scalar("---\nt: null\n---\n", "t", "X").endswith("---\n")
        assert not set_frontmatter_scalar("---\nt: null\n---", "t", "X").endswith("\n")

    def test_prefix_key_not_confused(self) -> None:
        t = "---\ntitle_long: null\n---\n"
        # `title_long:` does not start with `title:`
        assert set_frontmatter_scalar(t, "title", "X") == t


class TestParseFrontmatterAndSlug:
    def test_parse_returns_dict_and_closing_line(self) -> None:
        fm, end = parse_frontmatter("---\na: 1\nb: 2\n---\nbody")
        assert fm == {"a": 1, "b": 2} and end == 4

    def test_no_frontmatter(self) -> None:
        assert parse_frontmatter("") == (None, 0)
        assert parse_frontmatter("body\n---\n") == (None, 0)

    def test_unterminated(self) -> None:
        assert parse_frontmatter("---\na: 1\n") == (None, 0)

    def test_non_dict_yaml_returns_none_with_end_line(self) -> None:
        assert parse_frontmatter("---\n- a\n- b\n---\n") == (None, 4)

    def test_invalid_yaml_returns_none_with_end_line(self) -> None:
        assert parse_frontmatter("---\na: : b\n  c\n---\n") == (None, 4)

    def test_trailing_space_on_delimiters_ok(self) -> None:
        assert parse_frontmatter("---  \na: 1\n---  \n") == ({"a": 1}, 3)

    def test_first_closing_delimiter_wins(self) -> None:
        fm, end = parse_frontmatter("---\na: 1\n---\nb: 2\n---\n")
        assert fm == {"a": 1} and end == 3

    def test_slugify(self) -> None:
        assert slugify("  Hello, World!  ") == "hello-world"
        assert slugify("a   b---c") == "a-b-c"
        assert slugify("--x--") == "x"
        assert slugify("!!!") == ""
        assert slugify("!!!", fallback="fb") == "fb"
        assert slugify("Ünï cödé") == "ünï-cödé"
        assert slugify("under_score") == "under_score"


class TestMdCommonExtra:
    def test_comment_keeps_colon_in_comment_text(self) -> None:
        out = set_frontmatter_scalar("---\nt: a:b #  x:y\n---\n", "t", "X")
        assert out == '---\nt: "X"  # x:y\n---\n'

    def test_empty_frontmatter_block_parsed_as_non_dict(self) -> None:
        assert parse_frontmatter("---\n---\nbody") == (None, 2)

    def test_line_in_fence_basic(self) -> None:
        assert line_in_fence(["a", "```", "b", "```", "c"]) == [False, True, True, True, False]

    def test_line_in_fence_indented_markers(self) -> None:
        assert line_in_fence(["  ```", "b", "  ```", "c"]) == [True, True, True, False]

    def test_line_in_fence_closer_rules(self) -> None:
        # shorter, different-char, or trailing-text closers do not close
        assert line_in_fence(["````", "``` ", "x", "````", "y"]) == [True, True, True, True, False]
        assert line_in_fence(["```", "~~~", "x"]) == [True, True, True]
        assert line_in_fence(["```", "```x", "y"]) == [True, True, True]
        assert line_in_fence(["```", "`````", "y"]) == [True, True, False]
        assert line_in_fence(["~~~", "~~~", "y"]) == [True, True, False]

    def test_line_in_fence_second_fence(self) -> None:
        assert line_in_fence(["```", "```", "a", "~~~", "b", "~~~"]) == [
            True,
            True,
            False,
            True,
            True,
            True,
        ]

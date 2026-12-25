"""Targeted tests that kill mutmut survivors in `research_buddy.upgrade_md`:
exact outputs of each helper (bounds, scalar edits, frontmatter insertions)."""

from __future__ import annotations

import pytest

from research_buddy.upgrade_md import (
    FRAMEWORK_END,
    FRAMEWORK_START,
    UpgradeError,
    _blockquote_end,
    _bump_research_buddy_version,
    _ensure_agent_state,
    _ensure_project_domain_rules,
    _ensure_project_source_tiers,
    _extract_scalar_value,
    _find_agent_reminder_start,
    _find_framework_bounds,
    _find_frontmatter_bounds,
    _find_preamble_bounds,
    _insert_in_project_block,
    _migrate_frontmatter,
    _parse_semver,
    _refresh_agent_reminder,
    _reindent_insertion,
    _rename_format_version_key,
    _replace_framework_block,
    _replace_preamble,
    _replace_scalar_value,
    _sniff_project_indent,
    upgrade_md,
)


class TestSemver:
    def test_parts(self) -> None:
        assert _parse_semver("1.2.3") == (1, 2, 3)
        assert _parse_semver("v1.2") == (1, 2, 0)
        assert _parse_semver("7") == (7, 0, 0)
        assert _parse_semver("1.10.0") > _parse_semver("1.9.9")  # type: ignore[operator]

    def test_none(self) -> None:
        assert _parse_semver("abc") is None
        assert _parse_semver(None) is None  # type: ignore[arg-type]
        assert _parse_semver("") is None


class TestScalarHelpers:
    def test_extract(self) -> None:
        assert _extract_scalar_value('key: "1.2.3"') == "1.2.3"
        assert _extract_scalar_value("key: '1.2.3'") == "1.2.3"
        assert _extract_scalar_value("key:   1.2.3   # note") == "1.2.3"
        assert _extract_scalar_value('key: "a:b"') == "a:b"
        assert _extract_scalar_value("key: a#b") == "a#b"  # '#' needs a preceding space
        assert _extract_scalar_value('key: "x" # c # d') == "x"
        assert _extract_scalar_value('key: "unterminated') == '"unterminated'
        assert _extract_scalar_value("key: 'mixed\"") == "'mixed\""
        assert _extract_scalar_value('key: ""') == ""

    def test_replace_preserves_style(self) -> None:
        assert _replace_scalar_value('key: "1.0"', "1.0", "2.0") == 'key: "2.0"'
        assert _replace_scalar_value("key: '1.0'", "1.0", "2.0") == "key: '2.0'"
        assert _replace_scalar_value("key: 1.0", "1.0", "2.0") == "key: 2.0"
        assert _replace_scalar_value("key:    1.0", "1.0", "2.0") == "key:    2.0"
        replaced = _replace_scalar_value('key: "1.0"  # note x', "1.0", "2.0")
        assert replaced.startswith('key: "2.0"') and replaced.endswith("# note x")
        assert _replace_scalar_value("key: 1.0 # a # b", "1.0", "2.0") == "key: 2.0 # a # b"
        assert _replace_scalar_value("key:1.0", "1.0", "2.0") == "key:2.0"

    def test_replace_splits_on_first_colon_only(self) -> None:
        assert _replace_scalar_value('a: "x:y"', "x:y", "z") == 'a: "z"'

    def test_replace_mismatched_quotes_not_treated_as_quoted(self) -> None:
        assert _replace_scalar_value("key: \"1.0'", "1.0", "2.0") == "key: 2.0"


class TestBumpVersion:
    def test_same_version_no_change(self) -> None:
        lines = ['research_buddy_version: "1.0.0"']
        assert _bump_research_buddy_version(lines, "1.0.0") == (lines, [])

    def test_older_is_updated(self) -> None:
        out, ch = _bump_research_buddy_version(
            ["a: 1", 'research_buddy_version: "1.0.0" # c'], "1.2.0"
        )
        assert out == ["a: 1", 'research_buddy_version: "1.2.0" # c']
        assert ch == ["research_buddy_version: '1.0.0' → '1.2.0'"]

    def test_ahead_not_downgraded(self) -> None:
        lines = ['research_buddy_version: "2.0.0"']
        out, ch = _bump_research_buddy_version(lines, "1.9.9")
        assert out == lines
        assert ch == [
            "research_buddy_version: '2.0.0' is AHEAD of installed '1.9.9' "
            "— version stamp not updated"
        ]

    def test_unparseable_old_is_replaced(self) -> None:
        out, ch = _bump_research_buddy_version(["research_buddy_version: dev"], "1.0.0")
        assert out == ["research_buddy_version: 1.0.0"]
        assert len(ch) == 1

    def test_unparseable_new_still_replaces(self) -> None:
        out, _ = _bump_research_buddy_version(["research_buddy_version: 5.0.0"], "dev")
        assert out == ["research_buddy_version: dev"]

    def test_equal_semver_different_text_replaced(self) -> None:
        out, ch = _bump_research_buddy_version(["research_buddy_version: v1.0"], "1.0.0")
        assert out == ["research_buddy_version: 1.0.0"] and ch

    def test_absent_key(self) -> None:
        assert _bump_research_buddy_version(["a: 1"], "1.0.0") == (["a: 1"], [])

    def test_indented_key_ignored(self) -> None:
        lines = ["  research_buddy_version: 0.1"]
        assert _bump_research_buddy_version(lines, "1.0.0") == (lines, [])

    def test_input_not_mutated(self) -> None:
        lines = ["research_buddy_version: 0.1"]
        _bump_research_buddy_version(lines, "1.0.0")
        assert lines == ["research_buddy_version: 0.1"]


class TestRenameKey:
    def test_rename(self) -> None:
        out, ch = _rename_format_version_key(["a: 1", "format_version: 2  # c"])
        assert out == ["a: 1", "doc_format_version: 2  # c"]
        assert ch == ["format_version → doc_format_version"]

    def test_noop(self) -> None:
        for lines in (["doc_format_version: 2"], ["  format_version: 2"], []):
            assert _rename_format_version_key(lines) == (lines, [])

    def test_only_first_renamed(self) -> None:
        out, _ = _rename_format_version_key(["format_version: 1", "format_version: 2"])
        assert out == ["doc_format_version: 1", "format_version: 2"]


class TestEnsureAgentState:
    def test_present(self) -> None:
        assert _ensure_agent_state(["x: 1"], {"agent_state": None}) == (["x: 1"], [])

    def test_inserted_after_version_line(self) -> None:
        out, ch = _ensure_agent_state(["a: 1", "research_buddy_version: 1", "b: 2"], {})
        assert out == ["a: 1", "research_buddy_version: 1", "agent_state: ready", "b: 2"]
        assert ch == ["frontmatter: agent_state added (ready)"]

    def test_prepended_when_no_version_line(self) -> None:
        out, ch = _ensure_agent_state(["a: 1"], {})
        assert out == ["agent_state: ready", "a: 1"]
        assert ch == ["frontmatter: agent_state added (ready)"]


_FM_LINES = ["a: 1", "project:", "  domain: d", "b: 2"]


class TestProjectInsertions:
    def test_source_tiers_inserted_at_end_of_project_block(self) -> None:
        out, ch = _ensure_project_source_tiers(_FM_LINES, {"project": {"domain": "d"}})
        assert out == [
            "a: 1",
            "project:",
            "  domain: d",
            "  source_tiers:",
            "    tier_1: null",
            "    tier_2: null",
            "    discovery: null",
            "b: 2",
        ]
        assert ch == ["frontmatter: project.source_tiers added (null values)"]

    def test_source_tiers_noop_cases(self) -> None:
        assert _ensure_project_source_tiers(_FM_LINES, {"project": "x"}) == (_FM_LINES, [])
        assert _ensure_project_source_tiers(_FM_LINES, {}) == (_FM_LINES, [])
        assert _ensure_project_source_tiers(_FM_LINES, {"project": {"source_tiers": None}}) == (
            _FM_LINES,
            [],
        )

    def test_domain_rules(self) -> None:
        out, ch = _ensure_project_domain_rules(_FM_LINES, {"project": {"domain": "d"}})
        assert out == ["a: 1", "project:", "  domain: d", "  domain_rules: null", "b: 2"]
        assert ch == ["frontmatter: project.domain_rules added (null)"]

    def test_domain_rules_noop_cases(self) -> None:
        assert _ensure_project_domain_rules(_FM_LINES, {"project": []}) == (_FM_LINES, [])
        assert _ensure_project_domain_rules(_FM_LINES, {"project": {"domain_rules": 1}}) == (
            _FM_LINES,
            [],
        )

    def test_insert_when_project_is_last(self) -> None:
        assert _insert_in_project_block(["project:", "  d: 1"], ["  x: 1"]) == [
            "project:",
            "  d: 1",
            "  x: 1",
        ]

    def test_insert_with_no_project_block_appends(self) -> None:
        assert _insert_in_project_block(["a: 1"], ["  x: 1"]) == ["a: 1", "project:", "  x: 1"]

    def test_insert_project_at_index_zero(self) -> None:
        assert _insert_in_project_block(["project:", "  d: 1", "z: 1"], ["  x: 1"]) == [
            "project:",
            "  d: 1",
            "  x: 1",
            "z: 1",
        ]

    def test_insert_skips_blank_lines_inside_block(self) -> None:
        out = _insert_in_project_block(["project:", "  d: 1", "", "  e: 2", "z: 1"], ["  x: 1"])
        assert out == ["project:", "  d: 1", "", "  e: 2", "  x: 1", "z: 1"]

    def test_insert_tab_indented_children_belong_to_block(self) -> None:
        out = _insert_in_project_block(["project:", "\td: 1", "z: 1"], ["  x: 1"])
        assert out == ["project:", "\td: 1", "\tx: 1", "z: 1"]

    def test_project_key_matches_only_at_column_zero(self) -> None:
        out = _insert_in_project_block(["x:", "  project:", "  d: 1"], ["  y: 1"])
        assert out[-2:] == ["project:", "  y: 1"]

    def test_indent_sniffing_four_spaces(self) -> None:
        out = _insert_in_project_block(["project:", "    d: 1", "z: 1"], ["  a:", "    b: 1"])
        assert out == ["project:", "    d: 1", "    a:", "        b: 1", "z: 1"]

    def test_sniff_indent(self) -> None:
        assert _sniff_project_indent(["project:", "    d: 1"], 0, 2) == "    "
        assert _sniff_project_indent(["project:", "# c", "", "\td"], 0, 4) == "\t"
        assert _sniff_project_indent(["project:", "  # c", "  d"], 0, 3) == "  "
        assert _sniff_project_indent(["project:"], 0, 1) == "  "
        assert _sniff_project_indent(["project:", "d"], 0, 2) == "  "
        # end_idx is exclusive
        assert _sniff_project_indent(["project:", "   d: 1"], 0, 1) == "  "
        # search starts after project_idx
        assert _sniff_project_indent(["  project:", "d"], 0, 2) == "  "
        assert _sniff_project_indent(["x:", "   project:", "p:", "      q: 1"], 2, 4) == "      "

    def test_reindent(self) -> None:
        lines = ["  a:", "    b: 1"]
        assert _reindent_insertion(lines, "  ") is lines
        assert _reindent_insertion(lines, "    ") == ["    a:", "        b: 1"]
        assert _reindent_insertion(["x"], "\t") == ["x"]
        assert _reindent_insertion(["  x"], "\t") == ["\tx"]


class TestFrontmatterBounds:
    def test_bounds(self) -> None:
        assert _find_frontmatter_bounds("---\na: 1\n---\nbody") == (0, 2)
        assert _find_frontmatter_bounds("---  \na: 1\n---  \n") == (0, 2)
        assert _find_frontmatter_bounds("---\n---\n") == (0, 1)

    def test_errors(self) -> None:
        for t, msg in (
            ("", "missing leading '---' delimiter"),
            ("a\n---\n", "missing leading '---' delimiter"),
            (" ---\na\n---\n", "missing leading '---' delimiter"),
            ("---\na: 1\n", "missing closing '---' delimiter"),
            ("---\na: 1\n  ---\n", "missing closing '---' delimiter"),
        ):
            with pytest.raises(UpgradeError) as ei:
                _find_frontmatter_bounds(t)
            assert str(ei.value) == f"frontmatter: {msg}"


class TestMigrateFrontmatter:
    def test_yaml_error(self) -> None:
        with pytest.raises(UpgradeError, match=r"^frontmatter: YAML parse error: "):
            _migrate_frontmatter("---\na: : b\n  c\n---\n", "1.0.0")

    def test_not_mapping(self) -> None:
        with pytest.raises(UpgradeError) as ei:
            _migrate_frontmatter("---\n- a\n---\n", "1.0.0")
        assert str(ei.value) == "frontmatter: expected a YAML mapping"

    def test_wrong_version_message(self) -> None:
        with pytest.raises(UpgradeError) as ei:
            _migrate_frontmatter("---\ndoc_format_version: 1\n---\n", "1.0.0")
        assert str(ei.value) == (
            "frontmatter: doc_format_version is 1, expected 2 "
            "(this command only upgrades v2 Markdown files)"
        )

    def test_missing_version_message_none(self) -> None:
        with pytest.raises(UpgradeError, match="is None, expected 2"):
            _migrate_frontmatter("---\na: 1\n---\n", "1.0.0")

    def test_legacy_key_accepted_and_renamed(self) -> None:
        src = (
            "---\nformat_version: 2\nresearch_buddy_version: 1.0.0\n"
            "project:\n  domain: d\n---\nbody\n"
        )
        out, ch = _migrate_frontmatter(src, "1.0.0")
        assert out.startswith("---\ndoc_format_version: 2\n")
        assert "format_version → doc_format_version" in ch

    def test_full_migration_exact(self) -> None:
        src = (
            "---\n"
            "format_version: 2\n"
            'research_buddy_version: "0.9.0"\n'
            "project:\n"
            "  domain: d\n"
            "---\n"
            "body\n"
        )
        out, ch = _migrate_frontmatter(src, "1.0.0")
        assert out == (
            "---\n"
            "doc_format_version: 2\n"
            'research_buddy_version: "1.0.0"\n'
            "agent_state: ready\n"
            "project:\n"
            "  domain: d\n"
            "  source_tiers:\n"
            "    tier_1: null\n"
            "    tier_2: null\n"
            "    discovery: null\n"
            "  domain_rules: null\n"
            "---\n"
            "body\n"
        )
        assert ch == [
            "format_version → doc_format_version",
            "research_buddy_version: '0.9.0' → '1.0.0'",
            "frontmatter: agent_state added (ready)",
            "frontmatter: project.source_tiers added (null values)",
            "frontmatter: project.domain_rules added (null)",
        ]

    def test_already_current_is_identity(self) -> None:
        src = (
            "---\ndoc_format_version: 2\nresearch_buddy_version: 1.0.0\nagent_state: ready\n"
            "project:\n  domain: d\n  source_tiers: null\n  domain_rules: null\n---\nbody"
        )
        assert _migrate_frontmatter(src, "1.0.0") == (src, [])

    def test_trailing_newline_preserved_or_not(self) -> None:
        base = (
            "---\ndoc_format_version: 2\nresearch_buddy_version: 0.1\nagent_state: x\n"
            "project:\n  domain: d\n  source_tiers: 1\n  domain_rules: 1\n---\nb"
        )
        assert _migrate_frontmatter(base + "\n", "1.0.0")[0].endswith("b\n")
        assert not _migrate_frontmatter(base, "1.0.0")[0].endswith("\n")

    def test_body_unchanged_after_frontmatter(self) -> None:
        src = (
            "---\ndoc_format_version: 2\nresearch_buddy_version: 0.1\n"
            "project:\n  domain: d\n---\n---\nx\n---\n"
        )
        out, _ = _migrate_frontmatter(src, "1.0.0")
        assert out.endswith("---\n---\nx\n---\n")

    def test_legacy_value_other_than_two_rejected(self) -> None:
        with pytest.raises(UpgradeError, match="is 3"):
            _migrate_frontmatter("---\nformat_version: 3\n---\n", "1.0.0")


def _doc(preamble: str = "<!-- pre -->", extra: str = "") -> str:
    return (
        "---\ndoc_format_version: 2\n---\n"
        f"{preamble}\n"
        "<!-- @anchor: title -->\n"
        "> **Agent: old reminder**\n"
        "<!-- @end: title -->\n"
        f"{FRAMEWORK_START}\nold framework\n{FRAMEWORK_END}\n{extra}"
    )


class TestPreamble:
    def test_bounds_basic(self) -> None:
        lines = ["---", "a", "---", "", "pre1", "pre2", "", "<!-- @anchor: x -->"]
        assert _find_preamble_bounds(lines, 2, "source") == (4, 5)

    def test_bounds_no_blank_lines(self) -> None:
        lines = ["---", "---", "pre", "<!-- @anchor: x -->"]
        assert _find_preamble_bounds(lines, 1, "source") == (2, 2)

    def test_bounds_single_line_with_trailing_blanks(self) -> None:
        lines = ["---", "---", "", "pre", "", "", "<!-- @anchor: x -->"]
        assert _find_preamble_bounds(lines, 1, "s") == (3, 3)

    def test_bounds_anchor_in_fence_skipped(self) -> None:
        lines = ["---", "---", "```", "<!-- @anchor: fake -->", "```", "<!-- @anchor: real -->"]
        assert _find_preamble_bounds(lines, 1, "s") == (2, 4)

    def test_bounds_indented_anchor(self) -> None:
        lines = ["---", "---", "pre", "   <!-- @anchor: x -->"]
        assert _find_preamble_bounds(lines, 1, "s") == (2, 2)

    def test_bounds_errors(self) -> None:
        with pytest.raises(UpgradeError) as ei:
            _find_preamble_bounds(["---", "---", "pre"], 1, "source")
        assert str(ei.value) == "source: no `<!-- @anchor: ... -->` line found after frontmatter"
        with pytest.raises(UpgradeError) as ei:
            _find_preamble_bounds(["---", "---", "", "<!-- @anchor: x -->"], 1, "starter")
        assert str(ei.value) == (
            "starter: empty preamble (no content between frontmatter and "
            "first `<!-- @anchor: ... -->`)"
        )
        with pytest.raises(UpgradeError):
            _find_preamble_bounds(["---", "---", "", ""], 1, "s")

    def test_bounds_anchor_before_start_is_ignored(self) -> None:
        # an anchor line that sits inside blank-skipped region cannot occur; the one at
        # `start` is empty-preamble
        with pytest.raises(UpgradeError, match="empty preamble"):
            _find_preamble_bounds(["---", "---", "<!-- @anchor: x -->", "x"], 1, "s")

    def test_replace_preamble(self) -> None:
        out, ch = _replace_preamble(_doc("<!-- old -->"), _doc("<!-- new -->"))
        assert out == _doc("<!-- new -->")
        assert ch == ["preamble ← starter.md"]

    def test_replace_preamble_multiline_and_surrounding_blank_lines_kept(self) -> None:
        src = "---\na: 1\n---\n\n<!-- old1\nold2 -->\n\n<!-- @anchor: t -->\nz\n"
        star = "---\nb: 2\n---\n<!-- new -->\n<!-- @anchor: t -->\n"
        out, ch = _replace_preamble(src, star)
        assert out == "---\na: 1\n---\n\n<!-- new -->\n\n<!-- @anchor: t -->\nz\n"
        assert ch == ["preamble ← starter.md"]

    def test_replace_preamble_identical_noop(self) -> None:
        d = _doc()
        assert _replace_preamble(d, d) == (d, [])

    def test_replace_preamble_trailing_newline_handling(self) -> None:
        out, _ = _replace_preamble(_doc("<!-- a -->"), _doc("<!-- b -->"))
        assert out.endswith("\n")
        out2, _ = _replace_preamble(_doc("<!-- a -->").rstrip("\n"), _doc("<!-- b -->"))
        assert not out2.endswith("\n")


class TestFrameworkBlock:
    def test_bounds(self) -> None:
        text = f"a\n{FRAMEWORK_START}\nx\n{FRAMEWORK_END}\nb"
        assert _find_framework_bounds(text, "source") == (1, 3)

    def test_bounds_whitespace_and_fence(self) -> None:
        text = f"```\n{FRAMEWORK_START}\n```\n  {FRAMEWORK_START}  \n{FRAMEWORK_END}\n"
        assert _find_framework_bounds(text, "s") == (3, 4)

    def test_bounds_fenced_end_ignored_and_first_live_end_wins(self) -> None:
        text = (
            f"{FRAMEWORK_START}\n```\n{FRAMEWORK_END}\n```\n{FRAMEWORK_END}\nx\n{FRAMEWORK_END}\n"
        )
        assert _find_framework_bounds(text, "s") == (0, 4)

    def test_bounds_first_start_wins(self) -> None:
        text = f"{FRAMEWORK_START}\n{FRAMEWORK_START}\n{FRAMEWORK_END}\n"
        assert _find_framework_bounds(text, "s") == (0, 2)

    def test_bounds_start_at_line_zero_and_end_next(self) -> None:
        assert _find_framework_bounds(f"{FRAMEWORK_START}\n{FRAMEWORK_END}", "s") == (0, 1)

    def test_bounds_errors(self) -> None:
        with pytest.raises(UpgradeError) as ei:
            _find_framework_bounds(f"{FRAMEWORK_END}\n", "source")
        assert str(ei.value) == f"source: missing '{FRAMEWORK_START}' marker"
        with pytest.raises(UpgradeError) as ei:
            _find_framework_bounds(f"{FRAMEWORK_START}\n", "starter")
        assert str(ei.value) == f"starter: missing '{FRAMEWORK_END}' marker"
        with pytest.raises(UpgradeError) as ei:
            _find_framework_bounds(f"{FRAMEWORK_END}\n{FRAMEWORK_START}\n", "source")
        assert str(ei.value) == f"source: '{FRAMEWORK_END}' precedes '{FRAMEWORK_START}'"

    def test_replace_block(self) -> None:
        src = f"top\n{FRAMEWORK_START}\nold\n{FRAMEWORK_END}\nbottom\n"
        star = f"S\n{FRAMEWORK_START}\nnew1\nnew2\n{FRAMEWORK_END}\nT\n"
        out, ch = _replace_framework_block(src, star)
        assert out == f"top\n{FRAMEWORK_START}\nnew1\nnew2\n{FRAMEWORK_END}\nbottom\n"
        assert ch == ["framework block ← starter.md"]

    def test_replace_block_identical_noop(self) -> None:
        src = f"top\n{FRAMEWORK_START}\nsame\n{FRAMEWORK_END}\nbottom\n"
        star = f"zzz\n{FRAMEWORK_START}\nsame\n{FRAMEWORK_END}\n"
        assert _replace_framework_block(src, star) == (src, [])

    def test_replace_block_no_trailing_newline(self) -> None:
        src = f"{FRAMEWORK_START}\nold\n{FRAMEWORK_END}"
        star = f"{FRAMEWORK_START}\nnew\n{FRAMEWORK_END}\n"
        out, _ = _replace_framework_block(src, star)
        assert out == f"{FRAMEWORK_START}\nnew\n{FRAMEWORK_END}"
        out2, _ = _replace_framework_block(src + "\n", star)
        assert out2.endswith("\n")

    def test_replace_block_error_labels(self) -> None:
        with pytest.raises(UpgradeError, match=r"^source:"):
            _replace_framework_block("nothing", f"{FRAMEWORK_START}\n{FRAMEWORK_END}")
        with pytest.raises(UpgradeError, match=r"^starter:"):
            _replace_framework_block(f"{FRAMEWORK_START}\n{FRAMEWORK_END}", "nothing")


class TestAgentReminder:
    def test_find_start(self) -> None:
        assert _find_agent_reminder_start(["a", "> **Agent: x**"]) == 1
        assert _find_agent_reminder_start(["  > **Agent: x**"]) == 0
        assert _find_agent_reminder_start(["```", "> **Agent: x**", "```"]) == -1
        assert _find_agent_reminder_start(["> **agent: x**", "> Agent:"]) == -1
        assert _find_agent_reminder_start([]) == -1
        assert _find_agent_reminder_start(["```", "> **Agent: f**", "```", "> **Agent: r**"]) == 3

    def test_blockquote_end(self) -> None:
        assert _blockquote_end(["> a", "> b", "> c", "x"], 0) == 2
        assert _blockquote_end(["> a", "  > b", "", "> c"], 0) == 1
        assert _blockquote_end(["> a"], 0) == 0
        assert _blockquote_end(["x", "> a", "> b"], 1) == 2
        assert _blockquote_end(["> a", "> b", "> c"], 1) == 2

    def test_refresh_multiline(self) -> None:
        src = "t\n> **Agent: old**\n> cont old\nz\n"
        star = "s\n> **Agent: new**\n> cont new\n> third\nq\n"
        out, ch = _refresh_agent_reminder(src, star)
        assert out == "t\n> **Agent: new**\n> cont new\n> third\nz\n"
        assert ch == ["agent-reminder blockquote ← starter.md"]

    def test_refresh_identical_noop(self) -> None:
        src = "t\n> **Agent: x**\n> c\nz\n"
        assert _refresh_agent_reminder(src, "> **Agent: x**\n> c\n") == (src, [])

    def test_refresh_source_without_reminder_noop(self) -> None:
        assert _refresh_agent_reminder("plain\n", "> **Agent: x**\n") == ("plain\n", [])

    def test_refresh_starter_without_reminder_raises(self) -> None:
        with pytest.raises(UpgradeError) as ei:
            _refresh_agent_reminder("> **Agent: x**\n", "plain\n")
        assert str(ei.value) == (
            "starter: agent-reminder blockquote not found (bundled starter.md is malformed)"
        )

    def test_refresh_trailing_newline(self) -> None:
        out, _ = _refresh_agent_reminder("> **Agent: a**", "> **Agent: b**\n")
        assert out == "> **Agent: b**"
        out2, _ = _refresh_agent_reminder("> **Agent: a**\n", "> **Agent: b**")
        assert out2 == "> **Agent: b**\n"

    def test_refresh_reminder_at_line_zero(self) -> None:
        out, _ = _refresh_agent_reminder("> **Agent: a**\nz\n", "> **Agent: b**\n")
        assert out == "> **Agent: b**\nz\n"


class TestUpgradeMd:
    def _starter(self) -> str:
        return (
            "---\ndoc_format_version: 2\nresearch_buddy_version: 9.9.9\n---\n"
            "<!-- NEW PRE -->\n<!-- @anchor: title -->\n> **Agent: NEW**\n<!-- @end: title -->\n"
            f"{FRAMEWORK_START}\nNEW FW\n{FRAMEWORK_END}\n"
        )

    def _source(self) -> str:
        return (
            "---\ndoc_format_version: 2\nresearch_buddy_version: 1.0.0\nagent_state: ready\n"
            "project:\n  domain: d\n  source_tiers: 1\n  domain_rules: 1\n---\n"
            "<!-- old pre -->\n<!-- @anchor: title -->\n> **Agent: old**\n<!-- @end: title -->\n"
            f"{FRAMEWORK_START}\nold fw\n{FRAMEWORK_END}\nproject body\n"
        )

    def test_all_regions_refreshed_in_order(self) -> None:
        out, ch = upgrade_md(self._source(), self._starter(), "9.9.9")
        assert ch == [
            "research_buddy_version: '1.0.0' → '9.9.9'",
            "preamble ← starter.md",
            "framework block ← starter.md",
            "agent-reminder blockquote ← starter.md",
        ]
        assert "NEW PRE" in out and "NEW FW" in out and "Agent: NEW" in out
        assert "old" not in out
        assert out.endswith("project body\n")

    def test_idempotent(self) -> None:
        out, _ = upgrade_md(self._source(), self._starter(), "9.9.9")
        out2, ch2 = upgrade_md(out, self._starter(), "9.9.9")
        assert ch2 == [] and out2 == out


class TestUpgradeSecondPass:
    def test_replace_preamble_error_labels(self) -> None:
        good = _doc()
        bad = "---\na: 1\n---\nno anchors here\n"
        with pytest.raises(UpgradeError, match=r"^source: no `<!-- @anchor"):
            _replace_preamble(bad, good)
        with pytest.raises(UpgradeError, match=r"^starter: no `<!-- @anchor"):
            _replace_preamble(good, bad)

    def test_preamble_bounds_ignore_anchor_text_inside_frontmatter(self) -> None:
        lines = ["---", "<!-- @anchor: fm -->", "---", "pre", "<!-- @anchor: t -->"]
        assert _find_preamble_bounds(lines, 2, "s") == (3, 3)

    def test_sniff_indent_skips_deeply_indented_comment(self) -> None:
        assert _sniff_project_indent(["project:", "      # c", "  d: 1"], 0, 3) == "  "

    def test_reindent_only_strips_spaces(self) -> None:
        assert _reindent_insertion(["  Xray: 1"], "    ") == ["    Xray: 1"]

    def test_insert_project_with_trailing_comment(self) -> None:
        out = _insert_in_project_block(["project:  # c", "  d: 1"], ["  x: 1"])
        assert out == ["project:  # c", "  d: 1", "  x: 1"]

    def test_insert_into_empty_project_block(self) -> None:
        out = _insert_in_project_block(["project:", "z: 1", "y: 2"], ["  x: 1"])
        assert out == ["project:", "  x: 1", "z: 1", "y: 2"]

    def test_extract_scalar_no_space_and_words(self) -> None:
        assert _extract_scalar_value("key:1.0") == "1.0"
        assert _extract_scalar_value("key: a b #c") == "a b"
        assert _extract_scalar_value("key: a b") == "a b"

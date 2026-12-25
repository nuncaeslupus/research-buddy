"""Tests for the v2 Markdown validator (`research_buddy.validator_md`)."""

from __future__ import annotations

from pathlib import Path

from research_buddy.validator_md import Issue, validate_md


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _codes(issues: list[Issue]) -> list[str]:
    return [i.code for i in issues]


# Minimal frontmatter that satisfies the required-fields check in *project mode*
# (project.domain set). Body sections are added per-test as needed.
_PROJECT_FM = """\
---
doc_format_version: 2
research_buddy_version: "1.4.0"
version: "1.0"
date: "2026-05-07"
file_name: "demo"
title: "Demo"
language:
  code: en
  label: English
project:
  domain: "demo project"
ui_strings:
  status_open: OPEN
  status_done: "Done"
  status_wip: "WIP"
---
"""


def _project_doc(body: str = "", *, file_name: str = "demo_v1.0.md") -> str:
    return _PROJECT_FM + "\n" + body


class TestFrontmatter:
    def test_missing_frontmatter_errors(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "x.md", "# No frontmatter here\n")
        codes = _codes(validate_md(path))
        assert "frontmatter-parse" in codes

    def test_unparseable_yaml_errors(self, tmp_path: Path) -> None:
        bad = "---\nthis: : is not yaml\n  bad indent\n---\n# body\n"
        path = _write(tmp_path / "x.md", bad)
        codes = _codes(validate_md(path))
        assert "frontmatter-parse" in codes

    def test_wrong_format_version_short_circuits(self, tmp_path: Path) -> None:
        text = "---\ndoc_format_version: 1\n---\n# body\n"
        path = _write(tmp_path / "x.md", text)
        issues = validate_md(path)
        assert any(i.code == "wrong-format-version" for i in issues)
        # Should not run other checks (no anchor/cross-link/etc. issues).
        assert all(
            i.code in {"wrong-format-version", "frontmatter-parse", "deprecated-format-version-key"}
            for i in issues
        )

    def test_legacy_format_version_key_is_deprecated_warning(self, tmp_path: Path) -> None:
        # Files predating the rename use `format_version` instead of
        # `doc_format_version`. The validator accepts the legacy key but
        # emits a warning so the user knows to rename.
        text = """\
---
format_version: 2
research_buddy_version: "1.4.0"
version: "1.0"
date: "2026-05-07"
file_name: "demo"
title: "Demo"
language:
  code: en
project:
  domain: "demo"
---
"""
        path = _write(tmp_path / "demo_v1.0.md", text)
        issues = validate_md(path)
        codes = {i.code for i in issues}
        assert "deprecated-format-version-key" in codes
        # The legacy key satisfies the required-fields check — no
        # spurious "missing doc_format_version" alongside the deprecation.
        assert "frontmatter-missing-field" not in codes
        assert "wrong-format-version" not in codes

    def test_missing_required_field_in_project_mode(self, tmp_path: Path) -> None:
        text = """\
---
doc_format_version: 2
research_buddy_version: "1.4.0"
version: "1.0"
date: "2026-05-07"
file_name: "demo"
title: "Demo"
language:
  code: en
project:
  domain: "demo"
---
"""
        path = _write(tmp_path / "demo_v1.0.md", text)
        codes = _codes(validate_md(path))
        # No nulls — should not flag null-in-project; required fields all present.
        assert "frontmatter-missing-field" not in codes
        assert "frontmatter-null-in-project" not in codes

    def test_null_field_in_project_mode_errors(self, tmp_path: Path) -> None:
        text = """\
---
doc_format_version: 2
research_buddy_version: "1.4.0"
version: null
date: "2026-05-07"
file_name: "demo"
title: "Demo"
language:
  code: en
project:
  domain: "demo project"
---
"""
        path = _write(tmp_path / "demo_v1.0.md", text)
        codes = _codes(validate_md(path))
        assert "frontmatter-null-in-project" in codes

    def test_starter_mode_allows_nulls(self, tmp_path: Path) -> None:
        text = """\
---
doc_format_version: 2
research_buddy_version: "1.4.0"
version: null
date: null
file_name: null
title: null
language:
  code: en
project:
  domain: null
---
"""
        path = _write(tmp_path / "starter.md", text)
        codes = _codes(validate_md(path))
        assert "frontmatter-null-in-project" not in codes


class TestAnchorPairing:
    def test_matched_anchors_pass(self, tmp_path: Path) -> None:
        body = "<!-- @anchor: foo -->\nbody\n<!-- @end: foo -->\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        codes = _codes(validate_md(path))
        assert "anchor-no-end" not in codes
        assert "end-no-anchor" not in codes

    def test_orphan_opener_errors(self, tmp_path: Path) -> None:
        body = "<!-- @anchor: foo -->\nbody\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "anchor-no-end" in _codes(validate_md(path))

    def test_orphan_closer_errors(self, tmp_path: Path) -> None:
        body = "body\n<!-- @end: foo -->\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "end-no-anchor" in _codes(validate_md(path))

    def test_anchors_inside_fenced_code_ignored(self, tmp_path: Path) -> None:
        body = "```\n<!-- @anchor: foo -->\n<!-- @end: foo -->\n```\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        codes = _codes(validate_md(path))
        assert "anchor-no-end" not in codes
        assert "end-no-anchor" not in codes

    def test_duplicate_anchor_errors(self, tmp_path: Path) -> None:
        body = "<!-- @anchor: foo -->\na\n<!-- @anchor: foo -->\nb\n<!-- @end: foo -->\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "duplicate-anchor" in _codes(validate_md(path))

    def test_duplicate_end_errors(self, tmp_path: Path) -> None:
        body = "<!-- @anchor: foo -->\na\n<!-- @end: foo -->\nb\n<!-- @end: foo -->\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "duplicate-end" in _codes(validate_md(path))

    def test_unique_anchors_no_duplicate_error(self, tmp_path: Path) -> None:
        body = (
            "<!-- @anchor: foo -->\nx\n<!-- @end: foo -->\n"
            "<!-- @anchor: bar -->\ny\n<!-- @end: bar -->\n"
        )
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        codes = _codes(validate_md(path))
        assert "duplicate-anchor" not in codes
        assert "duplicate-end" not in codes


class TestEntryAnchors:
    def test_rule_with_matching_id_passes(self, tmp_path: Path) -> None:
        body = '<!-- @rule: R-FM-1 -->\n<a id="r-fm-1"></a>\n\n**R-FM-1.** Body.\n'
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        codes = _codes(validate_md(path))
        assert "entry-no-link-target" not in codes
        assert "entry-id-mismatch" not in codes

    def test_rule_missing_link_target(self, tmp_path: Path) -> None:
        body = "<!-- @rule: R-FM-1 -->\n\n**R-FM-1.** body\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "entry-no-link-target" in _codes(validate_md(path))

    def test_rule_id_mismatch(self, tmp_path: Path) -> None:
        body = '<!-- @rule: R-FM-1 -->\n<a id="r-fm-2"></a>\n'
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "entry-id-mismatch" in _codes(validate_md(path))

    def test_da_with_matching_id(self, tmp_path: Path) -> None:
        body = '<!-- @da: DA-Q1-1 -->\n<a id="da-q1-1"></a>\n\n**DA-Q1-1.** body\n'
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        codes = _codes(validate_md(path))
        assert "entry-no-link-target" not in codes
        assert "entry-id-mismatch" not in codes

    def test_duplicate_entry_errors(self, tmp_path: Path) -> None:
        body = (
            '<!-- @da: DA-Q1-1 -->\n<a id="da-q1-1"></a>\n\n**DA-Q1-1.** body\n\n'
            '<!-- @da: DA-Q1-1 -->\n<a id="da-q1-1"></a>\n\n**DA-Q1-1.** dup\n'
        )
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "duplicate-entry" in _codes(validate_md(path))

    def test_session_with_matching_id(self, tmp_path: Path) -> None:
        body = '<!-- @session: Q-001 -->\n<a id="q-001"></a>\n\n### Q-001 Topic\n'
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        codes = _codes(validate_md(path))
        assert "entry-no-link-target" not in codes
        assert "entry-id-mismatch" not in codes


class TestCrossLinks:
    def test_link_to_existing_heading_slug_passes(self, tmp_path: Path) -> None:
        body = "## A Section\n\nSee [link](#a-section).\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "broken-cross-link" not in _codes(validate_md(path))

    def test_link_to_a_id_passes(self, tmp_path: Path) -> None:
        body = '<a id="my-target"></a>\n\nText [link](#my-target).\n'
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "broken-cross-link" not in _codes(validate_md(path))

    def test_broken_link_errors(self, tmp_path: Path) -> None:
        body = "Some [broken](#nope).\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        issues = validate_md(path)
        broken = [i for i in issues if i.code == "broken-cross-link"]
        assert len(broken) == 1
        assert broken[0].severity == "error"

    def test_link_inside_inline_code_ignored(self, tmp_path: Path) -> None:
        body = "Use `[label](#nope)` literal syntax.\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "broken-cross-link" not in _codes(validate_md(path))


class TestIDUniqueness:
    def test_duplicate_queue_id(self, tmp_path: Path) -> None:
        body = (
            "<!-- @anchor: queue -->\n"
            "## Queue\n\n"
            "| ID | Topic |\n"
            "|---|---|\n"
            "| Q-001 | a |\n"
            "| Q-001 | b |\n\n"
            "<!-- @end: queue -->\n"
        )
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "duplicate-queue-id" in _codes(validate_md(path))

    def test_duplicate_tracker_id(self, tmp_path: Path) -> None:
        body = (
            "<!-- @anchor: tracker -->\n"
            "## Tracker\n\n"
            "| ID | Topic |\n"
            "|---|---|\n"
            "| Q-002 | a |\n"
            "| Q-002 | b |\n\n"
            "<!-- @end: tracker -->\n"
        )
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "duplicate-tracker-id" in _codes(validate_md(path))

    def test_id_in_both_queue_and_tracker(self, tmp_path: Path) -> None:
        body = (
            "<!-- @anchor: queue -->\n## Queue\n\n"
            "| ID | Topic |\n|---|---|\n| Q-003 | a |\n\n"
            "<!-- @end: queue -->\n\n"
            "<!-- @anchor: tracker -->\n## Tracker\n\n"
            "| ID | Topic |\n|---|---|\n| Q-003 | a |\n\n"
            "<!-- @end: tracker -->\n"
        )
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "id-in-queue-and-tracker" in _codes(validate_md(path))


class TestPriorMode:
    def _make_pair(self, tmp_path: Path, prior_body: str, new_body: str) -> tuple[Path, Path]:
        prior = _write(tmp_path / "demo_v1.0.md", _project_doc(prior_body))
        new = _write(tmp_path / "demo_v1.1.md", _project_doc(new_body))
        return new, prior

    def test_anchor_preserved_passes(self, tmp_path: Path) -> None:
        body = "<!-- @anchor: foo -->\nx\n<!-- @end: foo -->\n"
        new, prior = self._make_pair(tmp_path, body, body)
        assert "anchor-removed" not in _codes(validate_md(new, prior))

    def test_anchor_removed_errors(self, tmp_path: Path) -> None:
        prior_body = "<!-- @anchor: foo -->\nx\n<!-- @end: foo -->\n"
        new_body = "no anchors here\n"
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        assert "anchor-removed" in _codes(validate_md(new, prior))

    def test_da_removed_errors(self, tmp_path: Path) -> None:
        prior_body = '<!-- @da: DA-Q1-1 -->\n<a id="da-q1-1"></a>\n\n**DA-Q1-1.** x\n'
        new_body = "no DAs\n"
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        assert "da-removed" in _codes(validate_md(new, prior))

    def test_changelog_entry_removed_errors(self, tmp_path: Path) -> None:
        prior_body = (
            "<!-- @anchor: changelog -->\n## Changelog\n\n### v1.0\n\nfirst\n\n"
            "<!-- @end: changelog -->\n"
        )
        new_body = (
            "<!-- @anchor: changelog -->\n## Changelog\n\n### v1.1\n\nsecond\n\n"
            "<!-- @end: changelog -->\n"
        )
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        assert "changelog-entry-removed" in _codes(validate_md(new, prior))

    def test_tracker_row_removed_errors(self, tmp_path: Path) -> None:
        prior_body = (
            "<!-- @anchor: tracker -->\n## Research Tracker\n\n"
            "| ID | Topic |\n|----|-------|\n| Q-001 | a |\n| Q-002 | b |\n\n"
            "<!-- @end: tracker -->\n"
        )
        new_body = (
            "<!-- @anchor: tracker -->\n## Research Tracker\n\n"
            "| ID | Topic |\n|----|-------|\n| Q-001 | a |\n\n"
            "<!-- @end: tracker -->\n"
        )
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        issues = validate_md(new, prior)
        assert "tracker-row-removed" in _codes(issues)
        assert any("Q-002" in i.message for i in issues if i.code == "tracker-row-removed")

    def test_tracker_seed_t000_may_be_removed(self, tmp_path: Path) -> None:
        prior_body = (
            "<!-- @anchor: tracker -->\n## Research Tracker\n\n"
            "| ID | Topic |\n|----|-------|\n| T-000 | seed |\n\n"
            "<!-- @end: tracker -->\n"
        )
        new_body = (
            "<!-- @anchor: tracker -->\n## Research Tracker\n\n"
            "| ID | Topic |\n|----|-------|\n| Q-001 | real |\n\n"
            "<!-- @end: tracker -->\n"
        )
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        assert "tracker-row-removed" not in _codes(validate_md(new, prior))

    def test_reference_bullet_removed_errors(self, tmp_path: Path) -> None:
        prior_body = (
            "<!-- @anchor: references -->\n## References\n\n### v1.0\n"
            "- [Paper A](#a)\n- [Paper B](#b)\n\n"
            "<!-- @end: references -->\n"
        )
        new_body = (
            "<!-- @anchor: references -->\n## References\n\n### v1.0\n"
            "- [Paper A](#a)\n\n"
            "<!-- @end: references -->\n"
        )
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        assert "references-bullet-removed" in _codes(validate_md(new, prior))

    def test_reference_plus_bullet_removed_errors(self, tmp_path: Path) -> None:
        # `+` is a valid Markdown bullet marker and must be tracked too.
        prior_body = (
            "<!-- @anchor: references -->\n## References\n\n### v1.0\n"
            "+ [Paper A](#a)\n+ [Paper B](#b)\n\n"
            "<!-- @end: references -->\n"
        )
        new_body = (
            "<!-- @anchor: references -->\n## References\n\n### v1.0\n"
            "+ [Paper A](#a)\n\n"
            "<!-- @end: references -->\n"
        )
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        assert "references-bullet-removed" in _codes(validate_md(new, prior))

    def test_da_in_fenced_template_not_required_to_persist(self, tmp_path: Path) -> None:
        # A @da marker living only inside a fenced template example is not a live
        # entry, so dropping it across versions is not an append-only violation.
        prior_body = (
            "<!-- @anchor: discarded -->\n"
            "```\n<!-- @da: DA-TEMPLATE -->\n```\n"
            "<!-- @end: discarded -->\n"
        )
        new_body = "<!-- @anchor: discarded -->\nx\n<!-- @end: discarded -->\n"
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        assert "da-removed" not in _codes(validate_md(new, prior))


class TestUnclosedFence:
    def test_unclosed_fence_errors(self, tmp_path: Path) -> None:
        body = "```\ncode with no closer\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        issues = validate_md(path)
        unclosed = [i for i in issues if i.code == "unclosed-fence"]
        assert len(unclosed) == 1
        assert unclosed[0].severity == "error"

    def test_closed_fence_no_error(self, tmp_path: Path) -> None:
        body = "```\ncode\n```\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "unclosed-fence" not in _codes(validate_md(path))


class TestBrokenLinkStarterDowngrade:
    def test_illustrative_broken_link_in_starter_is_info(self) -> None:
        # The bundled starter's framework examples link to illustrative targets
        # (e.g. #r-xxx-1) that don't resolve; these stay info, not error.
        from importlib import resources

        starter_path = Path(str(resources.files("research_buddy") / "starter.md"))
        issues = validate_md(starter_path)
        broken = [i for i in issues if i.code == "broken-cross-link"]
        assert all(i.severity == "info" for i in broken)


class TestDangerousHtml:
    def test_script_tag_warns(self, tmp_path: Path) -> None:
        body = "Intro.\n\n<script>alert(1)</script>\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        issues = validate_md(path)
        hit = [i for i in issues if i.code == "unsafe-html-script"]
        assert len(hit) == 1
        assert hit[0].severity == "warning"

    def test_event_handler_warns(self, tmp_path: Path) -> None:
        body = "Intro.\n\n<img src=x onerror=alert(1)>\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "unsafe-html-event-handler" in _codes(validate_md(path))

    def test_event_handler_slash_separator_warns(self, tmp_path: Path) -> None:
        # `<img/onerror=…>` uses a slash, not whitespace, before the handler.
        body = "Intro.\n\n<img/onerror=alert(1)>\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "unsafe-html-event-handler" in _codes(validate_md(path))

    def test_javascript_uri_warns(self, tmp_path: Path) -> None:
        body = 'Intro.\n\n<a href="javascript:alert(1)">x</a>\n'
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "unsafe-html-js-uri" in _codes(validate_md(path))

    def test_markdown_javascript_uri_warns(self, tmp_path: Path) -> None:
        # A Markdown link to a javascript: target renders to an executable <a>.
        body = "Intro.\n\n[click](javascript:alert(1))\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "unsafe-html-js-uri" in _codes(validate_md(path))

    def test_script_in_fenced_code_not_flagged(self, tmp_path: Path) -> None:
        body = "Example:\n\n```\n<script>alert(1)</script>\n```\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "unsafe-html-script" not in _codes(validate_md(path))

    def test_script_in_inline_code_not_flagged(self, tmp_path: Path) -> None:
        body = "Never write `<script>` tags.\n"
        path = _write(tmp_path / "demo_v1.0.md", _project_doc(body))
        assert "unsafe-html-script" not in _codes(validate_md(path))


class TestStarterFile:
    def test_bundled_starter_md_validates_clean(self) -> None:
        from importlib import resources

        starter_path = Path(str(resources.files("research_buddy") / "starter.md"))
        assert starter_path.is_file()
        issues = validate_md(starter_path)
        errors = [i for i in issues if i.severity == "error"]
        assert errors == [], (
            "bundled starter.md must pass all mechanical checks at error level; "
            f"found: {[i.format() for i in errors]}"
        )


class TestBriefContextSlots:
    """`_check_brief_context_slots` flags briefs that say 'None.' for a
    context slot whose source section actually has live entries — that's a
    preflight-skipped tell."""

    _SECTIONS_WITH_LIVE_DA = """\
<!-- @anchor: discarded -->
## Discarded Alternatives

<!-- @da: DA-Q1-1 -->
<a id="da-q1-1"></a>

**DA-Q1-1.** Some rejected approach.

<!-- @end: discarded -->

<!-- @anchor: tracker -->
## Tracker

| ID | Topic | Decision | Version |
|----|-------|----------|---------|
| T-000 | Project init | Done | v1.0 |

<!-- @end: tracker -->

<!-- @anchor: rules -->
## Adopted Rules

(none yet)

<!-- @end: rules -->
"""

    def _doc_with_brief(self, slot_value: str) -> str:
        brief = (
            "<!-- @brief-start -->\n"
            "Context that bounds the answer space:\n\n"
            "Already-rejected approaches (do not re-propose):\n"
            f"{slot_value}\n\n"
            "Related prior research already settled in this project:\n"
            "None.\n\n"
            "Active rules that constrain new conclusions:\n"
            "None.\n"
            "<!-- @brief-end -->\n"
        )
        return _project_doc(brief + "\n" + self._SECTIONS_WITH_LIVE_DA)

    def test_none_in_slot_with_live_section_warns(self, tmp_path: Path) -> None:
        path = _write(tmp_path / "demo_v1.0-source.md", self._doc_with_brief("None."))
        codes = _codes(validate_md(path))
        assert "brief-slot-empty-but-section-non-empty" in codes

    def test_none_relevant_with_reasoning_does_not_warn(self, tmp_path: Path) -> None:
        # "None relevant." (with anything other than literal "None.") is
        # the agent's escape hatch when DAs exist but none are relevant
        # to this turn's topic.
        path = _write(
            tmp_path / "demo_v1.0-source.md",
            self._doc_with_brief("None relevant. (DA-Q1-1 covers a different domain.)"),
        )
        codes = _codes(validate_md(path))
        assert "brief-slot-empty-but-section-non-empty" not in codes

    def test_no_brief_no_check(self, tmp_path: Path) -> None:
        # Source files (Turn 2 output) typically lack the brief markers;
        # the check must not fire on them.
        path = _write(tmp_path / "demo_v1.0-source.md", _project_doc(self._SECTIONS_WITH_LIVE_DA))
        codes = _codes(validate_md(path))
        assert "brief-slot-empty-but-section-non-empty" not in codes


class TestSynthesisLivingSection:
    """The Deliverable Synthesis section is a living section: its content is
    rewritten wholesale each time option (5) is chosen, so the validator must
    NOT fire anchor-removed when the synthesis anchor disappears from prior→new,
    and must NOT fire append-only errors when the section's content changes."""

    def _make_pair(self, tmp_path: Path, prior_body: str, new_body: str) -> tuple[Path, Path]:
        prior = _write(tmp_path / "demo_v1.0.md", _project_doc(prior_body))
        new = _write(tmp_path / "demo_v1.1.md", _project_doc(new_body))
        return new, prior

    # ------------------------------------------------------------------ #
    # anchor-removed exemption
    # ------------------------------------------------------------------ #

    def test_synthesis_anchor_removed_does_not_fire(self, tmp_path: Path) -> None:
        """Removing the synthesis anchor entirely (section dropped) is not an error."""
        prior_body = (
            "<!-- @anchor: synthesis -->\n"
            "## Deliverable Synthesis\n\n"
            "Some compiled findings.\n\n"
            "<!-- @end: synthesis -->\n"
        )
        new_body = "No synthesis section here.\n"
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        codes = _codes(validate_md(new, prior))
        assert "anchor-removed" not in codes

    def test_non_synthesis_anchor_still_fires(self, tmp_path: Path) -> None:
        """Removing a regular (non-living) anchor is still an error."""
        prior_body = "<!-- @anchor: foo -->\nstuff\n<!-- @end: foo -->\n"
        new_body = "no anchors\n"
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        codes = _codes(validate_md(new, prior))
        assert "anchor-removed" in codes

    def test_synthesis_anchor_present_in_both_no_error(self, tmp_path: Path) -> None:
        """When synthesis is present in both versions, no anchor-removed error fires."""
        body = (
            "<!-- @anchor: synthesis -->\n"
            "## Deliverable Synthesis\n\n"
            "Findings here.\n\n"
            "<!-- @end: synthesis -->\n"
        )
        new, prior = self._make_pair(tmp_path, body, body)
        codes = _codes(validate_md(new, prior))
        assert "anchor-removed" not in codes

    # ------------------------------------------------------------------ #
    # content changes don't trigger append-only checks
    # ------------------------------------------------------------------ #

    def test_synthesis_content_change_no_append_only_error(self, tmp_path: Path) -> None:
        """Rewriting the synthesis section's content is not an append-only violation."""
        prior_body = (
            "<!-- @anchor: synthesis -->\n"
            "## Deliverable Synthesis\n\n"
            "- Finding A from Q-001.\n"
            "- Finding B from Q-002.\n\n"
            "<!-- @end: synthesis -->\n"
        )
        new_body = (
            "<!-- @anchor: synthesis -->\n"
            "## Deliverable Synthesis\n\n"
            "- Completely rewritten with new synthesis of all findings.\n\n"
            "<!-- @end: synthesis -->\n"
        )
        new, prior = self._make_pair(tmp_path, prior_body, new_body)
        # No append-only errors — synthesis is a living section
        issues = validate_md(new, prior)
        append_only_codes = {
            "anchor-removed",
            "da-removed",
            "references-entry-removed",
            "changelog-entry-removed",
            "tracker-row-removed",
            "references-bullet-removed",
        }
        fired = {i.code for i in issues} & append_only_codes
        assert fired == set(), f"Unexpected append-only errors: {fired}"


class TestAgentStateValidation:
    """agent_state frontmatter value is validated when present."""

    def _doc_with_state(self, tmp_path: Path, state: str) -> Path:
        fm = _PROJECT_FM.replace(
            'version: "1.0"',
            f'agent_state: {state}\nversion: "1.0"',
        )
        return _write(tmp_path / "demo_v1.0.md", fm + "\n")

    def test_unknown_agent_state_warns(self, tmp_path: Path) -> None:
        path = self._doc_with_state(tmp_path, "in_progress")
        issues = validate_md(path)
        codes = _codes(issues)
        assert "unknown-agent-state" in codes
        msg = next(i.message for i in issues if i.code == "unknown-agent-state")
        assert "in_progress" in msg

    def test_ready_state_no_warning(self, tmp_path: Path) -> None:
        path = self._doc_with_state(tmp_path, "ready")
        codes = _codes(validate_md(path))
        assert "unknown-agent-state" not in codes

    def test_complete_state_no_warning(self, tmp_path: Path) -> None:
        path = self._doc_with_state(tmp_path, "complete")
        codes = _codes(validate_md(path))
        assert "unknown-agent-state" not in codes

    def test_needs_session_zero_state_no_warning(self, tmp_path: Path) -> None:
        path = self._doc_with_state(tmp_path, "needs_session_zero")
        codes = _codes(validate_md(path))
        assert "unknown-agent-state" not in codes

    def test_absent_agent_state_no_warning(self, tmp_path: Path) -> None:
        """agent_state is optional — absence must not trigger the warning."""
        path = _write(tmp_path / "demo_v1.0.md", _PROJECT_FM + "\n")
        codes = _codes(validate_md(path))
        assert "unknown-agent-state" not in codes


def test_unquoted_version_float_is_an_error(tmp_path: Path) -> None:
    text = _PROJECT_FM.replace('version: "1.0"', "version: 1.10")
    path = _write(tmp_path / "demo_v1.10-source.md", text)
    issues = validate_md(path)
    assert "version-not-string" in _codes(issues)
    assert "filename-mismatch" not in _codes(issues)


def test_extract_section_markers_must_stand_alone() -> None:
    from research_buddy.document import Document

    for text in (
        "<!-- @anchor: x --> example\nbody\n<!-- @end: x -->\n",
        "<!-- @anchor: x -->\nbody\n<!-- @end: x --> example\n",
        "<!-- @anchor:\nx -->\nbody\n<!-- @end: x -->\n",
    ):
        assert Document(text).section_text("x") is None
    text = "<!-- @anchor: x -->\nbody\n<!-- @end: x -->\n"
    assert Document(text).section_text("x") == "\nbody\n"

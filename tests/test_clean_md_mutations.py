"""Targeted tests that kill mutmut survivors in `research_buddy.clean_md`:
exact outputs for the preamble / framework stripping and the framework-target
collection boundaries."""

from __future__ import annotations

from pathlib import Path

import pytest

from research_buddy.clean_md import (
    CLEAN_VIEW_NOTE,
    clean_md,
    clean_md_text,
    collect_framework_targets,
    main,
    project_domain,
    strip_agent_preamble,
    strip_framework_block,
    unwrap_framework_links,
)
from research_buddy.document import FRAMEWORK_END, FRAMEWORK_START

_FM = {"file_name": "demo", "version": "1.0"}
_NOTE = CLEAN_VIEW_NOTE.format(source_name="demo_v1.0-source.md")


class TestStripAgentPreamble:
    def test_exact_replacement(self) -> None:
        text = "---\na: 1\n---\n<!-- preamble -->\nmore\n<!-- @anchor: title -->\n# T\n"
        out = strip_agent_preamble(text, _FM)
        assert out == f"---\na: 1\n---\n\n{_NOTE}\n\n<!-- @anchor: title -->\n# T\n"

    def test_no_trailing_newline_preserved(self) -> None:
        text = "---\na: 1\n---\npre\n<!-- @anchor: title -->\n# T"
        assert strip_agent_preamble(text, _FM).endswith("# T")

    def test_trailing_newline_kept_when_present(self) -> None:
        text = "---\na: 1\n---\npre\n<!-- @anchor: title -->\n# T\n"
        out = strip_agent_preamble(text, _FM)
        assert out.endswith("# T\n") and not out.endswith("\n\n")

    def test_title_anchor_directly_after_frontmatter(self) -> None:
        text = "---\na: 1\n---\n<!-- @anchor: title -->\n# T\n"
        out = strip_agent_preamble(text, _FM)
        assert out == f"---\na: 1\n---\n\n{_NOTE}\n\n<!-- @anchor: title -->\n# T\n"

    def test_empty_frontmatter_block(self) -> None:
        text = "---\n---\npre\n<!-- @anchor: title -->\n# T\n"
        out = strip_agent_preamble(text, _FM)
        assert out == f"---\n---\n\n{_NOTE}\n\n<!-- @anchor: title -->\n# T\n"

    def test_title_before_frontmatter_close_ignored(self) -> None:
        # a title anchor INSIDE the frontmatter must not count; search starts after it
        text = "---\n<!-- @anchor: title -->\n---\nbody\n"
        assert strip_agent_preamble(text, _FM) == text

    def test_title_anchor_one_line_after_close_found(self) -> None:
        text = "---\na: 1\n---\n<!-- @anchor: title -->\n"
        assert "CLEAN VIEW" in strip_agent_preamble(text, _FM)

    def test_noops(self) -> None:
        for t in (
            "",
            "no frontmatter\n<!-- @anchor: title -->\n",
            "  ---\na: 1\n---\n<!-- @anchor: title -->\n",
            "---\na: 1\n",  # unterminated
            "---\na: 1\n---\nno title anchor\n",
        ):
            assert strip_agent_preamble(t, _FM) == t

    def test_frontmatter_closer_with_trailing_space(self) -> None:
        text = "---  \na: 1\n---  \npre\n  <!-- @anchor: title -->  \n# T\n"
        out = strip_agent_preamble(text, _FM)
        assert "CLEAN VIEW" in out and "pre\n" not in out
        assert out.splitlines()[-2] == "  <!-- @anchor: title -->  "

    def test_closing_not_matched_when_indented(self) -> None:
        text = "---\na: 1\n  ---\nx\n"
        assert strip_agent_preamble(text, _FM) == text

    def test_frontmatter_content_preserved_before_close(self) -> None:
        text = "---\na: 1\nb: 2\n---\npre\n<!-- @anchor: title -->\n"
        out = strip_agent_preamble(text, _FM)
        assert out.startswith("---\na: 1\nb: 2\n---\n\n")


class TestStripFrameworkBlock:
    def test_blank_lines_and_one_separator_dropped(self) -> None:
        text = f"A\n{FRAMEWORK_START}\nx\n{FRAMEWORK_END}\n\n\n---\n---\nB\n"
        assert strip_framework_block(text) == "A\n---\nB\n"

    def test_no_separator_after_block(self) -> None:
        text = f"A\n{FRAMEWORK_START}\nx\n{FRAMEWORK_END}\nB\n"
        assert strip_framework_block(text) == "A\nB\n"

    def test_block_at_end_of_file(self) -> None:
        text = f"A\n{FRAMEWORK_START}\nx\n{FRAMEWORK_END}\n\n"
        assert strip_framework_block(text) == "A\n"

    def test_block_at_end_without_trailing_blank(self) -> None:
        assert strip_framework_block(f"A\n{FRAMEWORK_START}\n{FRAMEWORK_END}") == "A\n"

    def test_end_marker_is_last_line_then_separator_missing(self) -> None:
        text = f"{FRAMEWORK_START}\n{FRAMEWORK_END}\n---"
        assert strip_framework_block(text) == "\n"

    def test_separator_not_consumed_when_blank_run_reaches_eof(self) -> None:
        assert strip_framework_block(f"{FRAMEWORK_START}\n{FRAMEWORK_END}\n\n\n") == "\n"

    def test_trailing_newline_added_only_if_missing(self) -> None:
        assert strip_framework_block("a\nb") == "a\nb\n"
        assert strip_framework_block("a\nb\n") == "a\nb\n"

    def test_only_one_separator_removed(self) -> None:
        text = f"{FRAMEWORK_START}\n{FRAMEWORK_END}\n---\n\n---\nB\n"
        assert strip_framework_block(text) == "\n---\nB\n"

    def test_marker_with_surrounding_whitespace_matches(self) -> None:
        text = f"A\n  {FRAMEWORK_START}  \nx\n  {FRAMEWORK_END}  \nB\n"
        assert strip_framework_block(text) == "A\nB\n"

    def test_two_blocks_both_removed(self) -> None:
        blk = f"{FRAMEWORK_START}\nx\n{FRAMEWORK_END}\n"
        assert strip_framework_block(f"A\n{blk}B\n{blk}C\n") == "A\nB\nC\n"


class TestCollectTargets:
    def _fw(self, body: str) -> str:
        return f"# outside\n{FRAMEWORK_START}\n{body}\n{FRAMEWORK_END}\n# after\n"

    def test_block_starting_on_line_zero(self) -> None:
        text = f"{FRAMEWORK_START}\n## Inside Heading\n{FRAMEWORK_END}\n"
        assert collect_framework_targets(text) == {"inside-heading"}

    def test_block_start_on_line_zero_with_end_on_line_one(self) -> None:
        text = f"{FRAMEWORK_START}\n{FRAMEWORK_END}\n"
        assert collect_framework_targets(text) == set()

    def test_only_start_or_only_end(self) -> None:
        assert collect_framework_targets(f"{FRAMEWORK_START}\n## H\n") == set()
        assert collect_framework_targets(f"## H\n{FRAMEWORK_END}\n") == set()

    def test_end_before_start_is_empty(self) -> None:
        text = f"{FRAMEWORK_END}\n## H\n{FRAMEWORK_START}\n"
        assert collect_framework_targets(text) == set()

    def test_heading_on_boundary_lines_not_possible_but_inside_included(self) -> None:
        text = self._fw('## Alpha\n<a id="beta"></a>')
        assert collect_framework_targets(text) == {"alpha", "beta"}

    def test_outside_block_not_collected(self) -> None:
        text = self._fw("## Alpha")
        assert "outside" not in collect_framework_targets(text)
        assert "after" not in collect_framework_targets(text)

    def test_first_start_and_first_end_after_it_win(self) -> None:
        text = (
            f"{FRAMEWORK_START}\n## One\n{FRAMEWORK_START}\n## Two\n"
            f"{FRAMEWORK_END}\n## Three\n{FRAMEWORK_END}\n## Four\n"
        )
        assert collect_framework_targets(text) == {"one", "two"}

    def test_fenced_lines_skipped_but_scanning_continues(self) -> None:
        text = self._fw('```\n## Fenced\n<a id="fid"></a>\n```\n## Real')
        assert collect_framework_targets(text) == {"real"}

    def test_empty_slug_heading_not_added(self) -> None:
        text = self._fw("## !!!\n## Ok")
        assert collect_framework_targets(text) == {"ok"}

    def test_last_line_of_block_is_the_end_marker_only(self) -> None:
        # a heading on the line right before @end is included
        text = f"{FRAMEWORK_START}\n## Last\n{FRAMEWORK_END}\n"
        assert collect_framework_targets(text) == {"last"}

    def test_first_line_after_start_is_scanned(self) -> None:
        text = f"{FRAMEWORK_START}\n## First\n## Second\n{FRAMEWORK_END}\n"
        assert collect_framework_targets(text) == {"first", "second"}

    def test_start_line_index_included_in_scan_range(self) -> None:
        # anchors on the start marker's own line count (range starts at start_idx)
        text = f'<a id="x"></a>{FRAMEWORK_START}\n'
        # not a full-line marker -> no block
        assert collect_framework_targets(text) == set()


class TestMisc:
    def test_unwrap_leaves_other_links_and_handles_multiple(self) -> None:
        out = unwrap_framework_links("[a](#x) [b](#y) [c](#x)", {"x"})
        assert out == "a [b](#y) c"

    def test_project_domain(self) -> None:
        assert project_domain({}) is None
        assert project_domain({"project": "str"}) is None
        assert project_domain({"project": {"domain": "d"}}) == "d"

    def test_clean_md_text_collapses_blank_runs(self) -> None:
        out = clean_md_text("---\nproject: {domain: d}\n---\na\n\n\n\n\nb\n", {})
        assert out.endswith("a\n\nb\n")


_SRC = f"""\
---
doc_format_version: 2
file_name: demo
version: "1.0"
title: Demo
date: "2026-01-01"
project:
  domain: ML
---
<!-- agent preamble -->
<!-- @anchor: title -->
# Old
<!-- @end: title -->

---

{FRAMEWORK_START}
## Framework Heading
{FRAMEWORK_END}

---

## Body
see [fw](#framework-heading) and [body](#body)
"""


class TestCleanMdIO:
    def test_end_to_end_output(self, tmp_path: Path) -> None:
        src = tmp_path / "demo_v1.0-source.md"
        src.write_text(_SRC, encoding="utf-8")
        out = clean_md(src)
        assert out == tmp_path / "demo_v1.0.md"
        text = out.read_text(encoding="utf-8")
        assert "CLEAN VIEW" in text
        assert "demo_v1.0-source.md" in text
        assert "agent preamble" not in text
        assert "Framework Heading" not in text
        assert "see fw and [body](#body)" in text
        assert "# Demo — Research Document" in text
        assert "**Version:** 1.0 · **Updated:** 2026-01-01" in text

    def test_errors(self, tmp_path: Path) -> None:
        p = tmp_path / "s.md"
        p.write_text(
            "---\ndoc_format_version: 2\nproject:\n  domain: null\n---\n", encoding="utf-8"
        )
        with pytest.raises(ValueError) as ei:
            clean_md(p)
        assert "starter file (project.domain is null)" in str(ei.value)
        p.write_text("---\ndoc_format_version: 1\n---\n", encoding="utf-8")
        with pytest.raises(ValueError, match="doc_format_version is not 2"):
            clean_md(p)
        p.write_text("no fm", encoding="utf-8")
        with pytest.raises(ValueError, match="missing or invalid YAML frontmatter"):
            clean_md(p)

    def test_overwrite_refused(self, tmp_path: Path) -> None:
        src = tmp_path / "demo_v1.0-source.md"
        src.write_text(_SRC, encoding="utf-8")
        with pytest.raises(ValueError, match="would overwrite the source file"):
            clean_md(src, src)


class TestMain:
    def _src(self, tmp_path: Path) -> Path:
        src = tmp_path / "demo_v1.0-source.md"
        src.write_text(_SRC, encoding="utf-8")
        return src

    def test_missing_file(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main([str(tmp_path / "nope.md")]) == 2
        assert "not found" in capsys.readouterr().err

    def test_writes_and_reports(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        src = self._src(tmp_path)
        assert main([str(src)]) == 0
        out = capsys.readouterr().out
        assert "demo_v1.0-source.md → demo_v1.0.md" in out
        assert "bytes," in out and "% smaller" in out
        assert (tmp_path / "demo_v1.0.md").exists()

    def test_output_flag(self, tmp_path: Path) -> None:
        src = self._src(tmp_path)
        dest = tmp_path / "custom.md"
        assert main([str(src), "-o", str(dest)]) == 0
        assert dest.exists()

    def test_print_mode(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        src = self._src(tmp_path)
        assert main([str(src), "--print"]) == 0
        out = capsys.readouterr().out
        assert "# Demo — Research Document" in out
        assert not (tmp_path / "demo_v1.0.md").exists()

    def test_print_mode_rejects_non_v2_and_starter(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        p = tmp_path / "x.md"
        p.write_text("---\ndoc_format_version: 1\n---\n", encoding="utf-8")
        assert main([str(p), "--print"]) == 2
        assert "is not a v2 Markdown document" in capsys.readouterr().err
        p.write_text(
            "---\ndoc_format_version: 2\nproject:\n  domain: null\n---\n", encoding="utf-8"
        )
        assert main([str(p), "--print"]) == 2
        assert "starter file" in capsys.readouterr().err

    def test_value_error_reported(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        p = tmp_path / "x.md"
        p.write_text("---\ndoc_format_version: 1\n---\n", encoding="utf-8")
        assert main([str(p)]) == 2
        assert capsys.readouterr().err.startswith("Error: ")

    def test_help_text(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit):
            main(["--help"])
        out = " ".join(capsys.readouterr().out.split())
        assert "Generate the clean view of a v2 Markdown research document." in out
        assert "Path to the *_v*-source.md file" in out
        assert "Output path (default: {file_name}_v{version}.md alongside source)" in out
        assert "Write to stdout instead of a file" in out


class TestMoreCleanMd:
    def test_outside_headings_before_block_not_collected(self) -> None:
        text = f"# a\n## Outside One\n## Outside Two\n{FRAMEWORK_START}\n## In\n{FRAMEWORK_END}\n"
        assert collect_framework_targets(text) == {"in"}

    def test_title_block_fallbacks_exact(self) -> None:
        from research_buddy.clean_md import _title_replacement

        assert _title_replacement({}) == (
            "<!-- @anchor: title -->\n"
            "\n"
            "# Untitled — Research Document\n"
            "\n"
            "**Version:** ?\n"
            "\n"
            "<!-- @end: title -->"
        )

    def test_title_block_full_exact(self) -> None:
        from research_buddy.clean_md import _title_replacement

        fm = {"title": "T", "version": "2.1", "date": "2026-02-03", "subtitle": "Sub"}
        assert _title_replacement(fm) == (
            "<!-- @anchor: title -->\n"
            "\n"
            "# T — Research Document\n"
            "\n"
            "*Sub*\n"
            "\n"
            "**Version:** 2.1 · **Updated:** 2026-02-03\n"
            "\n"
            "<!-- @end: title -->"
        )

    def test_derive_clean_path_needs_both_fields(self) -> None:
        from research_buddy.clean_md import derive_clean_path

        p = Path("/x/foo_v9-source.md")
        assert derive_clean_path(p, {"file_name": "a", "version": "1"}) == Path("/x/a_v1.md")
        assert derive_clean_path(p, {"file_name": "a"}) == Path("/x/foo_v9.md")
        assert derive_clean_path(p, {"version": "1"}) == Path("/x/foo_v9.md")

    def test_main_reports_exact_sizes_and_percentage(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        src = tmp_path / "demo_v1.0-source.md"
        src.write_text(_SRC, encoding="utf-8")
        assert main([str(src)]) == 0
        a = src.stat().st_size
        b = (tmp_path / "demo_v1.0.md").stat().st_size
        pct = (1 - b / a) * 100
        assert f"({a:,} → {b:,} bytes, {pct:.0f}% smaller)" in capsys.readouterr().out

    def test_main_print_accepts_legacy_format_version_key(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        src = tmp_path / "x.md"
        src.write_text(_SRC.replace("doc_format_version", "format_version"), encoding="utf-8")
        assert main([str(src), "--print"]) == 0
        assert "# Demo — Research Document" in capsys.readouterr().out


@pytest.mark.parametrize(
    "block",
    [
        f"{FRAMEWORK_START}\n```\n{FRAMEWORK_END}\nx\n",
        f"```\n{FRAMEWORK_START}\nmanual\n{FRAMEWORK_END}\n",
        f"{FRAMEWORK_START}\nmanual\n",
    ],
)
def test_clean_refuses_when_the_framework_has_no_clear_end(block: str) -> None:
    with pytest.raises(ValueError, match="framework block"):
        clean_md_text(f"---\na: 1\n---\n{block}", _FM)

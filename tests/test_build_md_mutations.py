"""Targeted tests that kill mutmut survivors in `research_buddy.build_md`:
the table render rules, `_extract_table_cells` and `_mark_references_list`."""

from __future__ import annotations

from typing import Any

from markdown_it import MarkdownIt

from research_buddy.build_md import (
    _extract_table_cells,
    _install_table_layout_rules,
    _mark_references_list,
    _md_renderer,
)
from research_buddy.table_layout import TableLayout

_TABLE = "| a | b |\n|---|---|\n| 1 | 2 |\n"
_TWO_TABLES = _TABLE + "\n" + "| c |\n|---|\n| 3 |\n"


def _render(text: str, env: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    env = {} if env is None else env
    md = _md_renderer()
    return md.render(text, env), env


def _tokens(text: str) -> list[Any]:
    return _md_renderer().parse(text, {})


class TestTableRenderRules:
    def test_no_layouts_plain_table(self) -> None:
        html, env = _render(_TABLE)
        assert html == (
            '<div class="table-wrap"><table>\n'
            "<thead>\n<tr><th>a</th>\n<th>b</th>\n</tr>\n</thead>\n"
            "<tbody>\n<tr><td>1</td>\n<td>2</td>\n</tr>\n</tbody>\n"
            "</table></div>\n"
        )
        assert env["_rb_table_idx"] == 1

    def test_layout_fixed_widths_and_nowrap(self) -> None:
        layout = TableLayout(col_widths={0: "30%", 1: "70%"}, nowrap=(True, False), use_fixed=True)
        html, env = _render(_TABLE, {"_rb_layouts": [layout]})
        assert html.startswith(
            '<div class="table-wrap"><table class="t-fixed">'
            '<colgroup><col style="width:30%"><col style="width:70%"></colgroup>\n'
        )
        assert '<td class="nw">1</td>\n<td>2</td>' in html
        assert "<th>a</th>\n<th>b</th>" in html
        assert env["_rb_cur_layout"] is layout
        assert env["_rb_table_idx"] == 1

    def test_not_fixed_has_no_class(self) -> None:
        layout = TableLayout(col_widths={}, nowrap=(False, False), use_fixed=False)
        html, _ = _render(_TABLE, {"_rb_layouts": [layout]})
        assert html.startswith('<div class="table-wrap"><table>\n<thead>')
        assert "colgroup" not in html

    def test_partial_col_widths_emit_bare_col(self) -> None:
        layout = TableLayout(col_widths={1: "40%"}, nowrap=(False, False), use_fixed=False)
        html, _ = _render(_TABLE, {"_rb_layouts": [layout]})
        assert '<colgroup><col><col style="width:40%"></colgroup>\n' in html

    def test_empty_width_string_is_bare_col(self) -> None:
        layout = TableLayout(col_widths={0: "", 1: "5%"}, nowrap=(False, False), use_fixed=False)
        html, _ = _render(_TABLE, {"_rb_layouts": [layout]})
        assert '<colgroup><col><col style="width:5%"></colgroup>' in html

    def test_colgroup_has_one_col_per_nowrap_entry(self) -> None:
        layout = TableLayout(col_widths={0: "10%"}, nowrap=(False, False, False), use_fixed=False)
        html, _ = _render(_TABLE, {"_rb_layouts": [layout]})
        assert html.count("<col") - html.count("<colgroup") == 3

    def test_layouts_consumed_in_order_and_missing_layout_is_plain(self) -> None:
        l1 = TableLayout(col_widths={}, nowrap=(True, True), use_fixed=True)
        html, env = _render(_TWO_TABLES, {"_rb_layouts": [l1]})
        first, second = html.split("</table></div>\n")[:2]
        assert "t-fixed" in first and '<td class="nw">1</td>' in first
        assert "t-fixed" not in second and "nw" not in second
        assert env["_rb_table_idx"] == 2
        assert env["_rb_cur_layout"] is None

    def test_second_layout_applies_to_second_table(self) -> None:
        l1 = TableLayout(col_widths={}, nowrap=(False, False), use_fixed=False)
        l2 = TableLayout(col_widths={}, nowrap=(True,), use_fixed=True)
        html, env = _render(_TWO_TABLES, {"_rb_layouts": [l1, l2]})
        first, second = html.split("</table></div>\n")[:2]
        assert "t-fixed" not in first and "t-fixed" in second
        assert '<td class="nw">3</td>' in second
        assert env["_rb_cur_layout"] is l2

    def test_table_idx_continues_from_env(self) -> None:
        l1 = TableLayout(col_widths={}, nowrap=(False, False), use_fixed=False)
        l2 = TableLayout(col_widths={}, nowrap=(False, False), use_fixed=True)
        html, env = _render(_TABLE, {"_rb_layouts": [l1, l2], "_rb_table_idx": 1})
        assert "t-fixed" in html
        assert env["_rb_table_idx"] == 2

    def test_idx_equal_to_len_has_no_layout(self) -> None:
        l1 = TableLayout(col_widths={}, nowrap=(True, True), use_fixed=True)
        html, _ = _render(_TABLE, {"_rb_layouts": [l1], "_rb_table_idx": 1})
        assert "t-fixed" not in html and "nw" not in html

    def test_none_layouts_in_env_treated_as_empty(self) -> None:
        html, env = _render(_TABLE, {"_rb_layouts": None})
        assert "t-fixed" not in html
        assert env["_rb_table_idx"] == 1

    def test_col_idx_resets_each_row(self) -> None:
        text = "| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n"
        layout = TableLayout(col_widths={}, nowrap=(True, False), use_fixed=False)
        html, _ = _render(text, {"_rb_layouts": [layout]})
        assert '<td class="nw">1</td>\n<td>2</td>' in html
        assert '<td class="nw">3</td>\n<td>4</td>' in html

    def test_header_cells_advance_but_do_not_reset_between_rows(self) -> None:
        # nowrap applies to td only; th columns still bump the counter
        text = "| a | b | c |\n|---|---|---|\n| 1 | 2 | 3 |\n"
        layout = TableLayout(col_widths={}, nowrap=(False, True, True), use_fixed=False)
        html, _ = _render(text, {"_rb_layouts": [layout]})
        assert "<td>1</td>" in html and '<td class="nw">2</td>' in html
        assert '<td class="nw">3</td>' in html
        assert "<th>" in html and "th class" not in html

    def test_col_beyond_nowrap_len_is_plain_td(self) -> None:
        layout = TableLayout(col_widths={}, nowrap=(True,), use_fixed=False)
        html, _ = _render(_TABLE, {"_rb_layouts": [layout]})
        assert '<td class="nw">1</td>\n<td>2</td>' in html

    def test_col_idx_counts_up_through_row(self) -> None:
        env: dict[str, Any] = {}
        _render(_TABLE, env)
        assert env["_rb_col_idx"] == 2

    def test_missing_cur_layout_in_td_is_plain(self) -> None:
        md = MarkdownIt("commonmark").enable("table")
        _install_table_layout_rules(md)
        # render only the row/cell tokens, bypassing table_open (no _rb_cur_layout set)
        toks = md.parse(_TABLE)
        rows = [t for t in toks if t.type not in ("table_open", "table_close")]
        env: dict[str, Any] = {}
        assert "<td>1</td>\n<td>2</td>" in md.renderer.render(rows, md.options, env)

    def test_render_rules_are_registered_on_fresh_instance(self) -> None:
        md = MarkdownIt("commonmark").enable("table")
        _install_table_layout_rules(md)
        out = md.render(_TABLE)
        assert out.startswith('<div class="table-wrap"><table>\n')
        assert "<tr><th>a</th>\n" in out and out.endswith("</table></div>\n")

    def test_th_without_prior_col_idx(self) -> None:
        md = MarkdownIt("commonmark").enable("table")
        _install_table_layout_rules(md)
        env: dict[str, Any] = {}
        toks = [t for t in md.parse(_TABLE) if t.type == "th_open"]
        md.renderer.render(toks[:1], md.options, env)
        assert env["_rb_col_idx"] == 1
        md.renderer.render(toks[:1], md.options, env)
        assert env["_rb_col_idx"] == 2


class TestExtractTableCells:
    def test_single_table(self) -> None:
        assert _extract_table_cells(_tokens(_TABLE)) == [[["a", "b"], ["1", "2"]]]

    def test_two_tables_in_order(self) -> None:
        assert _extract_table_cells(_tokens(_TWO_TABLES)) == [
            [["a", "b"], ["1", "2"]],
            [["c"], ["3"]],
        ]

    def test_text_before_and_between_tables_ignored(self) -> None:
        text = "para\n\n" + _TABLE + "\nbetween\n\n" + _TABLE
        res = _extract_table_cells(_tokens(text))
        assert len(res) == 2 and res[0] == res[1] == [["a", "b"], ["1", "2"]]

    def test_no_tables(self) -> None:
        assert _extract_table_cells(_tokens("just text\n\n- list\n")) == []
        assert _extract_table_cells([]) == []

    def test_table_at_first_token(self) -> None:
        toks = _tokens(_TABLE)
        assert toks[0].type == "table_open"
        assert len(_extract_table_cells(toks)) == 1

    def test_cell_content_is_raw_inline_source(self) -> None:
        text = "| **bold** | `c` |\n|---|---|\n| [l](#x) | y |\n"
        assert _extract_table_cells(_tokens(text)) == [[["**bold**", "`c`"], ["[l](#x)", "y"]]]

    def test_inline_content_outside_tables_not_collected(self) -> None:
        text = "hello *there*\n\n" + _TABLE
        assert _extract_table_cells(_tokens(text)) == [[["a", "b"], ["1", "2"]]]

    def test_empty_body_cells(self) -> None:
        text = "| a | b |\n|---|---|\n|  |  |\n"
        assert _extract_table_cells(_tokens(text)) == [[["a", "b"], ["", ""]]]

    def test_header_only_table(self) -> None:
        assert _extract_table_cells(_tokens("| a |\n|---|\n")) == [[["a"]]]

    def test_back_to_back_tables_each_collected(self) -> None:
        toks = _tokens(_TABLE) + _tokens(_TABLE)
        assert len(_extract_table_cells(toks)) == 2

    def test_unterminated_table_tokens_do_not_hang_or_crash(self) -> None:
        toks = [t for t in _tokens(_TABLE) if t.type != "table_close"]
        res = _extract_table_cells(toks)
        assert res == [[["a", "b"], ["1", "2"]]]

    def test_inline_before_first_tr_is_dropped_not_misattributed(self) -> None:
        toks = _tokens(_TABLE)
        stray = next(t for t in toks if t.type == "inline")
        idx = next(i for i, t in enumerate(toks) if t.type == "table_open")
        toks.insert(idx + 1, stray)
        assert _extract_table_cells(toks) == [[["a", "b"], ["1", "2"]]]


_REF = "<!-- @anchor: references -->\n\n"


class TestMarkReferencesList:
    def _classes(self, tokens: list[Any]) -> list[str | None]:
        return [t.attrGet("class") for t in tokens if t.type == "bullet_list_open"]

    def test_first_list_after_anchor_marked(self) -> None:
        toks = _tokens(_REF + "- a\n- b\n\n# h\n\n- c\n")
        _mark_references_list(toks)
        assert self._classes(toks) == ["references", None]

    def test_no_anchor_nothing_marked(self) -> None:
        toks = _tokens("- a\n")
        _mark_references_list(toks)
        assert self._classes(toks) == [None]

    def test_anchor_is_the_marker_every_command_reads(self) -> None:
        for marker, cls in (
            ("  <!-- @anchor:   references  -->", "references"),
            ("<!--  @ANCHOR: References -->", None),
        ):
            toks = _tokens(f"{marker}\n\n- a\n")
            _mark_references_list(toks)
            assert self._classes(toks) == [cls]

    def test_other_anchor_not_arming(self) -> None:
        toks = _tokens("<!-- @anchor: changelog -->\n\n- a\n")
        _mark_references_list(toks)
        assert self._classes(toks) == [None]

    def test_html_block_without_anchor_does_not_arm(self) -> None:
        toks = _tokens("<div>x</div>\n\n- a\n")
        _mark_references_list(toks)
        assert self._classes(toks) == [None]

    def test_non_html_token_with_anchor_text_does_not_arm(self) -> None:
        toks = _tokens("para mentions <!-- @anchor: references --> inline\n\n- a\n")
        assert all(t.type != "html_block" for t in toks)
        _mark_references_list(toks)
        assert self._classes(toks) == [None]

    def test_existing_class_is_extended(self) -> None:
        toks = _tokens(_REF + "- a\n")
        lst = next(t for t in toks if t.type == "bullet_list_open")
        lst.attrSet("class", "x y")
        _mark_references_list(toks)
        assert lst.attrGet("class") == "x y references"

    def test_heading_between_anchor_and_list_keeps_arming(self) -> None:
        toks = _tokens(_REF + "### v1.0 — date\n\n- a\n")
        _mark_references_list(toks)
        assert self._classes(toks) == ["references"]

    def test_table_disarms(self) -> None:
        toks = _tokens(_REF + _TABLE + "\n- a\n")
        _mark_references_list(toks)
        assert self._classes(toks) == [None]

    def test_ordered_list_disarms(self) -> None:
        toks = _tokens(_REF + "1. one\n2. two\n\n- a\n")
        _mark_references_list(toks)
        assert self._classes(toks) == [None]

    def test_initial_armed_marks_first_list_only(self) -> None:
        toks = _tokens("- a\n\n# h\n\n- b\n")
        _mark_references_list(toks, initial_armed=True)
        assert self._classes(toks) == ["references", None]

    def test_initial_armed_false_default(self) -> None:
        toks = _tokens("- a\n")
        _mark_references_list(toks, initial_armed=False)
        assert self._classes(toks) == [None]

    def test_rearm_after_marking(self) -> None:
        toks = _tokens(_REF + "- a\n\n# h\n\n" + _REF + "- b\n\n# h2\n\n- c\n")
        _mark_references_list(toks)
        assert self._classes(toks) == ["references", "references", None]

    def test_anchor_before_list_not_consumed_by_paragraph(self) -> None:
        toks = _tokens(_REF + "intro paragraph\n\n- a\n")
        _mark_references_list(toks)
        assert self._classes(toks) == ["references"]

    def test_second_anchor_while_armed_keeps_armed(self) -> None:
        toks = _tokens(_REF + _REF + "- a\n")
        _mark_references_list(toks)
        assert self._classes(toks) == ["references"]

    def test_html_block_none_content_safe(self) -> None:
        toks = _tokens(_REF + "- a\n")
        html = next(t for t in toks if t.type == "html_block")
        html.content = ""
        _mark_references_list(toks)
        assert self._classes(toks) == [None]

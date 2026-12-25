"""Build single-file HTML from a v2 Markdown research document.

Renders the shared chrome from `chrome.py` (tab bar, sidebar nav, hljs, theme
toggle, Research Buddy footer).

Mapping:
- YAML frontmatter → page title / version / date / lang.
- Each top-level H2 in the body → one tab. Tab id = slug of the H2 text.
- H3 / H4 headings within a tab → sidebar nav entries.
- Markdown body of each tab is rendered with markdown-it-py + GFM tables.
  Raw HTML (e.g. `<a id="...">`, `<!-- @anchor: ... -->`) passes through.

Public entry point: `build_md_html(text, *, theme_css=None) -> str`.
"""

from __future__ import annotations

import functools
import html as html_lib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import yaml
from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.anchors import anchors_plugin

from research_buddy.chrome import (
    _RB_FOOTER_CSS,
    BuildState,
    _build_rb_footer_html,
    _get_env,
    _load_asset,
    _neutralize_style_close,
    _resolve_lang_code,
)
from research_buddy.clean_md import (
    collect_framework_targets,
    parse_frontmatter,
    project_domain,
    strip_framework_block,
    unwrap_framework_links,
)
from research_buddy.document import line_in_fence, parse_marker
from research_buddy.images import is_image_data_uri
from research_buddy.localize import localized_label
from research_buddy.md_common import slugify
from research_buddy.sanitize_html import is_reserved_id, sanitize_html
from research_buddy.table_layout import TableLayout, compute_layouts

# ---------------------------------------------------------------------------
# Markdown renderer
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def _md_renderer() -> MarkdownIt:
    """A configured markdown-it-py instance.

    Cached for the lifetime of the process — building one is cheap but not
    free, and `build_md_html` is called once per document. `html=True` lets
    raw HTML (`<a id>`, anchor comments, inline images) flow through. The
    anchors plugin assigns slug IDs to H1-H6 so sidebar links resolve.

    Custom render rules wrap each `<table>` in `<div class="table-wrap">` and
    apply per-table layouts (colgroup widths, `t-fixed` class, per-cell `nw`
    nowrap class) read from `env["_rb_layouts"]`. The layouts are computed
    globally across all tabs so structurally similar tables align — see
    `build_md_html`.
    """
    md = MarkdownIt("commonmark", {"html": True})
    md.enable("table")
    # markdown-it accepts some image data URIs but not SVG or AVIF. The sanitizer is
    # what decides which URLs survive.
    accepts = md.validateLink
    md.validateLink = lambda url: accepts(url) or is_image_data_uri(url)  # type: ignore[method-assign]
    md.use(anchors_plugin, max_level=6, permalink=False, slug_func=slugify)
    _install_table_layout_rules(md)
    return md


# ---------------------------------------------------------------------------
# Render rules: wrap tables and apply pre-computed layouts
# ---------------------------------------------------------------------------


def _install_table_layout_rules(md: MarkdownIt) -> None:
    """Override table_open, table_close, tr_open, td_open, th_open render
    rules so the rendered HTML carries the layouts stashed in `env`.

    Render-time state (current table index, current column index, current
    layout) flows through `env`, never closure-captured — the cached `md`
    instance is reused across builds, so each call must initialize its own
    counters.
    """

    # `add_render_rule` binds these as methods on the renderer, so each gets
    # the renderer as the first positional arg (we ignore it).

    def table_open(
        _self: Any, _tokens: list[Any], _idx: int, _opts: Any, env: dict[str, Any]
    ) -> str:
        layouts: list[TableLayout] = env.get("_rb_layouts") or []
        i = env.get("_rb_table_idx", 0)
        layout = layouts[i] if i < len(layouts) else None
        env["_rb_cur_layout"] = layout
        env["_rb_table_idx"] = i + 1
        cls = ' class="t-fixed"' if (layout and layout.use_fixed) else ""
        out = [f'<div class="table-wrap"><table{cls}>']
        if layout and layout.col_widths:
            ncols = len(layout.nowrap)
            out.append("<colgroup>")
            for j in range(ncols):
                w = layout.col_widths.get(j)
                out.append(f'<col style="width:{w}">' if w else "<col>")
            out.append("</colgroup>")
        return "".join(out) + "\n"

    def table_close(
        _self: Any, _tokens: list[Any], _idx: int, _opts: Any, _env: dict[str, Any]
    ) -> str:
        return "</table></div>\n"

    def tr_open(_self: Any, _tokens: list[Any], _idx: int, _opts: Any, env: dict[str, Any]) -> str:
        env["_rb_col_idx"] = 0
        return "<tr>"

    def td_open(_self: Any, _tokens: list[Any], _idx: int, _opts: Any, env: dict[str, Any]) -> str:
        layout: TableLayout | None = env.get("_rb_cur_layout")
        col = env.get("_rb_col_idx", 0)
        env["_rb_col_idx"] = col + 1
        if layout and col < len(layout.nowrap) and layout.nowrap[col]:
            return '<td class="nw">'
        return "<td>"

    def th_open(_self: Any, _tokens: list[Any], _idx: int, _opts: Any, env: dict[str, Any]) -> str:
        env["_rb_col_idx"] = env.get("_rb_col_idx", 0) + 1
        return "<th>"

    md.add_render_rule("table_open", table_open)
    md.add_render_rule("table_close", table_close)
    md.add_render_rule("tr_open", tr_open)
    md.add_render_rule("td_open", td_open)
    md.add_render_rule("th_open", th_open)


# ---------------------------------------------------------------------------
# v2 element catalog — closed list of rb-* primitives. The shape is fixed by
# starter.md's "Element catalog" section; this module is the renderer side of
# that contract.
# ---------------------------------------------------------------------------

# GFM-style admonitions (`> [!KIND]`). Five kinds match the GitHub default
# (NOTE/TIP/IMPORTANT/WARNING/CAUTION); LIMITATION and HYPOTHESIS are
# research-specific additions documented in the catalog.
_ADMONITION_KINDS: dict[str, tuple[str, str]] = {
    # KIND -> (css_modifier, glyph). The glyphs are deliberate Unicode
    # symbols (information sign, ballot check, star, warning sign, no entry,
    # flag) chosen to read in plain-text fallbacks too.
    "NOTE": ("note", "ℹ"),  # noqa: RUF001 — INFORMATION SOURCE, not Latin i
    "TIP": ("tip", "✓"),
    "IMPORTANT": ("important", "★"),
    "WARNING": ("warning", "⚠"),
    "CAUTION": ("caution", "⛔"),
    "LIMITATION": ("limitation", "⚑"),
    "HYPOTHESIS": ("hypothesis", "?"),
}

_VERDICT_KINDS = {
    "supports": "SUPPORTS",
    "contradicts": "CONTRADICTS",
    "unverifiable": "UNVERIFIABLE",
    "silent": "SILENT",
}

_BANNER_KINDS = {"usage", "agnostic", "cc"}

_ADMONITION_OPENER = re.compile(r"^(\s*)>\s*\[!([A-Z]+)\]\s*$")


def _expand_admonitions(text: str) -> str:
    """Rewrite GFM-admonition blockquotes into wrapper `<div class="callout …">`
    blocks containing plain Markdown body. The wrapper passes through markdown-it
    via `html=True`; the body is parsed normally so prose, lists, code and links
    inside an admonition keep working.

    Done at the text level (not the token level) because markdown-it-py's inline
    children can't be re-parsed cheaply after stripping the `[!KIND]` prefix —
    rewriting the surface text is the simplest correct transform.

    Lines inside fenced code blocks are left untouched.
    """
    lines = text.split("\n")
    if not any("[!" in ln for ln in lines):
        return text
    in_fence = line_in_fence(lines)
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        if in_fence[i]:
            out.append(lines[i])
            i += 1
            continue
        m = _ADMONITION_OPENER.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        kind_raw = m.group(2)
        kind_meta = _ADMONITION_KINDS.get(kind_raw)
        if kind_meta is None:
            out.append(lines[i])
            i += 1
            continue
        indent = m.group(1)
        cls, icon = kind_meta
        body_lines: list[str] = []
        i += 1
        while i < n and not in_fence[i]:
            stripped = lines[i].lstrip()
            if not stripped.startswith(">"):
                break
            body = stripped[1:]
            if body.startswith(" "):
                body = body[1:]
            body_lines.append(body)
            i += 1
        out.append(f'{indent}<div class="callout {cls}">')
        out.append(
            f'{indent}<div class="callout-title">'
            f'<span class="callout-icon">{icon}</span> {kind_raw}</div>'
        )
        out.append("")
        out.extend(body_lines)
        out.append("")
        out.append(f"{indent}</div>")
    return "\n".join(out)


def _md_render(md: MarkdownIt, text: str) -> str:
    """Render a nested Markdown body (card, banner, verdict). Its headings get no id:
    they aren't in the document index, so an id could shadow a real heading's."""
    env: dict[str, Any] = {}
    tokens = md.parse(text, env)
    for tok in tokens:
        if tok.type == "heading_open":
            tok.attrs.pop("id", None)
    return str(md.renderer.render(tokens, md.options, env)).strip()


def _md_render_inline(md: MarkdownIt, text: str) -> str:
    """Render Markdown for an *inline* slot — strip the outer `<p>` when the
    result is a single paragraph. Used for list items and verdict bodies that
    drop straight into a `<li>` / span context.

    NOT used for block-context bodies (cards, banners) — those go through
    `_md_render_body` so multi-paragraph content stays valid HTML; wrapping
    multiple `<p>` blocks in another `<p>` is invalid nesting.
    """
    if not text:
        return ""
    rendered = _md_render(md, text)
    # markdown-it wraps each paragraph in <p>; inside an inline <li>/span slot
    # that's invalid nesting. Merge adjacent paragraphs with <br><br> and strip
    # the wrapper when the whole result is one (possibly merged) paragraph. If
    # other block content is present (a list, <pre>, …) return it verbatim
    # rather than dropping it.
    normalized = re.sub(r"</p>\s*<p>", "<br><br>", rendered)
    m = re.fullmatch(r"<p>(.*?)</p>", normalized, re.DOTALL)
    return m.group(1) if m else rendered


def _md_render_body(md: MarkdownIt, text: str) -> str:
    """Render Markdown for a *block* slot — keep markdown-it's `<p>` wrapping
    intact so multi-paragraph content stays well-formed inside the surrounding
    `<div>` wrapper. The CSS targets `.card p`, `.agnostic p`, `.cc-banner p`
    so single-paragraph and multi-paragraph bodies render identically.
    """
    return _md_render(md, text) if text else ""


def _render_verdict(md: MarkdownIt, kind: str, body: str) -> str:
    badge = _VERDICT_KINDS.get(kind, kind.upper())
    # Verdict body sits inside `<div class="rb-verdict-body">` whose CSS
    # styles direct `<p>` children — keep markdown-it's wrapping.
    body_html = _md_render_body(md, body)
    return (
        f'<div class="rb-verdict {kind}">'
        f'<span class="verdict-badge {kind}">{badge}</span>'
        f'<div class="rb-verdict-body">{body_html}</div>'
        f"</div>"
    )


def _render_cards(md: MarkdownIt, body: str) -> str:
    try:
        cards = yaml.safe_load(body) or []
    except (yaml.YAMLError, ValueError):  # ValueError: impossible dates
        return f"<pre><code>{html_lib.escape(body)}</code></pre>"
    if not isinstance(cards, list):
        return f"<pre><code>{html_lib.escape(body)}</code></pre>"
    cls = "card-grid three" if len(cards) >= 3 else "card-grid"
    parts = [f'<div class="{cls}">']
    for card in cards:
        if not isinstance(card, dict):
            continue
        title = html_lib.escape(str(card.get("title", "")))
        icon = card.get("icon")
        body_md = str(card.get("body", ""))
        body_html = _md_render_body(md, body_md)
        if icon:
            icon_html = f'<span class="card-icon">{html_lib.escape(str(icon))}</span> '
            title_html = f"{icon_html}{title}"
        else:
            title_html = title
        parts.append(
            f'<div class="card"><div class="card-title">{title_html}</div>'
            f'<div class="card-body">{body_html}</div></div>'
        )
    parts.append("</div>")
    return "".join(parts)


def _render_banner(md: MarkdownIt, kind: str, body: str) -> str:
    if kind not in _BANNER_KINDS:
        return f"<pre><code>{html_lib.escape(body)}</code></pre>"
    try:
        data = yaml.safe_load(body) or {}
    except (yaml.YAMLError, ValueError):  # ValueError: impossible dates
        return f"<pre><code>{html_lib.escape(body)}</code></pre>"
    if not isinstance(data, dict):
        data = {}
    title = html_lib.escape(str(data.get("title", "")))
    if kind == "usage":
        # `<li>` is an inline-context slot; strip the outer `<p>` for a clean
        # bullet line.
        items = data.get("items")
        if not isinstance(items, list):
            items = []
        items_html = "".join(f"<li>{_md_render_inline(md, str(i))}</li>" for i in items)
        return f'<div class="usage-banner"><h4>{title}</h4><ul>{items_html}</ul></div>'
    body_md = str(data.get("body", ""))
    body_html = _md_render_body(md, body_md)
    if kind == "agnostic":
        return (
            f'<div class="agnostic"><div class="ico">🌐</div>'
            f'<div><h4>{title}</h4><div class="banner-body">{body_html}</div></div></div>'
        )
    # kind == "cc"
    return (
        f'<div class="cc-banner"><div><h4>{title}</h4>'
        f'<div class="banner-body">{body_html}</div></div></div>'
    )


def _transform_rb_fences(tokens: list[Any], md: MarkdownIt) -> None:
    """Replace fence tokens whose info string starts with `rb-` with html_block
    tokens carrying the rendered HTML.

    Done at the token level (not the text level like admonitions) because the
    YAML body of `rb-cards` / `rb-banner` needs structured parsing, and
    `rb-verdict` body needs a recursive Markdown render that's easiest to drive
    via the same `md` instance.
    """
    for tok in tokens:
        if tok.type != "fence":
            continue
        info = (tok.info or "").strip()
        if not info.startswith("rb-"):
            continue
        parts = info.split(maxsplit=1)
        name = parts[0]
        arg = parts[1].strip() if len(parts) > 1 else ""
        rendered: str | None
        if name == "rb-verdict" and arg in _VERDICT_KINDS:
            rendered = _render_verdict(md, arg, tok.content or "")
        elif name == "rb-cards":
            rendered = _render_cards(md, tok.content or "")
        elif name == "rb-banner" and arg in _BANNER_KINDS:
            rendered = _render_banner(md, arg, tok.content or "")
        else:
            continue
        tok.type = "html_block"
        tok.tag = ""
        tok.info = ""
        tok.content = rendered + "\n"
        tok.children = None


_REFERENCES_ANCHOR = ("anchor", "references")


def _references_tab_index(body: str) -> int | None:
    """Return the index of the tab whose H2 is preceded by
    `<!-- @anchor: references -->`, or None.

    The anchor convention places `<!-- @anchor: NAME -->` immediately *before*
    its `## NAME` heading. After splitting into tabs that comment lands at the
    end of the previous tab — invisible to the per-tab rendering pass. Detect
    the pattern up front and tell the right tab to start "armed" so the
    references list inside picks up its compact styling.
    """
    lines = body.split("\n")
    in_fence = line_in_fence(lines)
    h2_re = re.compile(r"^##\s+\S")
    h2_count = 0
    armed = False
    for i, line in enumerate(lines):
        if in_fence[i]:
            continue
        if parse_marker(line) == _REFERENCES_ANCHOR:
            armed = True
            continue
        if h2_re.match(line):
            if armed:
                return h2_count
            h2_count += 1
            armed = False
    return None


def _mark_references_list(tokens: list[Any], *, initial_armed: bool = False) -> None:
    """Add `class="references"` to the first `<ul>` after a
    `<!-- @anchor: references -->` HTML comment.

    The references anchor is part of the v2 framework — the agent has already
    placed the comment; this function only surfaces it as a visual cue so the
    renderer can give the bibliography compact list styling.

    `initial_armed=True` covers the convention-driven case where the anchor
    sits in the source *before* the tab's H2 and was therefore filtered out
    by `split_into_tabs` (see `_references_tab_index`).
    """
    armed = initial_armed
    for tok in tokens:
        if tok.type == "html_block" and _REFERENCES_ANCHOR in map(
            parse_marker, tok.content.splitlines()
        ):
            armed = True
            continue
        if not armed:
            continue
        if tok.type == "bullet_list_open":
            existing = tok.attrs.get("class", "") if tok.attrs else ""
            new_cls = f"{existing} references".strip() if existing else "references"
            tok.attrSet("class", new_cls)
            armed = False
        elif tok.type in ("table_open", "ordered_list_open"):
            # If we hit another block-level element first, drop the arming —
            # the anchor was for documentation rather than a list directly
            # below it. Headings (H3 inside the references tab) are allowed
            # because the framework writes `### v1.0 — date` above the list.
            armed = False


# ---------------------------------------------------------------------------
# Frontmatter banners (top-of-doc chrome)
# ---------------------------------------------------------------------------


def _render_frontmatter_banners(md: MarkdownIt, banners: Any) -> str:
    """Render the optional `banners` frontmatter as HTML to inject above the
    first tab's content. Each entry is `{kind, title, body|items}` matching
    the rb-banner fenced shape; unknown kinds are skipped silently.
    """
    if not isinstance(banners, list):
        return ""
    parts: list[str] = []
    for entry in banners:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("kind", "")).strip().lower()
        if kind not in _BANNER_KINDS:
            continue
        # The fenced renderer takes a YAML body string; serialise the dict
        # back so a single _render_banner code path handles both.
        payload = {k: v for k, v in entry.items() if k != "kind"}
        parts.append(_render_banner(md, kind, yaml.safe_dump(payload, sort_keys=False)))
    return "".join(parts)


# ---------------------------------------------------------------------------
# Body splitting (fence-aware)
# ---------------------------------------------------------------------------


_H2_RE = re.compile(r"^##\s+(.+?)\s*$")


def split_into_tabs(body: str) -> list[tuple[str, str]]:
    """Split the body on top-level H2 headings.

    Returns a list of (heading_text, body_md) pairs. Content before the first
    H2 is dropped — `build_md` always renders the title block separately
    from the chrome, and the v2 source always opens with the title block.

    Fenced code blocks are respected: `## ` lines inside ``` fences do not
    split tabs.
    """
    lines = body.split("\n")
    in_fence = line_in_fence(lines)

    tabs: list[tuple[str, list[str]]] = []
    current: list[str] | None = None
    current_title: str | None = None

    for i, line in enumerate(lines):
        if in_fence[i]:
            if current is not None:
                current.append(line)
            continue
        m = _H2_RE.match(line)
        if m:
            if current is not None and current_title is not None:
                tabs.append((current_title, current))
            current_title = m.group(1).strip()
            current = []
            continue
        if current is not None:
            current.append(line)

    if current is not None and current_title is not None:
        tabs.append((current_title, current))

    return [(title, "\n".join(body_lines).strip("\n")) for title, body_lines in tabs]


def _before_first_tab(body: str) -> str:
    """The part of `body` above its first H2, which `split_into_tabs` drops."""
    lines = body.split("\n")
    in_fence = line_in_fence(lines)
    for i, line in enumerate(lines):
        if not in_fence[i] and _H2_RE.match(line):
            return "\n".join(lines[:i])
    return body


# ---------------------------------------------------------------------------
# Sidebar nav extraction
# ---------------------------------------------------------------------------


def _process_headings(tokens: list[Any], tab_num: str) -> list[dict[str, Any]]:
    """Walk tokens once, prepend `<span class="num">N.M</span>` to H3/H4
    inline content (matching v1's `<span class="num">` numbering), and return
    nav entries `{level, id, title, num}` for the sidebar.

    Counters reset per tab and within a tab as expected: H3 is `{tab}.{n}`,
    H4 is `{tab}.{n}.{m}` with `m` resetting at each new H3. An H4 appearing
    before any H3 (malformed nesting) is left unnumbered rather than
    fabricating a parent.
    """
    out: list[dict[str, Any]] = []
    h3 = 0
    h4 = 0
    for i, tok in enumerate(tokens):
        if tok.type != "heading_open" or tok.tag not in ("h3", "h4"):
            continue
        level = int(tok.tag[1])
        if tok.tag == "h3":
            h3 += 1
            h4 = 0
            num = f"{tab_num}.{h3}"
        elif h3 == 0:
            num = ""
        else:
            h4 += 1
            num = f"{tab_num}.{h3}.{h4}"
        sid = (tok.attrs.get("id") or "") if tok.attrs else ""
        if i + 1 >= len(tokens) or tokens[i + 1].type != "inline":
            continue
        inline = tokens[i + 1]
        if num:
            span = Token("html_inline", "", 0)
            span.content = f'<span class="num">{num}</span> '
            inline.children = [span, *(inline.children or [])]
        if sid:
            out.append({"level": level, "id": str(sid), "title": inline.content, "num": num})
    return out


def _extract_table_cells(tokens: list[Any]) -> list[list[list[str]]]:
    """Return a list of tables; each table is a list of rows; each row is a
    list of cell-content strings, in render order.

    Headers and body rows are both included — width profiling treats every
    visible cell as content. The caller passes the resulting tables (across
    all tabs, in render order) to `compute_layouts`.
    """
    tables: list[list[list[str]]] = []
    i = 0
    n = len(tokens)
    while i < n:
        if tokens[i].type != "table_open":
            i += 1
            continue
        rows: list[list[str]] = []
        current: list[str] = []
        in_row = False
        j = i + 1
        while j < n and tokens[j].type != "table_close":
            t = tokens[j]
            if t.type == "tr_open":
                current = []
                in_row = True
            elif t.type == "tr_close":
                if in_row:
                    rows.append(current)
                in_row = False
            elif t.type == "inline":
                current.append(t.content)
            j += 1
        tables.append(rows)
        i = j + 1
    return tables


@dataclass(frozen=True)
class _DocumentIndex:
    """A body split into tabs, with its element ids and link targets settled."""

    tabs: list[tuple[str, str]]
    tab_ids: list[str]
    container_ids: frozenset[str]  # generated `tab-{tid}` ids, owned by the chrome
    tokens: list[list[Any]]  # per tab, heading ids assigned
    links: dict[str, str]  # link target (heading slug or raw id) -> element id


def _heading_slug(inline: Any) -> str:
    """Slug of a heading's visible text (markup and raw HTML excluded)."""
    children = inline.children or []
    return slugify("".join(c.content for c in children if c.type in ("text", "code_inline")))


def _next_slug(slug: str, taken: dict[str, int]) -> str:
    """GFM duplicate numbering: `notes`, `notes-1`, `notes-2` in document order."""
    candidate = slug
    while candidate in taken:
        taken[slug] += 1
        candidate = f"{slug}-{taken[slug]}"
    taken[candidate] = 0
    return candidate


def _surviving_ids(html: str, container_ids: frozenset[str]) -> set[str]:
    """Ids in `html` that the sanitizer keeps."""
    ids: set[str] = set()
    sanitize_html(html, container_ids, seen_ids=ids)
    return ids


def _raw_html_ids(tokens: list[Any], container_ids: frozenset[str]) -> set[str]:
    """Ids of raw HTML elements (`<a id="…">`) that survive the sanitizer."""
    parts: list[str] = []
    for tok in tokens:
        if tok.type == "html_block":
            parts.append(tok.content)
        elif tok.type == "inline":
            parts.extend(c.content for c in tok.children or [] if c.type == "html_inline")
    return _surviving_ids("".join(parts), container_ids)


def _index_document(body: str, banners_html: str = "") -> _DocumentIndex:
    """Split `body` into tabs and decide every element id and link target.

    The single source of truth for in-page links: the builder renders from it and
    the validator (`document_references`) accepts exactly the targets it lists.

    Targets are GFM slugs numbered across the whole document. A target is not
    always the element's id: an H2 becomes a tab, so its slug leads to the tab's
    header, as does everything above the first H2 (not rendered); and a heading
    whose slug belongs to the page chrome or to a raw `<a id>` gets another id.
    The raw id wins the link.
    """
    md = _md_renderer()
    tabs = split_into_tabs(body)
    has_h2 = bool(tabs)
    if not tabs:
        # Nothing to render as a tab: emit a single tab carrying the whole body.
        tabs = [("Document", body.strip())]

    state = BuildState()
    tab_ids = [state.unique_id(slugify(label, "tab")) for label, _ in tabs]
    container_ids = frozenset(f"tab-{t}" for t in tab_ids)
    state = BuildState()
    state.used_ids.update(container_ids)

    taken: dict[str, int] = {}
    links: dict[str, str] = {}

    all_tokens = [md.parse(tab_md) for _, tab_md in tabs]
    raw_ids = _surviving_ids(banners_html, container_ids)
    for tokens in all_tokens:
        _transform_rb_fences(tokens, md)
        raw_ids |= _raw_html_ids(tokens, container_ids)
    state.used_ids |= raw_ids

    if has_h2:
        intro = md.parse(_before_first_tab(body))
        top = f"tab-hdr-{tab_ids[0]}"
        for i, tok in enumerate(intro):
            if tok.type == "heading_open" and (slug := _heading_slug(intro[i + 1])):
                links[_next_slug(slug, taken)] = top
        for raw_id in _raw_html_ids(intro, container_ids):
            links.setdefault(raw_id, top)

    for (label, _), tid, tokens in zip(tabs, tab_ids, all_tokens, strict=True):
        if has_h2:
            label_tokens = md.parseInline(label)
            if slug := _heading_slug(label_tokens[0]):
                links[_next_slug(slug, taken)] = f"tab-hdr-{tid}"
            for raw_id in _raw_html_ids(label_tokens, container_ids):
                links.setdefault(raw_id, f"tab-hdr-{tid}")
        for i, tok in enumerate(tokens):
            if tok.type != "heading_open":
                continue
            slug = _heading_slug(tokens[i + 1])
            if not slug:
                tok.attrs.pop("id", None)
                continue
            target = _next_slug(slug, taken)
            # The sanitizer strips chrome-owned ids (`sidebar`, `tab-hdr-*`, …).
            element_id = state.unique_id(f"h-{target}" if is_reserved_id(target) else target)
            tok.attrs["id"] = element_id
            links[target] = element_id

    links.update({raw_id: raw_id for raw_id in raw_ids})
    return _DocumentIndex(tabs, tab_ids, container_ids, all_tokens, links)


def document_references(text: str) -> tuple[set[str], list[str]]:
    """What the HTML built from `text` can link to and which images it shows.

    Returns every `X` for which a `[label](#X)` link works, and every image source.
    """
    text = strip_framework_block(text)
    fm, body_start_idx = parse_frontmatter(text)
    body = "\n".join(text.split("\n")[body_start_idx:])
    md = _md_renderer()
    banners_html = _render_frontmatter_banners(md, (fm or {}).get("banners"))
    index = _index_document(_expand_admonitions(body), banners_html)

    sources: list[str] = []

    def record(src: str) -> str:
        sources.append(src)
        return src

    fragments = [banners_html, *(md.renderInline(label) for label, _ in index.tabs)]
    fragments += [md.renderer.render(tokens, md.options, {}) for tokens in index.tokens]
    for fragment in fragments:
        sanitize_html(fragment, embed_image=record)
    return set(index.links), sources


def _localize_headings(tokens: list[Any], lang_code: str, overrides: dict[str, str] | None) -> None:
    """Swap the DISPLAYED text of framework H3/H4 headings to the document's
    language while leaving their slug ids (already assigned from the English
    text by the anchors plugin) intact.

    Only headings whose inline text is an exact framework section name get
    swapped, and only when a translation exists — so prose headings and
    untranslated languages are untouched. Runs before `_process_headings` so the
    sidebar nav title and the numbered span both pick up the localized text.
    H2s never reach here (they were consumed into tabs); their tab labels are
    localized in the tab-bar pass of `build_md_html`.
    """
    for i, tok in enumerate(tokens):
        if tok.type != "heading_open" or tok.tag not in ("h3", "h4"):
            continue
        if i + 1 >= len(tokens) or tokens[i + 1].type != "inline":
            continue
        inline = tokens[i + 1]
        english = inline.content
        display = localized_label(english, lang_code, overrides)
        if display == english:
            continue
        text_tok = Token("text", "", 0)
        text_tok.content = display
        inline.children = [text_tok]
        inline.content = display


# ---------------------------------------------------------------------------
# Slugs (also used to derive tab IDs)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Top-level entry
# ---------------------------------------------------------------------------


def build_md_html(
    text: str,
    *,
    theme_css: str | None = None,
    keep_framework: bool = False,
    embed_image: Callable[[str], str] | None = None,
) -> str:
    """Render a v2 Markdown source document as a single-file HTML page.

    By default the framework block is stripped and links into it are unwrapped,
    matching the JSON pipeline's `starter.html` (which never renders
    `agent_guidelines.framework`). Pass `keep_framework=True` to render the
    full agent-facing source with the framework visible.

    Args:
        text: Full v2 Markdown source (with YAML frontmatter).
        theme_css: Optional extra CSS appended after the default stylesheet.
        keep_framework: When True, render the framework block as content tabs.
        embed_image: Maps an image source to the one to use (see `images.ImageEmbedder`).
    """
    fm, body_start_idx = parse_frontmatter(text)
    fm = fm or {}

    if not keep_framework:
        framework_targets = collect_framework_targets(text)
        text = strip_framework_block(text)
        text = unwrap_framework_links(text, framework_targets)
        # The frontmatter index from the original text isn't valid after
        # the framework strip rewrites the body. Re-derive.
        _, body_start_idx = parse_frontmatter(text)

    # Starter-mode fallbacks: when frontmatter fields are null (the agent
    # hasn't filled them in yet), emit the same "[FILL in session_zero …]"
    # placeholders the v1 JSON starter uses. Keeps the unconfigured-starter
    # render legible side-by-side with starter.html.
    starter_mode = project_domain(fm) is None
    fill_placeholder = "[FILL in session_zero]"

    def _or_fill(value: Any, label: str) -> str:
        if value:
            return str(value)
        return f"[FILL in session_zero: {label}]" if starter_mode else ""

    doc_title = _or_fill(fm.get("title"), "Project Name") or "Research Document"
    short_title = fm.get("subtitle") or doc_title
    ver = fm.get("version") or (fill_placeholder if starter_mode else "")
    date = fm.get("date") or (fill_placeholder if starter_mode else "")

    # These frontmatter scalars are interpolated raw into the page chrome and
    # the (autoescape=False) Jinja template — including `<title>` and the
    # `<!-- v… -->` comment. Escape them so an agent-authored title like
    # `</title><script>…` can't break out. Display-only values, so escaping is
    # transparent for ordinary text.
    doc_title = html_lib.escape(str(doc_title))
    short_title = html_lib.escape(str(short_title))
    ver = html_lib.escape(str(ver))
    date = html_lib.escape(str(date))

    body = "\n".join(text.split("\n")[body_start_idx:]) if body_start_idx else text
    body = _expand_admonitions(body)
    references_idx = _references_tab_index(body)
    md = _md_renderer()
    banners_html = _render_frontmatter_banners(md, fm.get("banners"))
    index = _index_document(body, banners_html)
    tabs = index.tabs
    tab_ids = index.tab_ids
    tab_container_ids = index.container_ids
    banners_html = sanitize_html(
        banners_html, tab_container_ids, index.links, embed_image=embed_image
    )

    # Localization: framework section headings display in the document's
    # language (`language.code`) while their slugs/ids stay English so
    # cross-links never break. `section_labels` frontmatter overrides/extends
    # the built-in table. English (or unset) is a no-op.
    lang_code = _resolve_lang_code(
        {"language": fm.get("language") or {"code": "en", "label": "English"}}
    )
    raw_overrides = fm.get("section_labels")
    section_overrides = raw_overrides if isinstance(raw_overrides, dict) else None

    # ── tab bar ────────────────────────────────────────────────────────────
    # Tab IDs are derived from the raw label (data-tab attribute must be a
    # plain slug); button text is rendered through markdown-it so inline
    # markup like *italics* works and HTML special chars get escaped.
    rendered_labels: list[str] = []
    tab_btns: list[str] = []
    for i, (label, _) in enumerate(tabs):
        # Slug/id from the ENGLISH label (load-bearing for cross-links);
        # displayed text localized.
        tid = tab_ids[i]
        # Tab label is agent-authored (an H2) rendered with html=True, then
        # reused in the tab button, the <h1>, the footer and the sidebar nav —
        # sanitize once so a label like `<img onerror=…>` can't inject anywhere.
        rendered_label = sanitize_html(
            md.renderInline(localized_label(label, lang_code, section_overrides)),
            tab_container_ids,
            index.links,
            embed_image=embed_image,
            strip_ids=True,  # the label appears four times; its ids link to the tab header
        )
        rendered_labels.append(rendered_label)
        active = " active" if i == 0 else ""
        tab_btns.append(
            f'<button class="tab-btn{active}" data-tab="{tid}">{rendered_label}</button>'
        )

    tab_bar = (
        '<div id="tab-bar">\n'
        '<button id="menu-toggle" aria-label="Menu">☰</button>\n'
        '<div id="tab-scroll-wrap"><div id="tab-scroll">\n'
        + "\n".join(tab_btns)
        + "\n</div></div>\n"
        + '<button id="theme-toggle" aria-label="Toggle theme" title="Toggle theme">☾</button>'
        + "</div>\n"
    )

    # ── parse pass: localize and number each tab's H3/H4, and collect every
    # table's cells globally so layouts can group similar tables across the
    # whole document ──────────────────────────────────────────────────────
    parsed: list[tuple[list[Any], list[dict[str, Any]], int, int]] = []
    all_tables: list[list[list[str]]] = []
    for i, tokens in enumerate(index.tokens):
        tab_num = str(i + 1)
        _mark_references_list(tokens, initial_armed=(i == references_idx))
        _localize_headings(tokens, lang_code, section_overrides)
        nav_entries = _process_headings(tokens, tab_num)
        tab_tables = _extract_table_cells(tokens)
        layout_start = len(all_tables)
        all_tables.extend(tab_tables)
        parsed.append((tokens, nav_entries, layout_start, len(all_tables)))

    global_layouts = compute_layouts(all_tables)

    # ── render pass: emit per-tab content + sidebar nav ────────────────────
    nav_html_parts: list[str] = []
    tab_contents: list[str] = []

    for i, ((label, _tab_md), tid, rendered_label, (tokens, nav_entries, lo, hi)) in enumerate(
        zip(tabs, tab_ids, rendered_labels, parsed, strict=True)
    ):
        is_active = i == 0
        active_cls = " active" if is_active else ""
        tab_num = str(i + 1)
        tab_hdr_id = f"tab-hdr-{tid}"

        env: dict[str, Any] = {
            "_rb_layouts": global_layouts[lo:hi],
            "_rb_table_idx": 0,
        }
        # Agent-authored body: markdown-it passed raw HTML through (html=True);
        # neutralize active content (script / on*= / javascript: / unsafe SVG)
        # while preserving the documented element catalog. The trusted chrome
        # added around `body_html` below is NOT sanitized.
        body_html = sanitize_html(
            md.renderer.render(tokens, md.options, env),
            tab_container_ids,
            index.links,
            embed_image=embed_image,
        )

        # Frontmatter `banners` render above the first tab's content only —
        # they're top-of-doc chrome, not per-tab decoration.
        banners_block = banners_html if (i == 0 and banners_html) else ""

        tab_body = (
            f'<h1 id="{tab_hdr_id}">{tab_num}. {rendered_label}</h1>\n'
            f"{banners_block}"
            f"{body_html}\n"
            f'<p style="text-align:center;color:var(--text3);font-size:12px;padding:16px 0">'
            f"{doc_title} · {rendered_label} · v{ver}</p>\n"
        )

        # sidebar nav for this tab
        nav_html = [f'<nav class="tab-nav{active_cls}" data-for="{tid}">\n']
        nav_html.append(f'<a href="#{tab_hdr_id}">{tab_num}. {rendered_label}</a>\n')
        for entry in nav_entries:
            cls = ' class="sub"' if entry["level"] == 3 else ' class="subsub"'
            num_prefix = f"{entry['num']}. " if entry["num"] else ""
            # `entry["title"]` is the raw heading source text; it lands as nav
            # link text, so escape it (the nav doesn't render Markdown anyway).
            nav_html.append(
                f'<a href="#{entry["id"]}"{cls}>{num_prefix}{html_lib.escape(entry["title"])}</a>\n'
            )
        nav_html.append("</nav>\n")
        nav_html_parts.append("".join(nav_html))

        tab_contents.append(
            f'<div id="tab-{tid}" class="tab-content{active_cls}" '
            f'data-tab-label="{html_lib.escape(label, quote=True)}">\n'
            f'<div class="content">\n{tab_body}</div></div>\n'
        )

    sidebar = (
        '<div id="sidebar">\n'
        f'<div class="sidebar-hdr">{short_title}'
        f"<span>v{ver} · {date}</span></div>\n{''.join(nav_html_parts)}</div>\n"
    )

    # ── chrome assembly ────────────────────────────────────────────────────
    # `lang_code` was resolved above (drives both heading localization and the
    # <html lang> attribute).
    rb_footer_html = _build_rb_footer_html(
        {"research_buddy_version": fm.get("research_buddy_version", "")}
    )

    body_content = (
        tab_bar
        + '<div id="layout">\n'
        + sidebar
        + '<div id="main">\n'
        + "".join(tab_contents)
        + rb_footer_html
        + "</div>\n</div>\n"
    )

    css = _load_asset("style.css", "css")
    js = _load_asset("script.js", "js")
    hljs_css = _load_asset("highlight-theme.min.css", "lib")
    hljs_js = _load_asset("highlight.min.js", "lib")

    js = re.sub(
        r"/\*TABS_INJECT\*/.*?/\*END_INJECT\*/",
        lambda _: f"/*TABS_INJECT*/{json.dumps(tab_ids)}/*END_INJECT*/",
        js,
    )

    theme_block = (
        f"\n/* ── Theme overrides ── */\n{_neutralize_style_close(theme_css)}" if theme_css else ""
    )
    theme_block += _RB_FOOTER_CSS

    return (
        _get_env()
        .get_template("base.html.j2")
        .render(
            # `lang_code` lands in `<html lang="…">`; escape for the attribute
            # context (the template runs with autoescape=False).
            lang_code=html_lib.escape(lang_code, quote=True),
            doc_title=doc_title,
            ver=ver,
            hljs_css=hljs_css,
            css=css,
            theme_block=theme_block,
            body_content=body_content,
            hljs_js=hljs_js,
            js=js,
        )
    )

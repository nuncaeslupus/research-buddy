"""Helpers shared by the v2 Markdown modules (validator, build, clean, bump, init)."""

from __future__ import annotations

import re
from typing import Any

import yaml

from research_buddy.document import Document


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, int]:
    """Parse YAML frontmatter delimited by --- on first and second lines.

    Returns (parsed_dict_or_None, end_line_index). end_line_index is the
    1-indexed line number of the closing --- (or 0 if no frontmatter).
    """
    doc = Document(text)
    end = doc.frontmatter_end
    if end is None:
        return None, 0
    try:
        parsed = yaml.safe_load("\n".join(doc.lines[1:end]))
    except (yaml.YAMLError, ValueError):  # ValueError: impossible dates
        parsed = None
    return (parsed if isinstance(parsed, dict) else None), end + 1


def slugify(text: str, fallback: str = "") -> str:
    """GitHub-flavored Markdown slug (approximate); `fallback` when it comes out empty."""
    s = text.strip().lower()
    s = re.sub(r"[^\w\s-]", "", s)
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"-+", "-", s)
    return s.strip("-") or fallback


def set_frontmatter_scalar(text: str, key: str, value: str) -> str:
    """Set a top-level frontmatter scalar to a double-quoted string value.

    Operates line-based to preserve YAML comments and surrounding formatting.
    Only mutates the first occurrence of `^{key}:` between the leading and
    closing `---` delimiters; no-op when the frontmatter or key is absent.

    `value` is escaped for YAML's double-quoted form (backslash and
    double-quote get backslash-escaped) so titles like `My "Awesome"
    Project` round-trip safely.

    Precondition: the matched line's existing value is unquoted scalar
    (e.g. `null`) — we use a naive ` #` split to detect any trailing
    comment, which would mis-fire on an existing quoted value containing
    `#`. This holds for `init`'s actual call sites (always operating on
    the fresh starter's `null` lines).
    """
    doc = Document(text)
    if doc.frontmatter_end is None:
        return text
    lines = doc.lines

    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    prefix = f"{key}:"
    for i in range(1, doc.frontmatter_end):
        line = lines[i]
        if not line.startswith(prefix):
            continue
        after_colon = line.split(":", 1)[1]
        comment = ""
        if " #" in after_colon:
            _, comment_body = after_colon.split(" #", 1)
            comment = "  # " + comment_body.lstrip()
        lines[i] = f'{key}: "{escaped}"{comment}'.rstrip()
        break

    return "\n".join(lines)

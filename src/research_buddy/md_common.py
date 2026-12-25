"""Helpers shared by the v2 Markdown modules (validator, build, clean, bump, init)."""

from __future__ import annotations

import re
from typing import Any

import yaml

FENCE_RE = re.compile(r"^(`{3,}|~{3,})")


def line_in_fence(lines: list[str]) -> list[bool]:
    """Return a list of bool: True if line is inside a fenced code block.

    Tracks fence markers by the opening character + length so nested fences
    (e.g. a ``` block inside a ```` block) are handled correctly.
    """
    in_fence: list[bool] = []
    current: str | None = None  # the opening fence string, or None
    for line in lines:
        stripped = line.lstrip()
        if current is None:
            m = FENCE_RE.match(stripped)
            if m:
                current = m.group(1)
                in_fence.append(True)
            else:
                in_fence.append(False)
        else:
            # Look for matching closer: same character class, same or longer length
            m = re.match(rf"^({re.escape(current[0])}){{{len(current)},}}\s*$", stripped)
            if m and stripped.startswith(current):
                in_fence.append(True)
                current = None
            else:
                in_fence.append(True)
    return in_fence


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, int]:
    """Parse YAML frontmatter delimited by --- on first and second lines.

    Returns (parsed_dict_or_None, end_line_index). end_line_index is the
    1-indexed line number of the closing --- (or 0 if no frontmatter).
    """
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != "---":
        return None, 0
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            block = "\n".join(lines[1:i])
            try:
                parsed = yaml.safe_load(block)
                if isinstance(parsed, dict):
                    return parsed, i + 1
                return None, i + 1
            except (yaml.YAMLError, ValueError):  # ValueError: impossible dates
                return None, i + 1
    return None, 0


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
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != "---":
        return text
    fm_end = -1
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            fm_end = i
            break
    if fm_end < 0:
        return text

    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    prefix = f"{key}:"
    for i in range(1, fm_end):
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

    out = "\n".join(lines)
    if text.endswith("\n") and not out.endswith("\n"):
        out += "\n"
    return out

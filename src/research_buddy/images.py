"""Embed a document's local images into the single-file page as data URIs.

The page's Content-Security-Policy only lets `data:` images load, so an image shows
only if it is embedded at build time. The document is agent-authored: a source may
only name an image file inside the project folder. Web images are never fetched.
"""

from __future__ import annotations

import base64
import functools
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
}
_DATA_IMAGE_RE = re.compile(
    rf"data:(?:{'|'.join(re.escape(m) for m in sorted(set(_MIME_BY_SUFFIX.values())))})[;,]",
    re.IGNORECASE,
)
LARGE_IMAGE_BYTES = 1_000_000


class ImageError(Exception):
    """An image that will not display; the message says why."""


def is_image_data_uri(src: str) -> bool:
    return bool(_DATA_IMAGE_RE.match(src))


def resolve_image(src: str, md_dir: Path, project_root: Path) -> Path:
    """The file `src` names: relative to the document, else to the project root."""
    try:
        url = urlsplit(src)
        if url.scheme or url.netloc:
            raise ImageError("only local image files are embedded; web images are blocked")
        name = unquote(url.path)
        root = project_root.resolve()
        path = (md_dir / name).resolve()
        if not path.is_file():
            path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise ImageError("the file is outside the project folder")
        if path.suffix.lower() not in _MIME_BY_SUFFIX:
            raise ImageError(f"not an image type ({', '.join(sorted(_MIME_BY_SUFFIX))})")
        if not path.is_file():
            raise ImageError("file not found")
    except (OSError, ValueError) as e:  # malformed URL, NUL byte, over-long name
        raise ImageError(f"unusable path ({e})") from e
    return path


class ImageEmbedder:
    """Maps an `<img src>` to a data URI, or leaves it alone when it can't be embedded
    (`validate` reports those). `sizes` records what was embedded, in bytes."""

    def __init__(self, md_dir: Path, project_root: Path) -> None:
        self._md_dir = md_dir
        self._root = project_root
        self.sizes: dict[Path, int] = {}
        self._encode = functools.lru_cache(maxsize=None)(self._encode_file)

    def _encode_file(self, path: Path) -> str:
        data = path.read_bytes()
        self.sizes[path] = len(data)
        mime = _MIME_BY_SUFFIX[path.suffix.lower()]
        return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"

    def __call__(self, src: str) -> str:
        if is_image_data_uri(src):
            return src
        try:
            return self._encode(resolve_image(src, self._md_dir, self._root))
        except (ImageError, OSError):
            return src

"""Cache-busting for the static frontend.

Every /static/... URL in index.html gets ?v=<hash of that file's content>.
When a deploy changes a file, its URL changes, so browsers fetch the new copy;
unchanged files keep their URL and stay cached. Because a versioned URL always
points at the same bytes, it can be cached for a year as immutable.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

LONG_CACHE = "public, max-age=31536000, immutable"
NO_CACHE = "no-cache"

# data-src covers files the page loads later from JavaScript (the PDF viewer).
_STATIC_URL = re.compile(r'((?:href|src|data-src)=")/static/([^"?#]+)(")')


def file_versions(static_dir: Path) -> dict[str, str]:
    """Map each file under static_dir (as a URL path) to a short content hash."""
    return {
        path.relative_to(static_dir).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        for path in sorted(static_dir.rglob("*"))
        if path.is_file()
    }


def render_index(html: str, versions: dict[str, str]) -> str:
    """Add ?v=<hash> to every /static/... href, src or data-src in the page."""

    def add_version(match: re.Match[str]) -> str:
        name = match.group(2)
        version = versions.get(name)
        url = f"/static/{name}?v={version}" if version else f"/static/{name}"
        return f"{match.group(1)}{url}{match.group(3)}"

    return _STATIC_URL.sub(add_version, html)


def static_cache_control(name: str, requested_version: str | None, versions: dict[str, str]) -> str:
    """Long cache only when the URL's version matches the file being served.

    An old page asking for an old version gets today's file, so that response
    must not be cached as if it were the old one.
    """
    if requested_version and requested_version == versions.get(name):
        return LONG_CACHE
    return NO_CACHE

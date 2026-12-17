"""Cache-busting: the page is always re-checked, versioned assets are cached long."""

import hashlib
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.assets import LONG_CACHE, render_index, static_cache_control
from app.main import STATIC_DIR, create_app

from .conftest import FakeEmbedder, make_settings

ASSETS = [
    "styles.css",
    "app.js",
    "citations.js",
    "highlight.js",
    "zoom.js",
    "preview.js",
    "favicon.svg",
    # Loaded later from JavaScript, via <meta data-src="…">.
    "vendor/pdfjs/pdf.min.mjs",
    "vendor/pdfjs/pdf.worker.min.mjs",
]


def content_hash(name: str) -> str:
    return hashlib.sha256((STATIC_DIR / name).read_bytes()).hexdigest()[:12]


def client() -> TestClient:
    return TestClient(create_app(make_settings(), embedder=FakeEmbedder(), chat=None))


def test_index_is_never_cached_without_revalidation():
    with client() as c:
        res = c.get("/")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-cache"


def test_every_asset_url_in_index_has_its_content_version():
    with client() as c:
        html = c.get("/").text
    for name in ASSETS:
        assert f'/static/{name}?v={content_hash(name)}"' in html
    # No /static/ URL is left without a version.
    assert re.findall(r'(?:href|src|data-src)="/static/[^"?]+"', html) == []


def test_versioned_asset_is_cached_for_a_year():
    with client() as c:
        html = c.get("/").text
        for name in ASSETS:
            url = re.search(rf'"(/static/{re.escape(name)}\?v=[0-9a-f]+)"', html).group(1)
            res = c.get(url)
            assert res.status_code == 200
            assert res.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_unversioned_or_stale_asset_is_not_cached_long():
    with client() as c:
        assert c.get("/static/styles.css").headers["cache-control"] == "no-cache"
        # An old page asking for an old version gets today's file: don't pin it.
        assert c.get("/static/styles.css?v=0123456789ab").headers["cache-control"] == "no-cache"


def test_version_changes_when_a_file_changes(tmp_path: Path):
    from app.assets import file_versions

    (tmp_path / "app.js").write_text("console.log(1)")
    before = file_versions(tmp_path)
    (tmp_path / "app.js").write_text("console.log(2)")
    after = file_versions(tmp_path)
    assert before["app.js"] != after["app.js"]

    html = '<script src="/static/app.js"></script><img src="/static/missing.png">'
    out = render_index(html, after)
    assert f'/static/app.js?v={after["app.js"]}' in out
    assert 'src="/static/missing.png"' in out  # unknown files are left alone


def test_cache_rule_helper():
    versions = {"app.js": "abc123def456"}
    assert static_cache_control("app.js", "abc123def456", versions) == LONG_CACHE
    assert static_cache_control("app.js", None, versions) == "no-cache"
    assert static_cache_control("app.js", "old", versions) == "no-cache"
    assert static_cache_control("other.js", "abc123def456", versions) == "no-cache"

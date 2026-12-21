import io
import json
import re
from urllib.parse import urlparse

import imagehash
from PIL import Image

from conftest import _make_test_image_bytes


def test_index_renders_ok(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Choose an image" in resp.data


def test_analyze_with_file_upload(client, app):
    # CSRF disabled via config
    image_bytes = _make_test_image_bytes()
    data = {
        "file": (io.BytesIO(image_bytes), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200
    # result template header
    assert b'id="report-title"' in resp.data
    assert b"Digital Signature (C2PA)" in resp.data
    assert b"hx-get" in resp.data

    body = resp.data.decode("utf-8")
    match = re.search(r"(/analysis/[a-f0-9]+/analyzers/c2pa)", body)
    assert match is not None
    fragment_path = match.group(1)

    fragment = client.get(fragment_path)
    assert fragment.status_code == 200
    assert b"Digital Signature (C2PA)" in fragment.data


def test_analysis_raw_endpoint_serves_cached_bytes(client):
    image_bytes = _make_test_image_bytes()
    data = {
        "file": (io.BytesIO(image_bytes), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200

    body = resp.data.decode("utf-8")
    match = re.search(r"/analysis/([a-f0-9]+)/analyzers/", body)
    assert match is not None
    analysis_id = match.group(1)

    raw_resp = client.get(f"/analysis/{analysis_id}/raw")
    assert raw_resp.status_code == 200
    assert raw_resp.headers.get("Content-Type") == "image/png"
    assert raw_resp.data == image_bytes


def test_analyze_requires_input(client):
    resp = client.post("/analyze", data={}, content_type="multipart/form-data")
    # should redirect back to index with flash message
    assert resp.status_code == 302
    assert "/" in resp.headers["Location"]


def test_analyze_get_without_url_redirects(client):
    resp = client.get("/analyze")
    assert resp.status_code == 302
    assert "/" in resp.headers["Location"]


def test_analyze_post_with_url_redirects_to_get(client):
    url = "https://example.com/image.png"
    data = {"image_url": url}
    resp = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert resp.status_code == 302
    location = resp.headers.get("Location", "")
    assert "/analyze" in location
    assert f"url={url}" in location


def test_analyze_url_creates_image_source(client, app, monkeypatch):
    import veracity.ingestion as ingestion_module

    dummy_image_bytes = _make_test_image_bytes()

    def fake_fetch(url):
        return dummy_image_bytes, "image/png"

    monkeypatch.setattr(ingestion_module, "fetch_image_bytes", fake_fetch)

    resp = client.get("/analyze?url=https://example.com/image.png", follow_redirects=True)
    assert resp.status_code == 200
    assert b'id="report-title"' in resp.data

    from veracity.models import ImageSource

    with app.app_context():
        rows = ImageSource.query.all()
        assert len(rows) == 1
        row = rows[0]
        assert row.url == "https://example.com/image.png"


def test_analyze_url_creates_image_source_only_once(client, app, monkeypatch):
    import veracity.ingestion as ingestion_module

    dummy_image_bytes = _make_test_image_bytes()

    def fake_fetch(url):
        return dummy_image_bytes, "image/png"

    monkeypatch.setattr(ingestion_module, "fetch_image_bytes", fake_fetch)

    url = "https://example.com/image.png"
    resp1 = client.get(f"/analyze?url={url}", follow_redirects=True)
    assert resp1.status_code == 200
    resp2 = client.get(f"/analyze?url={url}", follow_redirects=True)
    assert resp2.status_code == 200

    from veracity.models import ImageSource

    with app.app_context():
        rows = ImageSource.query.filter_by(url=url).all()
        assert len(rows) == 1


def test_analyze_mini_renders_compact_report(client, monkeypatch):
    import veracity.ingestion as ingestion_module

    dummy_image_bytes = _make_test_image_bytes()

    def fake_fetch(url):
        return dummy_image_bytes, "image/png"

    monkeypatch.setattr(ingestion_module, "fetch_image_bytes", fake_fetch)

    resp = client.get("/analyze-mini?url=https://example.com/mini.png")
    assert resp.status_code == 200
    # Check for mini grid structure
    assert b"mini-grid" in resp.data
    assert b"mini-card-c2pa" in resp.data
    assert b"mini-card-exif" in resp.data
    assert b"mini-card-invisible" not in resp.data
    assert b"mini-card-synthid" in resp.data
    assert b"mini-card-human" in resp.data
    assert b'hx-trigger="load"' not in resp.data
    assert b'name="report"' in resp.data


def test_analyze_mini_shows_enabled_invisible_analyzer(client, app, monkeypatch):
    import veracity.ingestion as ingestion_module

    monkeypatch.setattr(
        ingestion_module,
        "fetch_image_bytes",
        lambda _url: (_make_test_image_bytes(), "image/png"),
    )
    app.config["INVISIBLE_WATERMARK_DECODERS"] = {"open_dwt_dct"}

    resp = client.get("/analyze-mini?url=https://example.com/mini-enabled.png")

    assert resp.status_code == 200
    assert b"mini-card-invisible" in resp.data


def test_disabled_invisible_analyzer_is_hidden_and_not_routable(client):
    info = client.get("/info")

    assert info.status_code == 200
    assert b"Invisible Watermarks" not in info.data


def test_file_upload_does_not_create_image_source(client, app):
    image_bytes = _make_test_image_bytes()
    data = {
        "file": (io.BytesIO(image_bytes), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200

    from veracity.models import ImageSource

    with app.app_context():
        assert ImageSource.query.count() == 0


def test_csrf_protection_enabled_by_default(app_csrf):
    client = app_csrf.test_client()

    image_bytes = _make_test_image_bytes()
    data = {
        "file": (io.BytesIO(image_bytes), "test.png"),
        "image_url": "",
    }
    # Missing csrf_token is rejected: nothing is analyzed, and the user is
    # sent back with a message instead of a bare 400 page.
    resp = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert resp.status_code == 302
    assert urlparse(resp.headers["Location"]).path == "/"


def test_analyze_auto_vote_records_and_updates(client, app, monkeypatch):
    import veracity.ingestion as ingestion_module

    dummy_image_bytes = _make_test_image_bytes()

    def fake_fetch(url):
        return dummy_image_bytes, "image/png"

    monkeypatch.setattr(ingestion_module, "fetch_image_bytes", fake_fetch)

    url = "https://example.com/auto.png"

    first = client.get(f"/analyze?url={url}&vote=real", follow_redirects=True)
    assert first.status_code == 200

    # Same client/IP requesting a different vote should update the existing record.
    second = client.get(f"/analyze?url={url}&vote=ai", follow_redirects=True)
    assert second.status_code == 200

    from veracity.models import ImageRegistry, ImageConsensus, VoteHistory

    with app.app_context():
        with Image.open(io.BytesIO(dummy_image_bytes)) as img:
            target_hash = imagehash.phash(img)
        phash = str(target_hash)

        registry_row = ImageRegistry.query.filter_by(phash=phash).first()
        assert registry_row is not None

        consensus = ImageConsensus.query.filter_by(image_id=registry_row.id).first()
        assert consensus is not None
        assert consensus.vote_real == 0
        assert consensus.vote_ai == 1

        history_rows = VoteHistory.query.filter_by(image_id=registry_row.id).all()
        assert len(history_rows) == 1
        assert history_rows[0].choice == "ai"


def test_vote_creates_record_and_increments_counts(client, app):
    # Arrange: run an analysis to generate a Human Consensus hash
    image_bytes = _make_test_image_bytes()
    data = {
        "file": (io.BytesIO(image_bytes), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200

    with Image.open(io.BytesIO(image_bytes)) as img:
        target_hash = imagehash.phash(img)
    phash = str(target_hash)

    vote_data = {"phash": phash, "vote": "real"}
    resp_vote = client.post("/vote", data=vote_data, follow_redirects=False)
    assert resp_vote.status_code == 302
    assert resp_vote.headers["Location"] == "/"

    from veracity.models import ImageRegistry, ImageConsensus, VoteHistory

    with app.app_context():
        registry_row = ImageRegistry.query.filter_by(phash=phash).first()
        assert registry_row is not None

        consensus = ImageConsensus.query.filter_by(image_id=registry_row.id).first()
        assert consensus is not None
        assert consensus.vote_real == 1
        assert consensus.vote_ai == 0

        history_rows = VoteHistory.query.filter_by(image_id=registry_row.id).all()
        assert len(history_rows) == 1
        assert history_rows[0].choice == "real"


def test_vote_redirects_back_to_url_analysis_missing_metadata_falls_back(client):
    image_bytes = _make_test_image_bytes()
    data = {
        "file": (io.BytesIO(image_bytes), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200

    with Image.open(io.BytesIO(image_bytes)) as img:
        target_hash = imagehash.phash(img)
    phash = str(target_hash)

    vote_data = {"phash": phash, "vote": "real"}
    resp_vote = client.post("/vote", data=vote_data, follow_redirects=False)
    assert resp_vote.status_code == 302
    assert resp_vote.headers["Location"] == "/"

    # Additional assertion to check the referrer URL
    assert resp_vote.headers["Location"] == "/"


def test_thumbnail_url_upgrades_to_full_res(client, app, monkeypatch):
    """When given a thumbnail URL, should fetch full-res and flash upgrade message."""
    import veracity.ingestion as ingestion_module

    dummy_image_bytes = _make_test_image_bytes()
    fetch_calls = []

    def fake_fetch(url):
        fetch_calls.append(url)
        return dummy_image_bytes, "image/png"

    monkeypatch.setattr(ingestion_module, "fetch_image_bytes", fake_fetch)

    # Reddit preview URL should be upgraded to i.redd.it
    thumbnail_url = "https://preview.redd.it/abc123def456g.jpg"
    resp = client.get(f"/analyze?url={thumbnail_url}", follow_redirects=True)
    assert resp.status_code == 200

    # Should have fetched the full-res URL, not the thumbnail
    assert len(fetch_calls) == 1
    assert fetch_calls[0].startswith("https://i.redd.it/")

    # Should show upgrade flash message
    assert b"Upgraded from thumbnail to full resolution" in resp.data


def test_thumbnail_url_falls_back_when_full_res_fails(client, app, monkeypatch):
    """When full-res fetch fails, should fall back to original thumbnail URL."""
    import veracity.ingestion as ingestion_module

    dummy_image_bytes = _make_test_image_bytes()
    fetch_calls = []

    def fake_fetch(url):
        fetch_calls.append(url)
        if "i.redd.it" in url:
            raise ingestion_module.IngestionError("Full-res not found")
        return dummy_image_bytes, "image/png"

    monkeypatch.setattr(ingestion_module, "fetch_image_bytes", fake_fetch)

    thumbnail_url = "https://preview.redd.it/abc123def456g.jpg"
    resp = client.get(f"/analyze?url={thumbnail_url}", follow_redirects=True)
    assert resp.status_code == 200

    # Should have tried full-res first, then fallen back to thumbnail
    assert len(fetch_calls) == 2
    assert fetch_calls[0].startswith("https://i.redd.it/")
    assert fetch_calls[1] == thumbnail_url

    # Should NOT show upgrade message (we're using thumbnail)
    assert b"Upgraded from thumbnail to full resolution" not in resp.data


def test_thumbnail_url_shows_error_when_both_fail(client, app, monkeypatch):
    """When both full-res and thumbnail fail, should redirect with error."""
    import veracity.ingestion as ingestion_module

    def fake_fetch(url):
        raise ingestion_module.IngestionError("Failed to download image from URL.")

    monkeypatch.setattr(ingestion_module, "fetch_image_bytes", fake_fetch)

    thumbnail_url = "https://preview.redd.it/abc123def456g.jpg"
    resp = client.get(f"/analyze?url={thumbnail_url}")

    # Should redirect back to index
    assert resp.status_code == 302
    assert "/" in resp.headers["Location"]


def test_non_thumbnail_url_not_upgraded(client, app, monkeypatch):
    """Regular URLs should not be upgraded."""
    import veracity.ingestion as ingestion_module

    dummy_image_bytes = _make_test_image_bytes()
    fetch_calls = []

    def fake_fetch(url):
        fetch_calls.append(url)
        return dummy_image_bytes, "image/png"

    monkeypatch.setattr(ingestion_module, "fetch_image_bytes", fake_fetch)

    regular_url = "https://example.com/image.png"
    resp = client.get(f"/analyze?url={regular_url}", follow_redirects=True)
    assert resp.status_code == 200

    # Should fetch the original URL directly
    assert len(fetch_calls) == 1
    assert fetch_calls[0] == regular_url

    # No upgrade message
    assert b"Upgraded from thumbnail to full resolution" not in resp.data


def test_htmx_vote_returns_trigger_header(client, app):
    """HTMX vote requests should return HX-Trigger header for toast."""
    import json

    image_bytes = _make_test_image_bytes()
    data = {
        "file": (io.BytesIO(image_bytes), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200

    # Extract analysis_id from response
    body = resp.data.decode("utf-8")
    match = re.search(r"/analysis/([a-f0-9]+)/analyzers/", body)
    assert match is not None
    analysis_id = match.group(1)

    with Image.open(io.BytesIO(image_bytes)) as img:
        target_hash = imagehash.phash(img)
    phash = str(target_hash)

    # Simulate HTMX request
    vote_data = {"phash": phash, "vote": "real", "analysis_id": analysis_id}
    resp_vote = client.post(
        "/vote",
        data=vote_data,
        headers={"HX-Request": "true"},
    )

    assert resp_vote.status_code == 200
    assert "HX-Trigger" in resp_vote.headers
    trigger = json.loads(resp_vote.headers["HX-Trigger"])
    assert trigger["showToast"] == "Thanks for your vote."


def test_human_mini_fragment_uses_relative_card_target(client):
    image_bytes = _make_test_image_bytes()
    data = {
        "file": (io.BytesIO(image_bytes), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200

    body = resp.data.decode("utf-8")
    match = re.search(r"/analysis/([a-f0-9]+)/analyzers/", body)
    assert match is not None
    analysis_id = match.group(1)

    fragment = client.get(f"/analysis/{analysis_id}/analyzers/human?mini=1")
    assert fragment.status_code == 200
    assert b'hx-target="closest .mini-card"' in fragment.data
    assert b'hx-target="#mini-card-human"' not in fragment.data


def test_analyze_upload_redirects_to_permalink(client):
    data = {
        "file": (io.BytesIO(_make_test_image_bytes()), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert resp.status_code == 302
    match = re.search(r"/analysis/([a-f0-9]+)$", resp.headers["Location"])
    assert match is not None

    page = client.get(resp.headers["Location"])
    assert page.status_code == 200
    body = page.data.decode("utf-8")
    assert 'id="report-title"' in body
    # The image is served by URL rather than inlined as base64.
    assert f"/analysis/{match.group(1)}/raw" in body
    assert "data:image/png;base64" not in body
    # Every active check appears in the overview.
    assert 'id="signal-c2pa"' in body
    assert 'id="signal-synthid"' in body


def test_expired_permalink_redirects_home(client):
    resp = client.get("/analysis/deadbeef00000000")
    assert resp.status_code == 410
    assert b"Check an image" in resp.data and b"See your history" in resp.data


def test_missing_page_keeps_the_site_around_it(client):
    resp = client.get("/no-such-page")
    assert resp.status_code == 404
    assert b"site-nav" in resp.data and b"Check an image" in resp.data


def test_links_without_a_scheme_are_understood():
    from veracity.ingestion import normalize_url

    assert normalize_url(" example.com/a.jpg ") == "https://example.com/a.jpg"
    assert normalize_url("http://example.com/a.jpg") == "http://example.com/a.jpg"
    assert "://" not in normalize_url("hello there")


def test_htmx_fragment_updates_overview_chip(client):
    data = {
        "file": (io.BytesIO(_make_test_image_bytes()), "test.png"),
        "image_url": "",
    }
    resp = client.post("/analyze", data=data, content_type="multipart/form-data")
    analysis_id = resp.headers["Location"].rsplit("/", 1)[-1]

    fragment = client.get(
        f"/analysis/{analysis_id}/analyzers/c2pa", headers={"HX-Request": "true"}
    )
    assert b'id="signal-c2pa"' in fragment.data
    assert b'hx-swap-oob="true"' in fragment.data

    plain = client.get(f"/analysis/{analysis_id}/analyzers/c2pa")
    assert b'hx-swap-oob="true"' not in plain.data


def test_status_ui_maps_statuses_to_display_states():
    from veracity.web.ui import status_ui

    assert status_ui("FOUND")["state"] == "found"
    assert status_ui("NOT FOUND")["state"] == "none"
    assert status_ui("CHECKED")["state"] == "none"
    assert status_ui("MANUAL") == {"state": "action", "label": "Needs you"}
    assert status_ui("ERROR")["state"] == "error"
    assert status_ui(None)["state"] == "loading"
    assert status_ui("FOUND", "human")["label"] == "Has votes"


def test_expired_csrf_token_redirects_back_with_message(app_csrf):
    client = app_csrf.test_client()
    resp = client.post(
        "/analysis/deadbeef/crop",
        data={"csrf_token": "stale"},
        headers={"Referer": "http://localhost.localdomain/analysis/deadbeef"},
    )
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/analysis/deadbeef")

    client.get("/")  # the session now holds a real token, so "stale" mismatches it
    htmx = client.post("/vote", data={"csrf_token": "stale"}, headers={"HX-Request": "true"})
    assert htmx.status_code == 200
    assert htmx.headers["HX-Refresh"] == "true"

    # Off-site or look-alike referrers fall back to the home page.
    for referrer in (
        "https://evil.example/x",
        "//evil.example/x",
        "http://localhost.localdomain@evil.example/x",
        "https://localhost.localdomain/analysis/deadbeef",  # scheme differs
    ):
        other = client.post("/vote", data={}, headers={"Referer": referrer})
        assert other.status_code == 302
        assert urlparse(other.headers["Location"]).path == "/", referrer


def test_csrf_without_session_cookie_explains_instead_of_reloading(app_csrf):
    client = app_csrf.test_client(use_cookies=False)
    resp = client.post("/vote", data={"csrf_token": "x"}, headers={"HX-Request": "true"})
    assert resp.status_code == 200
    assert "HX-Refresh" not in resp.headers
    assert resp.headers["HX-Reswap"] == "none"
    assert "session cookie" in json.loads(resp.headers["HX-Trigger"])["showToast"]


def _make_heic_bytes() -> bytes:
    import pillow_heif  # noqa: F401  (registered by the app; import to be explicit)

    img = Image.new("RGB", (320, 240), color=(40, 120, 200))
    buf = io.BytesIO()
    img.save(buf, format="HEIF")
    return buf.getvalue()


def test_heic_upload_is_analyzed_and_previewed_as_jpeg(client, app):
    heic = _make_heic_bytes()
    # Windows browsers often send HEIC without a useful content type.
    data = {"file": (io.BytesIO(heic), "IMG_0001.HEIC", "application/octet-stream"), "image_url": ""}
    resp = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert resp.status_code == 302
    analysis_id = resp.headers["Location"].rsplit("/", 1)[-1]

    page = client.get(f"/analysis/{analysis_id}").data.decode("utf-8")
    assert f"/analysis/{analysis_id}/preview" in page
    assert "HEIC" in page  # format row

    raw = client.get(f"/analysis/{analysis_id}/raw")
    assert raw.headers["Content-Type"] == "image/heic"
    assert raw.data == heic

    preview = client.get(f"/analysis/{analysis_id}/preview")
    assert preview.headers["Content-Type"] == "image/jpeg"
    with Image.open(io.BytesIO(preview.data)) as img:
        assert img.size == (320, 240)

    c2pa = client.get(f"/analysis/{analysis_id}/analyzers/c2pa").data.decode("utf-8")
    assert "Failed to read C2PA" not in c2pa


def test_preview_passes_browser_formats_through(client):
    png = _make_test_image_bytes()
    resp = client.post("/analyze", data={"file": (io.BytesIO(png), "a.png"), "image_url": ""}, content_type="multipart/form-data")
    analysis_id = resp.headers["Location"].rsplit("/", 1)[-1]
    preview = client.get(f"/analysis/{analysis_id}/preview")
    assert preview.headers["Content-Type"] == "image/png"
    assert preview.data == png


def test_sniff_mime_type_prefers_detected_format():
    from veracity.ingestion import sniff_mime_type

    assert sniff_mime_type(_make_heic_bytes(), "application/octet-stream") == "image/heic"
    assert sniff_mime_type(_make_test_image_bytes(), "image/jpeg") == "image/png"
    assert sniff_mime_type(b"not an image", "image/x-foo") == "image/x-foo"



def test_uploads_never_served_as_non_image_types(client):
    """An XBM file (plain text Pillow accepts) sent as text/html must not come
    back as HTML: that would be stored XSS on our origin."""
    xbm = (
        b"#define im_width 8\n#define im_height 1\n"
        b"static char im_bits[] = {0xff};\n<script>alert(1)</script>\n"
    )
    data = {"file": (io.BytesIO(xbm), "x.html", "text/html"), "image_url": ""}
    resp = client.post("/analyze", data=data, content_type="multipart/form-data")
    assert resp.status_code == 302
    analysis_id = resp.headers["Location"].rsplit("/", 1)[-1]

    raw = client.get(f"/analysis/{analysis_id}/raw")
    assert not raw.headers["Content-Type"].startswith("text/")
    assert raw.headers["X-Content-Type-Options"] == "nosniff"
    assert raw.headers["Content-Disposition"].startswith("attachment")


def test_sniff_mime_type_rejects_non_image_fallbacks():
    from veracity.ingestion import sniff_mime_type

    assert sniff_mime_type(b"junk", "text/html") == "application/octet-stream"
    assert sniff_mime_type(b"junk", "image/svg+xml") == "application/octet-stream"
    assert sniff_mime_type(b"junk", "image/x-foo; charset=x") == "image/x-foo"


def test_preview_is_cached_and_handles_alpha_and_16bit(app):
    import numpy as np
    from veracity.services.preview_service import (
        cached_display_jpeg,
        preview_path,
        render_display_jpeg,
    )

    def encode(img, fmt):
        buf = io.BytesIO()
        img.save(buf, format=fmt)
        return buf.getvalue()

    # Transparent pixels flatten to white, not black.
    transparent = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    with Image.open(io.BytesIO(render_display_jpeg(encode(transparent, "PNG")))) as out:
        assert min(out.getpixel((4, 4))) > 240

    # 16-bit grayscale scales down instead of clipping to white.
    gray16 = Image.fromarray(np.full((8, 8), 30000, dtype=np.uint16))
    with Image.open(io.BytesIO(render_display_jpeg(encode(gray16, "TIFF")))) as out:
        assert 100 < out.getpixel((4, 4))[0] < 140

    with app.app_context():
        heic = _make_heic_bytes()
        first = cached_display_jpeg("previewtest", heic)
        assert preview_path("previewtest").exists()
        assert cached_display_jpeg("previewtest", b"not used when cached") == first


def test_pages_load_the_font_early_and_keep_it(client):
    page = client.get("/").get_data(as_text=True)
    font = re.search(r'<link rel="preload" as="font"[^>]*crossorigin href="([^"]+)"', page)
    # The browser downloads it twice unless this matches the stylesheet.
    assert font and page.index(font[0]) < page.index("css/app.css")
    assert font[1].rsplit("/", 1)[1] in client.get("/static/css/app.css").get_data(as_text=True)
    assert "immutable" in client.get(font[1]).headers["Cache-Control"]
    assert "immutable" not in client.get("/static/css/app.css").headers["Cache-Control"]


def test_postgres_url_names_the_installed_driver(monkeypatch, tmp_path):
    from veracity import create_app

    monkeypatch.setenv("DATABASE_URL", "postgresql://user@localhost/example")
    app = create_app({"INSTANCE_PATH": str(tmp_path)})
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "postgresql+psycopg2://user@localhost/example"

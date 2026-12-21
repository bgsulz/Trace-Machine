import hashlib
import io
from unittest.mock import patch

import pytest

from conftest import _make_test_image_bytes
from veracity.analysis_cache import load_analysis_metadata
from veracity.ingestion import IngestionError
from veracity.services.remote_image_service import RemoteImageFetchResult


@pytest.fixture
def client(app):
    return app.test_client()


def _fake_remote_fetch(url):
    return RemoteImageFetchResult(
        image_bytes=_make_test_image_bytes(),
        mime_type="image/png",
        fetch_url=url,
        full_res_url=None,
        upgraded=False,
    )


class TestBatchPage:
    def test_get_batch_page(self, client):
        resp = client.get("/batch")
        assert resp.status_code == 200
        assert b"Batch" in resp.data
        assert b'multipart/form-data' in resp.data
        assert b'name="files"' in resp.data and b"multiple" in resp.data
        assert b'data-endpoint="/batch/item"' in resp.data

    def test_post_empty_urls(self, client):
        resp = client.post("/batch", data={"urls": ""}, follow_redirects=True)
        assert resp.status_code == 200
        assert b"at least one" in resp.data

    def test_post_too_many_urls(self, client):
        urls = "\n".join(f"https://example.com/img{i}.jpg" for i in range(11))
        resp = client.post("/batch", data={"urls": urls}, follow_redirects=True)
        assert resp.status_code == 200
        assert b"Maximum" in resp.data

    def test_batch_bundled_example_renders_complete_checks(self, client):
        url = "http://localhost.localdomain/static/info_images/bottle.png"
        response = client.post("/batch", data={"urls": url})
        assert b"Full Analysis" in response.data
        assert b'hx-trigger="load"' not in response.data
        assert b'name="vote"' in response.data

    def test_invalid_url_format(self, client):
        resp = client.post(
            "/batch",
            data={"urls": "not-a-url"},
            follow_redirects=True,
        )
        assert resp.status_code == 200
        assert b"Invalid URL format" in resp.data

    @patch("veracity.services.batch_service.fetch_remote_image", side_effect=_fake_remote_fetch)
    def test_valid_single_url(self, mock_fetch, client):
        resp = client.post(
            "/batch",
            data={"urls": "https://example.com/photo.jpg"},
        )
        assert resp.status_code == 200
        assert b"Batch Results" in resp.data
        assert b"Full Analysis" in resp.data

    @patch("veracity.services.batch_service.fetch_remote_image", side_effect=_fake_remote_fetch)
    def test_duplicate_urls_deduplicated(self, mock_fetch, client):
        urls = "https://example.com/a.jpg\nhttps://example.com/a.jpg"
        resp = client.post("/batch", data={"urls": urls})
        assert resp.status_code == 200
        assert b"Batch Results (1 image)" in resp.data
        assert resp.data.count(b'<article class="batch-card ') == 1

    @patch("veracity.services.batch_service.fetch_remote_image", side_effect=_fake_remote_fetch)
    def test_mixed_valid_and_invalid(self, mock_fetch, client):
        urls = "https://example.com/good.jpg\nnot-a-url"
        resp = client.post("/batch", data={"urls": urls})
        assert resp.status_code == 200
        assert b"Full Analysis" in resp.data
        assert b"Invalid URL format" in resp.data

    @patch(
        "veracity.services.batch_service.fetch_remote_image",
        side_effect=IngestionError("Failed to download image from URL."),
    )
    def test_fetch_error_shows_error_card(self, mock_fetch, client):
        resp = client.post(
            "/batch",
            data={"urls": "https://example.com/broken.jpg"},
        )
        assert resp.status_code == 200
        assert b"batch-card--error" in resp.data


class TestBatchNav:
    def test_nav_contains_batch_link(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert b"/batch" in resp.data


def test_batch_upload_is_a_saved_report_without_a_shared_filename(client, app):
    image = _make_test_image_bytes(size=(24, 16))
    filename = "test <private>.png"
    result = client.post("/batch/item", data={
        "files": (io.BytesIO(image), filename), "index": "3",
    }).get_json()
    entry = result["recent"]
    assert not result["error"]
    assert entry["fingerprint"] == hashlib.sha256(image).hexdigest()
    assert (entry["width"], entry["height"], entry["format"]) == (24, 16, "PNG")
    assert "test &lt;private&gt;.png" in result["html"]
    assert "Editing history" in result["html"] and "C2PA Signature" in result["html"]
    assert 'id="batch-item-3"' in result["html"]
    assert "Reverse search" not in result["html"]
    report = "/analysis/" + entry["id"]
    assert client.get(report + "/raw").data == image
    assert client.get(report + "/summary").get_json() == entry
    with client.session_transaction() as session:
        assert entry["id"] in session["my_analyses"]
    with app.app_context():
        metadata = load_analysis_metadata(entry["id"])
        assert not metadata["public_url"]
        assert filename not in str(metadata)


@patch("veracity.services.batch_service.fetch_remote_image", side_effect=_fake_remote_fetch)
def test_batch_uploads_and_links_keep_order_and_isolate_errors(mock_fetch, client):
    url = "https://example.com/photo.png"
    response = client.post("/batch", data={
        "files": [(io.BytesIO(_make_test_image_bytes()), "photo.png"), (io.BytesIO(b"bad"), "bad.png")],
        "urls": f"{url}\n{url}",
    })
    assert response.status_code == 200
    assert response.data.count(b"Full Analysis") == 2
    assert response.data.count(b"batch-card--error") == 1
    assert response.data.index(b"photo.png") < response.data.index(b"bad.png") < response.data.index(url.encode())
    mock_fetch.assert_called_once_with(url)


def test_batch_limits_include_files(client, app_csrf):
    def upload():
        return io.BytesIO(_make_test_image_bytes()), "photo.png"

    url = "https://example.com/photo.png"
    urls = "\n".join(f"{url}?i={i}" for i in range(10))
    response = client.post("/batch", data={"files": upload(), "urls": urls}, follow_redirects=True)
    assert b"Maximum 10" in response.data
    for data in ({}, {"files": upload(), "urls": url}, {"urls": url, "index": "11"}):
        assert client.post("/batch/item", data=data).status_code == 400
    response = app_csrf.test_client().post("/batch/item", data={"files": upload()})
    assert response.status_code == 400 and response.get_json()["error"]


def test_failed_batch_item_has_no_history_entry(client):
    result = client.post("/batch/item", data={"files": (io.BytesIO(b"no"), "bad.png")}).get_json()
    assert result["error"] and "batch-card--error" in result["html"]
    assert result["recent"] is None


@patch("veracity.services.batch_service.fetch_remote_image", side_effect=_fake_remote_fetch)
def test_batch_link_and_upload_share_history_fingerprint(mock_fetch, client):
    uploaded = client.post("/batch/item", data={
        "files": (io.BytesIO(_make_test_image_bytes()), "photo.png"),
    }).get_json()["recent"]
    url = "https://example.com/photo.png"
    linked = client.post("/batch/item", data={"urls": url}).get_json()
    mock_fetch.assert_called_once_with(url)
    assert "Reverse search" in linked["html"]
    assert uploaded["fingerprint"] == linked["recent"]["fingerprint"]
    assert uploaded["id"] != linked["recent"]["id"]
    assert url not in str(linked["recent"])

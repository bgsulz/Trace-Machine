"""The interactive workflow must preserve evidence and privacy across views."""

import io
import json
import threading
from dataclasses import replace
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from conftest import _make_entropy_image_bytes, _make_test_image_bytes
from veracity.analysis_cache import load_analysis_metadata, store_analysis_payload
from veracity.analyzers import manager
from veracity.models import ImageContainment, ImageRegistry, ImageSource, ProvenanceFact
from veracity.web.findings import describe


SAMPLES = Path(__file__).parents[1] / "veracity/static/info_images"
BOX = {"crop_left": ".1", "crop_top": ".1", "crop_width": ".8", "crop_height": ".8"}


def check(client, **fields):
    response = client.post("/check", data=fields)
    assert response.status_code == 200
    assert response.mimetype == "application/x-ndjson"
    assert response.cache_control.no_store
    events = [json.loads(line) for line in response.data.splitlines()]
    assert events[0]["kind"] == "image"
    assert events[-1]["kind"] == "done"
    assert len(events) == events[0]["total"] + 2
    return events


def test_stream_emits_a_result_before_slow_plugin_finishes(client, monkeypatch):
    release = threading.Event()

    def slow(context):
        assert release.wait(timeout=10)
        return {"status": "NOT FOUND"}

    specs = [replace(manager.get_analyzer_spec("c2pa"), func=slow),
             manager.get_analyzer_spec("exif")]
    monkeypatch.setattr(manager, "ANALYZERS", specs)
    try:
        response = client.post("/check", buffered=False, data={
            "file": (io.BytesIO(_make_test_image_bytes()), "test.png"),
        })
        chunks = iter(response.response)
        assert json.loads(next(chunks))["total"] == 2
        first = json.loads(next(chunks))
        assert first["slug"] == "exif"
        assert "File information" in first["html"]
    finally:
        release.set()
    assert json.loads(next(chunks))["slug"] == "c2pa"
    assert json.loads(next(chunks))["kind"] == "done"
    response.close()


def test_stored_report_and_crops(client, app):
    data = _make_entropy_image_bytes()
    events = check(client, file=(io.BytesIO(data), "test.png"))
    done = events[-1]
    assert done["link"] == "/analysis/" + done["id"]
    assert client.get(done["link"] + "/raw").data == data
    assert "Copy report link" in done["actions"]
    assert 'aria-label="Image tools"' in done["details"]
    assert "Download image" in done["details"]
    assert "<details" not in done["details"]
    page = client.get(done["link"])
    assert b'hx-trigger="load"' not in page.data
    assert b"Editing history" in page.data
    assert b"Community opinions" in page.data
    assert b"Checks by AI providers" in page.data
    assert client.get(done["link"] + "/export.json").status_code == 200

    crop = check(client, parent=done["id"], **BOX)[-1]
    assert crop["id"] != done["id"]
    assert crop["recent"]["crop"] and not done["recent"]["crop"]
    assert "Cropped region" in crop["details"]
    with app.app_context():
        assert ImageContainment.query.count() == 1
        phash = load_analysis_metadata(crop["id"])["phash"]
    # The registry only highlights regions that carry a fact or vote.
    client.post("/vote", data={"phash": phash, "vote": "edited"})
    assert b"region-contained-1" in client.get(done["link"]).data


def test_history_tracks_exact_file_contents_across_reports(client, app):
    assert b'href="/history"' in client.get("/").data
    assert b'id="recent-list"' in client.get("/history").data
    data = _make_test_image_bytes()
    first = check(client, file=(io.BytesIO(data), "a.png"))[-1]["recent"]
    repeat = check(client, file=(io.BytesIO(data), "b.png"))[-1]["recent"]
    assert first["id"] != repeat["id"]
    assert first["fingerprint"] == repeat["fingerprint"]

    # Changing only file metadata counts as new evidence, even with identical pixels.
    info = PngInfo()
    info.add_text("Software", "Editor")
    updated = io.BytesIO()
    with Image.open(io.BytesIO(data)) as image:
        image.save(updated, "PNG", pnginfo=info)
    updated.seek(0)
    changed = check(client, file=(updated, "a.png"))[-1]["recent"]
    assert first["fingerprint"] != changed["fingerprint"]

    with app.app_context():
        legacy_id = store_analysis_payload(None, data, {"mime_type": "image/png"})
    legacy = client.get(f"/analysis/{legacy_id}/summary").get_json()
    assert legacy["fingerprint"] == first["fingerprint"]
    assert client.get("/analysis/" + "0" * 32 + "/summary").status_code == 404
    assert client.get("/analysis/bogus/summary").status_code == 404


def test_private_signed_file_skips_all_persistence(client, app):
    data = (SAMPLES / "infrared_tree.png").read_bytes()
    events = check(client, private="1", file=(io.BytesIO(data), "tree.png"))
    assert {r["slug"] for r in events[1:-1]} == {"c2pa", "exif"}
    assert "OpenAI" in next(r["html"] for r in events if r.get("slug") == "c2pa")
    assert events[0]["preview"] is None
    assert events[-1]["link"] is events[-1]["id"] is None
    assert events[-1]["recent"] is None
    assert not events[-1]["actions"].strip()
    assert "Image tools" not in events[-1]["details"]
    assert "/analysis/" not in json.dumps(events)
    cropped = check(client, private="1", file=(io.BytesIO(data), "tree.png"), **BOX)
    assert cropped[0]["preview"].startswith("data:image/png;base64,")
    assert not cropped[-1]["id"]
    with client.session_transaction() as session:
        assert not session.get("my_analyses")
    with app.app_context():
        for model in (ImageRegistry, ImageSource, ProvenanceFact, ImageContainment):
            assert model.query.count() == 0
    assert not (Path(app.instance_path) / "analysis_cache").exists()


def test_private_url_is_not_a_permalink(client, app):
    url = "http://localhost.localdomain/static/info_images/bottle.png"
    events = check(client, private="1", image_url=url)
    assert events[0]["preview"].startswith("data:image/png;base64,")
    assert url not in json.dumps(events)
    assert "ComfyUI" in next(r["html"] for r in events if r.get("slug") == "exif")
    with app.app_context():
        assert ImageRegistry.query.count() == ImageSource.query.count() == 0


def test_check_failures_and_expired_parent(client, app_csrf):
    assert client.post("/check", data={"file": (io.BytesIO(b"no"), "a.png")}).is_json
    assert client.post("/check", data={"parent": "0" * 32, **BOX}).status_code == 410
    bad = client.post("/check", data={
        "file": (io.BytesIO(_make_test_image_bytes()), "tiny.png"), **BOX,
    })
    assert bad.status_code == 400
    assert "150px" in bad.json["error"]
    missing_csrf = app_csrf.test_client().post("/check", data={"private": "1"})
    assert missing_csrf.status_code == 400
    assert "error" in missing_csrf.json


def test_sample_buttons_use_small_images(client):
    response = client.get("/examples/bottle/thumbnail")
    assert response.mimetype == "image/jpeg"
    with Image.open(io.BytesIO(response.data)) as thumb:
        assert max(thumb.size) <= 112
    assert client.get("/examples/unknown/thumbnail").status_code == 404


def test_guide_previews_link_to_original_files(client):
    guide = client.get("/info").get_data(as_text=True)
    for name in ("bottle", "infrared_tree"):
        preview = f"/examples/{name}/thumbnail?size=guide"
        assert guide.count(preview) == 1
        assert f'/static/info_images/{name}.png"' in guide
        with Image.open(io.BytesIO(client.get(preview).data)) as thumb:
            assert max(thumb.size) == 384


def test_expired_certificate_and_related_copy_are_distinct():
    row = {"slug": "c2pa", "name": "Signature", "status": "FOUND", "data": {
        "signature_status": "valid", "signer": "Example",
        "trust_assessment": {"overall_severity": "error", "durability": "expired_no_tsa"},
    }}
    finding = describe(row)
    assert "expired" in finding.explanation
    assert "failed" not in finding.explanation
    row["status"] = "SIMILAR"
    assert describe(row).state == "related"
    assert "similar image" in describe(row).message


def test_crop_does_not_inherit_original_exif(client):
    original = io.BytesIO()
    with Image.open(io.BytesIO(_make_entropy_image_bytes())) as img:
        exif = img.getexif()
        exif[305] = "Parent application"
        img.save(original, "PNG", exif=exif)
    original.seek(0)
    parent = check(client, file=(original, "parent.png"))[-1]
    child = check(client, parent=parent["id"], **BOX)[-1]
    with Image.open(io.BytesIO(client.get(child["link"] + "/raw").data)) as img:
        assert 305 not in img.getexif()

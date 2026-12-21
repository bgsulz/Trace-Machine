"""Reports quote what a file says, name the source and never give a verdict."""

import io
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from conftest import _make_entropy_image_bytes, _make_test_image_bytes
from test_workspace import check
from veracity import db
from veracity.analyzers.c2pa import _ai_use, _read_history, _run_c2pa_tool
from veracity.analyzers.context import AnalysisContext
from veracity.analyzers.exif import run_exif_metadata
from veracity.models import ImageRegistry
from veracity.web.file_details import camera_name, prompt_text, software_name, tool_claim
from veracity.web.findings import describe, record_steps, summarize

SAMPLES = Path(__file__).parents[1] / "veracity/static/info_images"
AI = "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
COMPOSITE = "http://cv.iptc.org/newscodes/digitalsourcetype/compositeWithTrainedAlgorithmicMedia"


def manifest(action, source=None, ingredients=()):
    entry = {"action": action}
    if source:
        entry["digitalSourceType"] = source
    return {"assertions": [{"label": "c2pa.actions.v2", "data": {"actions": [entry]}}],
            "ingredients": [{"relationship": rel, "active_manifest": label} for rel, label in ingredients]}


def details(**fields):
    return {"friendly_summary": [{"label": k.replace("_", " "), "value": v} for k, v in fields.items()]}


def rows(c2pa="NOT FOUND", exif="NOT FOUND", c2pa_data=None, exif_data=None, **more):
    result = {
        "c2pa": {"slug": "c2pa", "name": "C2PA", "status": c2pa, "data": c2pa_data or {}},
        "exif": {"slug": "exif", "name": "EXIF", "status": exif, "data": exif_data or {}},
    }
    result.update({slug: {"slug": slug, "name": slug, **row} for slug, row in more.items()})
    return result


def test_signed_example_reports_how_the_image_was_made():
    result = _run_c2pa_tool((SAMPLES / "infrared_tree.png").read_bytes(), allow_remote=False)
    data = result["data"]
    # The newest record only says "opened". The one before it says "created".
    assert [a["action"] for a in data["actions"]] == ["c2pa.opened"]
    assert data["ai_use"] == "made" and data["origin_signals"] == ["ai"]
    assert record_steps(data) == ["Created with AI · GPT-4o"]
    summary = summarize(rows("FOUND", c2pa_data=data))
    assert summary.headline == "This file says it was made with AI."
    assert "OpenAI" in summary.detail and "GPT-4o" in summary.detail
    assert "can't confirm who signed it" in summary.detail


@pytest.mark.parametrize("manifests, expected", [
    ({"a": manifest("c2pa.opened", None, [("parentOf", "b")]), "b": manifest("c2pa.created", AI)}, "made"),
    # An AI picture pasted into a photo makes part of it AI.
    ({"a": manifest("c2pa.created", None, [("componentOf", "b")]), "b": manifest("c2pa.created", AI)}, "part"),
    # A picture handed to a tool as a reference isn't in the result.
    ({"a": manifest("c2pa.created", None, [("inputTo", "b")]), "b": manifest("c2pa.created", AI)}, ""),
    ({"a": manifest("c2pa.edited", COMPOSITE)}, "used"),
    # Records can point at each other or at nothing.
    ({"a": manifest("c2pa.opened", None, [("parentOf", "a"), ("parentOf", "gone")])}, ""),
])
def test_history_respects_how_records_relate(manifests, expected):
    assert _ai_use(_read_history(manifests, "a")) == expected


def test_comfyui_example_names_the_tool_and_shows_the_prompt():
    result = run_exif_metadata(AnalysisContext((SAMPLES / "bottle.png").read_bytes(), "", "", None, []))
    assert prompt_text(result["data"]["findings"]).startswith("a bottle with")
    row = rows(exif="FOUND", exif_data=result["data"])
    assert "an app for making images with AI" in describe(row["exif"]).message
    assert "ComfyUI, an AI image tool" in summarize(row).headline


def test_camera_details_come_before_software():
    data = details(Software="Adobe Photoshop 25.0", Camera_make="Canon", Camera_model="Canon EOS R6",
                   Date_taken="2026:11:03 14:22:10")
    finding = describe(rows(exif_data=data)["exif"])
    assert finding.state == "found" and finding.label != "None found"
    assert finding.message.startswith("Camera: Canon EOS R6.")
    summary = summarize(rows(exif_data=data))
    assert summary.headline == "This file names a camera: Canon EOS R6."
    assert "Nov 3, 2026" in summary.detail and "Photoshop" in summary.detail


@pytest.mark.parametrize("make, model, expected", [
    ("SONY", "ILCE-7M4", "Sony ILCE-7M4"), ("Apple", "iPhone 15 Pro", "Apple iPhone 15 Pro"),
    ("NIKON CORPORATION", "NIKON D850", "NIKON D850"), ("Canon", "", "Canon"),
])
def test_camera_names(make, model, expected):
    assert camera_name(details(Camera_make=make, Camera_model=model)) == expected


@pytest.mark.parametrize("value, expected", [
    ("17.1", ""), ("S918BXXU3BWK5", ""), ("Firmware Version 1.1", ""),
    ("GIMP 2.10", "GIMP 2.10"), ("paint.net 5.0", "paint.net 5.0"),
])
def test_phone_firmware_is_not_an_editing_app(value, expected):
    assert software_name(details(Software=value)) == expected


def test_weak_hints_never_claim_the_image_is_ai():
    use, _, _ = tool_claim({"tool": "HuggingFace job marker", "full_text": "123"})
    assert use == ""
    data = {"findings": [{"tool": "HuggingFace job marker", "full_text": "123", "metadata": {}}]}
    assert "possible link" in summarize(rows(exif="FOUND", exif_data=data)).headline


def test_nothing_found_is_not_a_verdict():
    summary = summarize(rows())
    assert not summary.clue
    assert "doesn't tell you whether the picture is real" in summary.detail
    failed = summarize(rows("ERROR"))
    assert "didn't finish" in failed.headline and not failed.clue


def test_failed_signature_leads_with_the_problem():
    data = {"signer": "OpenAI", "signature_status": "invalid", "ai_use": "made"}
    summary = summarize(rows("FOUND", c2pa_data=data))
    assert "couldn't verify" in summary.headline
    assert "made with AI" not in summary.headline


def test_votes_never_reach_the_summary():
    votes = {"status": "FOUND", "data": {"totals": {"total_votes": 90, "vote_ai": 90}}}
    assert summarize(rows(human=votes)) == summarize(rows())


def test_resized_copy_of_a_signed_image_points_to_the_record(client):
    original = (SAMPLES / "infrared_tree.png").read_bytes()
    check(client, file=(io.BytesIO(original), "tree.png"))
    copy = io.BytesIO()
    with Image.open(io.BytesIO(original)) as image:
        image.convert("RGB").resize((700, 700)).save(copy, "JPEG", quality=80)
    copy.seek(0)
    events = check(client, file=(copy, "copy.jpg"))
    row = next(e["html"] for e in events if e.get("slug") == "c2pa")
    assert "a matching copy has one" in row and "OpenAI" in row
    assert "Matching copy" in events[-1]["matches"]


def test_unmarked_image_seen_before_is_reported(client, app):
    def matches(data):
        return check(client, file=(io.BytesIO(data), "a.png"))[-1]["matches"]

    def age_registry():
        with app.app_context():
            ImageRegistry.query.update({"created_at": datetime(2026, 1, 5)})
            db.session.commit()

    data = _make_entropy_image_bytes()
    # A second look on the same day is most likely the same person.
    assert "first checked here" not in matches(data) + matches(data)
    age_registry()
    assert "first checked here on Jan 5, 2026" in matches(data)
    # Blank images share a hash, so "seen before" would mean nothing.
    blank = _make_test_image_bytes()
    matches(blank)
    age_registry()
    assert "first checked here" not in matches(blank)

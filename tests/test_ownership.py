"""Only the browser that checked an image can delete it."""
import io

import pytest

from conftest import _make_test_image_bytes
from test_workspace import check
from veracity.analysis_cache import load_analysis_metadata


@pytest.fixture
def saved(client):
    done = check(client, file=(io.BytesIO(_make_test_image_bytes()), "a.png"))[-1]
    return done["recent"]


def test_the_key_never_appears_in_a_report(client, saved, app):
    page = app.test_client().get("/analysis/" + saved["id"]).get_data(as_text=True)
    assert saved["key"] not in page
    assert "key" not in app.test_client().get(f"/analysis/{saved['id']}/summary").get_json()


def test_a_link_alone_cannot_delete(app, saved):
    stranger = app.test_client()
    path = f"/analysis/{saved['id']}/delete"
    for data in ({}, {"key": "guess"}, {"key": "\u00e9"}):
        assert stranger.post(path, data=data).status_code == 403
    with app.app_context():
        assert load_analysis_metadata(saved["id"]) is not None


def test_the_key_deletes_the_image_and_report(app, saved):
    browser = app.test_client()
    path = "/analysis/" + saved["id"]
    assert browser.post(path + "/delete", data={"key": saved["key"]}).get_json() == {"deleted": True}
    assert browser.get(path).status_code == 410
    assert browser.get(path + "/raw").status_code != 200
    # Deleting twice is harmless, so a retry after a lost response succeeds.
    assert browser.post(path + "/delete", data={"key": saved["key"]}).status_code == 200


def test_deleting_needs_a_csrf_token(app_csrf):
    # A redirect would look like success to the browser.
    response = app_csrf.test_client().post("/analysis/" + "a" * 32 + "/delete")
    assert response.status_code == 400 and response.get_json()["error"]

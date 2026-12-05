import io
import zipfile

import pytest
from app.storage import get_storage

from tests.conftest import FIXTURES, MUSICXML, create_project, make_midi, make_wav, upload


def test_project_crud_and_search(client, auth):
    p = create_project(client, auth, "Moonlight Pop")
    create_project(client, auth, "Other")
    assert p["progress"] == {
        "has_source": False,
        "has_ensemble": False,
        "has_settings": False,
        "latest_job_status": None,
        "has_analysis": False,
        "latest_analysis_status": None,
    }
    r = client.get("/api/v1/projects?q=moon", headers=auth)
    assert r.json()["total"] == 1 and r.json()["items"][0]["title"] == "Moonlight Pop"
    assert client.get("/api/v1/projects", headers=auth).json()["total"] == 2
    r = client.patch(f"/api/v1/projects/{p['id']}", json={"description": "for quartet"}, headers=auth)
    assert r.json()["description"] == "for quartet"
    assert client.post("/api/v1/projects", json={"title": "   "}, headers=auth).status_code == 422
    assert client.delete(f"/api/v1/projects/{p['id']}", headers=auth).status_code == 204
    assert client.get(f"/api/v1/projects/{p['id']}", headers=auth).status_code == 404


def test_projects_are_isolated_between_users(client, auth, other_auth):
    p = create_project(client, auth)
    a = upload(client, auth, p["id"]).json()
    for url in (
        f"/api/v1/projects/{p['id']}",
        f"/api/v1/assets/{a['id']}",
        f"/api/v1/assets/{a['id']}/download",
        f"/api/v1/projects/{p['id']}/ensemble",
    ):
        assert client.get(url, headers=other_auth).status_code == 404, url
    assert client.delete(f"/api/v1/projects/{p['id']}", headers=other_auth).status_code == 404
    assert upload(client, other_auth, p["id"]).status_code == 404
    assert client.get("/api/v1/projects", headers=other_auth).json()["total"] == 0


@pytest.mark.parametrize(
    ("name", "data", "kind", "fmt"),
    [
        ("song.wav", make_wav(2.0), "audio", "wav"),
        ("song.mp3", (FIXTURES / "tone.mp3").read_bytes(), "audio", "mp3"),
        ("song.flac", (FIXTURES / "tone.flac").read_bytes(), "audio", "flac"),
        ("score.mid", make_midi(), "midi", "midi"),
        ("score.musicxml", MUSICXML, "musicxml", "musicxml"),
    ],
)
def test_upload_valid_formats(client, auth, name, data, kind, fmt):
    p = create_project(client, auth)
    r = upload(client, auth, p["id"], name, data)
    assert r.status_code == 201, r.text
    a = r.json()
    assert (a["kind"], a["format"], a["status"]) == (kind, fmt, "ready")
    assert a["size_bytes"] == len(data)
    if kind == "audio":
        assert a["duration_s"] == pytest.approx(2.0, abs=0.25)  # mp3 encoder padding
    d = client.get(f"/api/v1/assets/{a['id']}/download", headers=auth)
    assert d.status_code == 200 and d.content == data
    assert client.get(f"/api/v1/projects/{p['id']}", headers=auth).json()["progress"]["has_source"]


def test_upload_mxl(client, auth):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "META-INF/container.xml", '<container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>'
        )
        z.writestr("score.xml", MUSICXML)
    p = create_project(client, auth)
    r = upload(client, auth, p["id"], "score.mxl", buf.getvalue())
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("evil.mp3", b"MZ\x90\x00" + b"\x00" * 200, "UNSUPPORTED_FORMAT"),  # executable disguised as mp3
        ("song.wav", (FIXTURES / "tone.flac").read_bytes(), "UNSUPPORTED_FORMAT"),  # content/extension mismatch
        ("song.exe", b"MZ", "UNSUPPORTED_FORMAT"),
        ("empty.wav", b"", "CORRUPT_FILE"),
        ("short.wav", make_wav(0.3), "DURATION_TOO_SHORT"),
        ("broken.mid", b"MThd\x00\x00\x00\x06garbage", "CORRUPT_FILE"),
        ("doc.xml", b"<?xml version='1.0'?><html/>", "CORRUPT_FILE"),
        (
            "xxe.musicxml",
            b'<?xml version="1.0"?><!DOCTYPE s [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
            b"<score-partwise>&x;</score-partwise>",
            "CORRUPT_FILE",
        ),
        (
            "bomb.musicxml",
            b'<?xml version="1.0"?><!DOCTYPE s [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>'
            b"<score-partwise>&b;</score-partwise>",
            "CORRUPT_FILE",
        ),
    ],
)
def test_upload_rejections(client, auth, name, data, code):
    p = create_project(client, auth)
    r = upload(client, auth, p["id"], name, data)
    assert r.status_code in (413, 422), r.text
    assert r.json()["code"] == code


def test_upload_requires_rights_attestation(client, auth):
    p = create_project(client, auth)
    r = upload(client, auth, p["id"], rights=False)
    assert r.status_code == 422 and r.json()["code"] == "RIGHTS_NOT_ATTESTED"


def test_upload_size_and_duration_limits(client, auth, settings):
    p = create_project(client, auth)
    settings.max_upload_mb = 0  # any non-empty file exceeds
    r = upload(client, auth, p["id"])
    assert r.status_code == 413 and r.json()["code"] == "FILE_TOO_LARGE"
    settings.max_upload_mb = 50
    settings.max_duration_s = 1
    r = upload(client, auth, p["id"], data=make_wav(2.0))
    assert r.status_code == 413 and r.json()["code"] == "DURATION_TOO_LONG"


def test_storage_is_removed_with_project(client, auth):
    p = create_project(client, auth)
    upload(client, auth, p["id"])
    root = get_storage().path(f"projects/{p['id']}")
    assert root.is_dir()
    client.delete(f"/api/v1/projects/{p['id']}", headers=auth)
    assert not root.exists()


def test_storage_rejects_path_traversal():
    from app.storage import StorageError

    with pytest.raises(StorageError):
        get_storage().path("../../etc/passwd")
    with pytest.raises(StorageError):
        get_storage().path("projects/../../x")

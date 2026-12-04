import uuid

import pytest
from app.db import get_sessionmaker
from app.models import Job

from tests.conftest import create_project, upload

ENSEMBLE = [
    {"instrument_id": "violin", "label": "Violin I", "role": "melody"},
    {"instrument_id": "viola"},
    {"instrument_id": "cello"},
    {"instrument_id": "flute", "role": "countermelody"},
    {"instrument_id": "piano"},
]


def setup_project(client, auth, with_source=True, with_ensemble=True):
    p = create_project(client, auth)
    if with_source:
        assert upload(client, auth, p["id"]).status_code == 201
    members = []
    if with_ensemble:
        members = client.put(f"/api/v1/projects/{p['id']}/ensemble", json={"members": ENSEMBLE}, headers=auth).json()[
            "members"
        ]
    return p, members


def create_arrangement(client, auth, pid, settings=None):
    body = {"name": "Quartet v1", "settings": settings or {}}
    return client.post(f"/api/v1/projects/{pid}/arrangements", json=body, headers=auth)


def test_arrangement_defaults_and_update(client, auth):
    p, members = setup_project(client, auth)
    r = create_arrangement(client, auth, p["id"])
    assert r.status_code == 201, r.text
    s = r.json()["settings"]
    assert s["mode"] == "rearrangement" and s["fidelity"] == 70 and s["key"]["preserve"] is True
    new = {
        "mode": "preservation",
        "style": "pop_ballad",
        "difficulty": "beginner",
        "fidelity": 100,
        "key": {"preserve": False, "target": "D major"},
        "tempo": {"preserve": False, "target_bpm": 96},
        "constraints": [
            {"type": "role_lock", "member_id": members[0]["id"], "role": "melody"},
            {"type": "rest", "member_id": members[3]["id"], "measures": [1, 8]},
            {"type": "technique_forbid", "member_id": members[2]["id"], "technique": "pizzicato"},
        ],
        "seed": 42,
    }
    r = client.put(f"/api/v1/arrangements/{r.json()['id']}", json={"name": "v2", "settings": new}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["key"]["target"] == "D major"
    assert len(r.json()["settings"]["constraints"]) == 3
    assert client.get(f"/api/v1/projects/{p['id']}", headers=auth).json()["progress"]["has_settings"]


@pytest.mark.parametrize(
    "settings",
    [
        {"fidelity": 101},
        {"mode": "magic"},
        {"key": {"preserve": False, "target": "H major"}},
        {"tempo": {"preserve": False, "target_bpm": 10}},
        {"use_llm": True},  # D-006: no LLM options accepted
        {"constraints": [{"type": "rest", "member_id": str(uuid.uuid4()), "measures": [5, 2]}]},
    ],
)
def test_arrangement_settings_validation(client, auth, settings):
    p, _ = setup_project(client, auth)
    assert create_arrangement(client, auth, p["id"], settings).status_code == 422


def test_constraint_must_reference_ensemble_member(client, auth):
    p, _ = setup_project(client, auth)
    r = create_arrangement(
        client,
        auth,
        p["id"],
        {"constraints": [{"type": "role_lock", "member_id": str(uuid.uuid4()), "role": "melody"}]},
    )
    assert r.status_code == 422 and r.json()["code"] == "INVALID_CONSTRAINT"


def test_run_preconditions(client, auth):
    p, _ = setup_project(client, auth, with_source=False)
    a = create_arrangement(client, auth, p["id"]).json()
    r = client.post(f"/api/v1/arrangements/{a['id']}/run", headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "NO_SOURCE"
    p2, _ = setup_project(client, auth, with_ensemble=False)
    a2 = create_arrangement(client, auth, p2["id"]).json()
    r = client.post(f"/api/v1/arrangements/{a2['id']}/run", headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "NO_ENSEMBLE"


def test_run_mock_pipeline_end_to_end(client, auth, other_auth):
    p, _ = setup_project(client, auth)
    a = create_arrangement(client, auth, p["id"]).json()
    r = client.post(f"/api/v1/arrangements/{a['id']}/run", headers=auth)
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    assert r.json()["execution_mode"] == "mock"

    job = client.get(f"/api/v1/jobs/{job_id}", headers=auth).json()  # eager: already finished
    assert job["status"] == "succeeded" and job["progress"] == 100
    assert [s["status"] for s in job["steps"]] == ["succeeded"] * 8
    assert all(s["execution_mode"] == "mock" for s in job["steps"])
    assert job["result"]["is_test_data"] is True and job["result"]["execution_mode"] == "mock"
    assert {x["kind"] for x in job["artifacts"]} == {"musicxml", "midi", "analysis_json"}
    assert all(x["execution_mode"] == "mock" for x in job["artifacts"])

    xml = next(x for x in job["artifacts"] if x["kind"] == "musicxml")
    d = client.get(f"/api/v1/artifacts/{xml['id']}/download", headers=auth)
    assert d.status_code == 200 and b"[MOCK]" in d.content and d.headers["x-execution-mode"] == "mock"
    assert client.get(f"/api/v1/artifacts/{xml['id']}/download", headers=other_auth).status_code == 404
    assert client.get(f"/api/v1/jobs/{job_id}", headers=other_auth).status_code == 404

    proj = client.get(f"/api/v1/projects/{p['id']}", headers=auth).json()
    assert proj["latest_job"]["id"] == job_id and proj["progress"]["latest_job_status"] == "succeeded"
    assert client.post(f"/api/v1/jobs/{job_id}/cancel", headers=auth).status_code == 409

    events = client.get(f"/api/v1/jobs/{job_id}/events", headers=auth)
    assert events.status_code == 200 and "event: done" in events.text


def test_mock_pipeline_refused_in_production(client, auth, settings):
    p, _ = setup_project(client, auth)
    a = create_arrangement(client, auth, p["id"]).json()
    settings.app_env = "production"
    r = client.post(f"/api/v1/arrangements/{a['id']}/run", headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "MOCK_NOT_ALLOWED"


def test_one_active_job_per_user_and_cancel(client, auth, monkeypatch):
    from app.worker import tasks

    monkeypatch.setattr(tasks.run_pipeline_job, "apply_async", lambda **kw: type("R", (), {"id": "x"})())
    p, _ = setup_project(client, auth)
    a = create_arrangement(client, auth, p["id"]).json()
    first = client.post(f"/api/v1/arrangements/{a['id']}/run", headers=auth)
    assert first.status_code == 202 and first.json()["status"] == "queued"
    r = client.post(f"/api/v1/arrangements/{a['id']}/run", headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "JOB_ACTIVE"
    assert client.delete(f"/api/v1/projects/{p['id']}", headers=auth).status_code == 409

    c = client.post(f"/api/v1/jobs/{first.json()['id']}/cancel", headers=auth)
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    # a worker picking up the cancelled job must not run it
    tasks.execute_job(first.json()["id"])
    assert client.get(f"/api/v1/jobs/{first.json()['id']}", headers=auth).json()["status"] == "cancelled"


def test_queue_unavailable_marks_job_failed(client, auth, monkeypatch):
    from app.worker import tasks

    def boom(**kw):
        raise ConnectionError("redis down")

    monkeypatch.setattr(tasks.run_pipeline_job, "apply_async", boom)
    p, _ = setup_project(client, auth)
    a = create_arrangement(client, auth, p["id"]).json()
    r = client.post(f"/api/v1/arrangements/{a['id']}/run", headers=auth)
    assert r.status_code == 503 and r.json()["code"] == "QUEUE_UNAVAILABLE"
    with get_sessionmaker()() as db:
        assert db.query(Job).one().status == "failed"


def test_pipeline_error_is_reported_without_internals(client, auth, monkeypatch):
    from orchestrator_core.pipeline import mock

    def explode(*a, **kw):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(mock, "build_mock_score", explode)
    p, _ = setup_project(client, auth)
    a = create_arrangement(client, auth, p["id"]).json()
    job_id = client.post(f"/api/v1/arrangements/{a['id']}/run", headers=auth).json()["id"]
    job = client.get(f"/api/v1/jobs/{job_id}", headers=auth).json()
    assert job["status"] == "failed" and job["error_code"] == "PIPELINE_ERROR"
    assert "secret" not in job["error_message"]
    statuses = [s["status"] for s in job["steps"]]
    assert "failed" in statuses and statuses[-1] == "skipped"

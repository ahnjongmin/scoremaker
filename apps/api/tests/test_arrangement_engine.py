"""Phase 3: the production arrangement path (analysis IR -> rules-based arrangement engine). Celery runs eagerly."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from orchestrator_core.arrange.fixtures import demo_song_ir
from orchestrator_core.audio.analyze import STEPS, AnalysisOutput, OutputFile

from tests.conftest import create_project, upload

ENSEMBLE = [
    {"instrument_id": "flute", "label": "Flute"},
    {"instrument_id": "violin", "label": "Violin"},
    {"instrument_id": "cello", "label": "Cello"},
    {"instrument_id": "piano", "label": "Piano"},
]


def _fake_analyze(path: Path, workdir: Path, *, options, reporter, asset_id=None):  # noqa: ANN001
    workdir.mkdir(parents=True, exist_ok=True)
    for key, _ in STEPS:
        reporter.step_started(key)
        reporter.step_finished(key, {"execution_mode": "production", "fake": True})
    doc = demo_song_ir()  # deterministic TEST DATA standing in for the Phase 2 analysis of the upload
    (workdir / "analysis.ir.json").write_text(doc.model_dump_json(by_alias=True))
    files = [OutputFile("ir", "analysis.ir.json", workdir / "analysis.ir.json", "application/json")]
    return AnalysisOutput(
        ir=doc, summary={"is_test_data": False, "errors": []}, files=files, transcriptions=[], errors=[]
    )


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr("app.worker.tasks._analyze", _fake_analyze)


def _project(client, auth, analysed=True):
    pid = create_project(client, auth)["id"]
    assert upload(client, auth, pid).status_code == 201
    members = client.put(f"/api/v1/projects/{pid}/ensemble", json={"members": ENSEMBLE}, headers=auth).json()["members"]
    if analysed:
        assert client.post(f"/api/v1/projects/{pid}/analyses", json={}, headers=auth).status_code == 202
    return pid, members


def _run(client, auth, pid, settings):
    a = client.post(f"/api/v1/projects/{pid}/arrangements", json={"name": "v1", "settings": settings}, headers=auth)
    assert a.status_code == 201, a.text
    r = client.post(f"/api/v1/arrangements/{a.json()['id']}/run", headers=auth)
    assert r.status_code == 202, r.text
    return a.json()["id"], client.get(f"/api/v1/jobs/{r.json()['id']}", headers=auth).json()


def test_production_arrangement_from_analysis(client, auth, fake):
    pid, members = _project(client, auth)
    st = {
        "mode": "preservation",
        "constraints": [{"type": "role_lock", "member_id": members[1]["id"], "role": "melody"}],
    }
    _, job = _run(client, auth, pid, st)
    assert job["status"] == "succeeded", job
    assert job["pipeline_name"] == "arrangement-pipeline" and job["execution_mode"] == "production"
    res = job["result"]
    assert res["is_test_data"] is False and res["quality_verified_by_listening"] is False
    arr = res["arrangement"]
    assert arr["plan_source"] == "rules"  # D-006: no LLM planning
    assert res["fidelity"]["melody_pitch_preservation"] == 1.0
    assert res["compliance"]["unresolved_errors"] == 0 and res["compliance"]["role_locks_honoured"] == "1/1"
    assert res["objective"]["candidates"] and res["validation"]
    kinds = {a["kind"]: a for a in job["artifacts"]}
    assert set(kinds) == {"musicxml", "midi", "ir", "analysis_json"}

    ir = json.loads(client.get(f"/api/v1/artifacts/{kinds['ir']['id']}/download", headers=auth).content)
    assert ir["stage"] == "arranged" and ir["arrangement"]["plan_source"] == "rules"
    assert [p["member_id"] for p in ir["parts"]] == [m["id"] for m in members]
    rep = json.loads(client.get(f"/api/v1/artifacts/{kinds['analysis_json']['id']}/download", headers=auth).content)
    assert rep["changes"] and rep["notes_view"]["original"]["melody"] and rep["notes_view"]["arranged"]
    assert rep["arrangement"]["plan"]["sections"]
    xml = client.get(f"/api/v1/artifacts/{kinds['musicxml']['id']}/download", headers=auth)
    assert xml.status_code == 200 and b"<score-partwise" in xml.content


def test_no_analysis_without_mock(client, auth, settings, fake):
    settings.pipeline_profile = "none"
    pid, _ = _project(client, auth, analysed=False)
    a = client.post(f"/api/v1/projects/{pid}/arrangements", json={"name": "v1", "settings": {}}, headers=auth).json()
    r = client.post(f"/api/v1/arrangements/{a['id']}/run", headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "NO_ANALYSIS"


def test_mock_fallback_is_labelled(client, auth, fake):
    pid, _ = _project(client, auth, analysed=False)  # default test profile = mock, non-production env
    _, job = _run(client, auth, pid, {})
    assert job["execution_mode"] == "mock" and job["pipeline_name"] != "arrangement-pipeline"


def test_plan_override_edit_and_rerun(client, auth, fake):
    pid, _ = _project(client, auth)
    aid, job = _run(client, auth, pid, {"mode": "rearrangement", "style": "pop_ballad"})
    plan = job["result"]["arrangement"]["plan"]
    for sec in plan["sections"]:
        for asg in sec["assignments"]:
            if asg["part_id"] == "0":
                asg.update(role="melody", pattern="original")
            elif asg["role"] == "melody":
                asg.update(role="harmony_pad", pattern="sustain")
    cur = client.get(f"/api/v1/arrangements/{aid}", headers=auth).json()
    body = {"name": "edited", "settings": {**cur["settings"], "plan_override": plan}}
    assert client.put(f"/api/v1/arrangements/{aid}", json=body, headers=auth).status_code == 200
    r = client.post(f"/api/v1/arrangements/{aid}/run", headers=auth)
    job2 = client.get(f"/api/v1/jobs/{r.json()['id']}", headers=auth).json()
    assert job2["status"] == "succeeded", job2
    assert job2["result"]["arrangement"]["plan_source"] == "rules+user"
    assert job2["result"]["arrangement"]["plan_variant"] == "user_edited"

    bad = {**cur["settings"], "plan_override": {"sections": "nope"}}
    r = client.put(f"/api/v1/arrangements/{aid}", json={"name": "x", "settings": bad}, headers=auth)
    assert r.status_code == 422

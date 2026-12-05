"""Phase 2 analysis API: job lifecycle, artifacts, errors, ownership. Celery runs eagerly in tests."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from orchestrator_core.audio.analyze import STEPS, AnalysisOutput, OutputFile
from orchestrator_core.audio.errors import AnalysisError

from tests.conftest import create_project, make_midi, make_wav, upload


def _fake_analyze(path: Path, workdir: Path, *, options, reporter, asset_id=None):  # noqa: ANN001
    from orchestrator_core.ir.models import GlobalInfo, IRDocument, Provenance

    assert path.exists()
    workdir.mkdir(parents=True, exist_ok=True)
    for key, _ in STEPS:
        reporter.step_started(key)
        reporter.step_finished(key, {"execution_mode": "production", "fake": True})
    doc = IRDocument(provenance=Provenance(pipeline_version="test", input_sha256="0" * 64, input_kind="audio",
                                           execution_mode="production"),
                     **{"global": GlobalInfo(duration_s=2.0, tempo_map=[], beat_grid=[], time_signatures=[],
                                             key_map=[], measures=[], sections=[], chords=[])}, parts=[])  # fmt: skip
    (workdir / "analysis.ir.json").write_text(doc.model_dump_json(by_alias=True))
    (workdir / "stem-vocals.flac").write_bytes(b"fLaC fake")
    summary = {"is_test_data": False, "analysis": {"bpm": 120.0, "key": "C major"}, "errors": [],
               "options": {"compare_models": options.compare_models, "separate": options.separate}}  # fmt: skip
    files = [OutputFile("ir", "analysis.ir.json", workdir / "analysis.ir.json", "application/json"),
             OutputFile("stem", "stem-vocals.flac", workdir / "stem-vocals.flac", "audio/flac")]  # fmt: skip
    return AnalysisOutput(ir=doc, summary=summary, files=files, transcriptions=[], errors=[])


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr("app.worker.tasks._analyze", _fake_analyze)


def test_analysis_lifecycle_and_artifacts(client, auth, other_auth, fake):
    pid = create_project(client, auth)["id"]
    r = client.post(f"/api/v1/projects/{pid}/analyses", json={}, headers=auth)
    assert r.status_code == 409 and r.json()["code"] == "NO_SOURCE"
    upload(client, auth, pid, data=make_wav())

    r = client.get(f"/api/v1/projects/{pid}/analysis", headers=auth)
    assert r.status_code == 404 and r.json()["code"] == "NO_ANALYSIS"

    r = client.post(f"/api/v1/projects/{pid}/analyses", json={"compare_models": True}, headers=auth)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["type"] == "analysis" and job["execution_mode"] == "production"
    assert [s["key"] for s in job["steps"]] == [k for k, _ in STEPS]

    done = client.get(f"/api/v1/projects/{pid}/analysis", headers=auth).json()
    assert done["status"] == "succeeded" and done["progress"] == 100
    assert done["result"]["options"]["compare_models"] is True
    assert all(s["status"] == "succeeded" for s in done["steps"])
    kinds = {a["kind"] for a in done["artifacts"]}
    assert kinds == {"ir", "stem"}
    ir_art = next(a for a in done["artifacts"] if a["kind"] == "ir")
    d = client.get(f"/api/v1/artifacts/{ir_art['id']}/download", headers=auth)
    assert d.status_code == 200 and d.headers["x-execution-mode"] == "production"
    assert json.loads(d.content)["schema_version"] == "1.0.0"

    # project summary separates analysis from arrangement jobs
    p = client.get(f"/api/v1/projects/{pid}", headers=auth).json()
    assert p["progress"]["has_analysis"] is True and p["latest_analysis"]["id"] == job["id"]
    assert p["latest_job"] is None
    assert len(client.get(f"/api/v1/projects/{pid}/analyses", headers=auth).json()) == 1

    # other users see nothing
    assert client.get(f"/api/v1/projects/{pid}/analysis", headers=other_auth).status_code == 404
    assert client.post(f"/api/v1/projects/{pid}/analyses", json={}, headers=other_auth).status_code == 404
    assert client.get(f"/api/v1/artifacts/{ir_art['id']}/download", headers=other_auth).status_code == 404


def test_analysis_rejects_symbolic_input_and_bad_options(client, auth, fake):
    pid = create_project(client, auth)["id"]
    upload(client, auth, pid, name="song.mid", data=make_midi())
    r = client.post(f"/api/v1/projects/{pid}/analyses", json={}, headers=auth)
    assert r.status_code == 422 and r.json()["code"] == "UNSUPPORTED_INPUT"
    pid2 = create_project(client, auth, "B")["id"]
    upload(client, auth, pid2, data=make_wav())
    r = client.post(f"/api/v1/projects/{pid2}/analyses", json={"use_llm": True}, headers=auth)
    assert r.status_code == 422


def test_analysis_error_is_recorded(client, auth, monkeypatch):
    def boom(path, workdir, *, options, reporter, asset_id=None):  # noqa: ANN001, ARG001
        reporter.step_started("preprocess")
        raise AnalysisError("SILENT_AUDIO", "The audio is silent")

    monkeypatch.setattr("app.worker.tasks._analyze", boom)
    pid = create_project(client, auth)["id"]
    upload(client, auth, pid, data=make_wav())
    jid = client.post(f"/api/v1/projects/{pid}/analyses", json={}, headers=auth).json()["id"]
    job = client.get(f"/api/v1/jobs/{jid}", headers=auth).json()
    assert job["status"] == "failed" and job["error_code"] == "SILENT_AUDIO"
    steps = {s["key"]: s["status"] for s in job["steps"]}
    assert steps["preprocess"] == "failed" and steps["separate"] == "skipped"
    assert client.get(f"/api/v1/projects/{pid}/analysis", headers=auth).status_code == 404


def test_analysis_disabled(client, auth, settings, fake):
    settings.analysis_profile = "disabled"
    pid = create_project(client, auth)["id"]
    upload(client, auth, pid, data=make_wav())
    r = client.post(f"/api/v1/projects/{pid}/analyses", json={}, headers=auth)
    assert r.status_code == 503 and r.json()["code"] == "ANALYSIS_DISABLED"


HAS_ML = all(importlib.util.find_spec(m) for m in ("torch", "demucs", "basic_pitch", "librosa"))


@pytest.mark.skipif(not HAS_ML, reason="audio ML extra not installed")
def test_real_analysis_through_api(client, auth):
    """Runs the real models (Demucs + Basic Pitch + librosa) on a short tone via the API and worker."""
    pid = create_project(client, auth)["id"]
    upload(client, auth, pid, data=make_wav(seconds=6.0, rate=22050))
    r = client.post(f"/api/v1/projects/{pid}/analyses", json={}, headers=auth)
    assert r.status_code == 202, r.text
    done = client.get(f"/api/v1/projects/{pid}/analysis", headers=auth)
    assert done.status_code == 200, client.get(f"/api/v1/jobs/{r.json()['id']}", headers=auth).json()
    job = done.json()
    res = job["result"]
    assert res["is_test_data"] is False
    assert job["steps"][1]["metrics"]["model"].startswith("demucs")
    assert {a["kind"] for a in job["artifacts"]} >= {"ir", "stem", "analysis_json", "transcription_midi"}
    ir_art = next(a for a in job["artifacts"] if a["kind"] == "ir")
    ir = json.loads(client.get(f"/api/v1/artifacts/{ir_art['id']}/download", headers=auth).content)
    notes = [n for p in ir["parts"] for v in p["voices"] for n in v["events"]]
    assert notes, "a 440 Hz tone must yield notes"
    assert any(n["pitch"]["midi"] == 69 for n in notes)  # A4
    assert all(0 <= n["confidence"] <= 1 for n in notes)
    assert ir["provenance"]["sources"][0]["role"] == "original"

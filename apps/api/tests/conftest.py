"""Test setup. Uses TEST_DATABASE_URL (PostgreSQL, migrated with Alembic) when set, otherwise SQLite."""

from __future__ import annotations

import io
import math
import os
import struct
import tempfile
import wave
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="sm-test-")
os.environ.update(
    APP_ENV="test",
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_TMP}/test.db"),
    STORAGE_DIR=f"{_TMP}/storage",
    CELERY_EAGER="true",
    MOCK_STEP_DELAY_S="0",
    REDIS_URL="redis://127.0.0.1:1/0",  # never used: eager mode
    SEED_INSTRUMENTS_ON_STARTUP="true",
)

import pytest  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, get_engine, get_sessionmaker  # noqa: E402
from app.seed import seed_instruments  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
IS_PG = get_settings().database_url.startswith("postgresql")


@pytest.fixture(scope="session", autouse=True)
def _schema():
    engine = get_engine()
    if IS_PG:
        from alembic import command
        from alembic.config import Config

        with engine.begin() as c:
            c.execute(text("drop schema public cascade; create schema public;"))
        cfg = Config(str(Path(__file__).parent.parent / "alembic.ini"))
        cfg.set_main_option("script_location", str(Path(__file__).parent.parent / "alembic"))
        command.upgrade(cfg, "head")
        command.check(cfg)  # models and migrations must agree
    else:
        Base.metadata.create_all(engine)
    yield


@pytest.fixture(autouse=True)
def _clean_db():
    yield
    engine = get_engine()
    with engine.begin() as c:
        for t in reversed(Base.metadata.sorted_tables):
            if t.name != "instrument_definitions":
                c.execute(t.delete())
    with get_sessionmaker()() as db:
        seed_instruments(db)


@pytest.fixture
def settings():
    s = get_settings()
    snapshot = s.model_dump()
    yield s
    for k, v in snapshot.items():
        setattr(s, k, v)


@pytest.fixture
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


def register(client: TestClient, email: str = "alice@example.com", password: str = "correct-horse-1") -> dict:
    r = client.post("/api/v1/auth/register", json={"email": email, "password": password, "display_name": "Alice"})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def auth(client):
    """Bearer-auth headers for a fresh user (cookies cleared so tests exercise the header path)."""
    data = register(client)
    client.cookies.clear()
    return {"Authorization": f"Bearer {data['access_token']}"}


@pytest.fixture
def other_auth(client):
    data = register(client, email="mallory@example.com")
    client.cookies.clear()
    return {"Authorization": f"Bearer {data['access_token']}"}


def make_wav(seconds: float = 2.0, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(seconds * rate))
        )
        w.writeframes(frames)
    return buf.getvalue()


def make_midi() -> bytes:
    import mido

    mf = mido.MidiFile()
    tr = mido.MidiTrack()
    mf.tracks.append(tr)
    for n in (60, 62, 64, 65, 67):
        tr.append(mido.Message("note_on", note=n, velocity=80, time=0))
        tr.append(mido.Message("note_off", note=n, velocity=0, time=480))
    out = io.BytesIO()
    mf.save(file=out)
    return out.getvalue()


MUSICXML = b"""<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Flute</part-name></score-part></part-list>
<part id="P1"><measure number="1"><attributes><divisions>1</divisions></attributes>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><type>whole</type></note>
</measure></part></score-partwise>
"""


def create_project(client, auth, title="Test Song") -> dict:
    r = client.post("/api/v1/projects", json={"title": title}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def upload(client, auth, pid, name="song.wav", data=None, rights=True):
    data = make_wav() if data is None else data
    return client.post(
        f"/api/v1/projects/{pid}/assets",
        headers=auth,
        files={"file": (name, data, "application/octet-stream")},
        data={"rights_attested": "true" if rights else "false"},
    )

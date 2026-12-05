from tests.conftest import create_project

QUARTET = [
    {"instrument_id": "violin", "label": "Violin I", "role": "melody"},
    {"instrument_id": "violin", "label": "Violin II", "role": "harmony_rhythmic"},
    {"instrument_id": "viola", "difficulty": "beginner"},
    {"instrument_id": "cello", "players": 2, "overrides": {"range": {"min": 36, "max": 69}}},
]


def test_list_instruments_from_db(client, auth):
    r = client.get("/api/v1/instruments", headers=auth)
    assert r.status_code == 200
    ids = [i["id"] for i in r.json()]
    assert ids[:2] == ["flute", "oboe"] and ids[-4:] == ["violin", "viola", "cello", "double_bass"]
    assert len(ids) == 19
    cl = client.get("/api/v1/instruments/clarinet_bb", headers=auth).json()
    assert cl["written_range"] == {"min": 52, "max": 96} and cl["profile"]["range"]["absolute"]["min"] == 50
    assert cl["monophonic"] is True
    violin = client.get("/api/v1/instruments/violin", headers=auth).json()
    assert violin["profile"]["range"]["absolute"] == {"min": 55, "max": 103}
    assert client.get("/api/v1/instruments/tuba", headers=auth).status_code == 404


def test_put_and_get_ensemble(client, auth):
    p = create_project(client, auth)
    r = client.put(f"/api/v1/projects/{p['id']}/ensemble", json={"members": QUARTET}, headers=auth)
    assert r.status_code == 200, r.text
    members = r.json()["members"]
    assert [m["resolved"]["label"] for m in members] == ["Violin I", "Violin II", "비올라", "첼로"]
    assert members[3]["resolved"]["range"] == {"min": 36, "max": 69}
    assert members[3]["resolved"]["players"] == 2
    assert members[2]["resolved"]["comfortable"] == {"min": 48, "max": 69}
    got = client.get(f"/api/v1/projects/{p['id']}/ensemble", headers=auth).json()
    assert [m["id"] for m in got["members"]] == [m["id"] for m in members]

    # member ids stay stable when instruments keep their position
    r2 = client.put(f"/api/v1/projects/{p['id']}/ensemble", json={"members": QUARTET[:3]}, headers=auth)
    assert [m["id"] for m in r2.json()["members"]] == [m["id"] for m in members[:3]]
    assert client.get(f"/api/v1/projects/{p['id']}", headers=auth).json()["ensemble_size"] == 3


def test_ensemble_validation(client, auth):
    p = create_project(client, auth)
    url = f"/api/v1/projects/{p['id']}/ensemble"
    r = client.put(url, json={"members": [{"instrument_id": "tuba"}]}, headers=auth)
    assert r.status_code == 422 and r.json()["code"] == "UNKNOWN_INSTRUMENT"
    r = client.put(
        url,
        json={"members": [{"instrument_id": "violin", "overrides": {"range": {"min": 40, "max": 80}}}]},
        headers=auth,
    )
    assert r.status_code == 422 and r.json()["code"] == "INVALID_OVERRIDE"
    r = client.put(
        url, json={"members": [{"instrument_id": "flute", "overrides": {"max_simultaneous": 3}}]}, headers=auth
    )
    assert r.status_code == 422
    r = client.put(url, json={"members": [{"instrument_id": "flute", "role": "bass"}]}, headers=auth)
    assert r.status_code == 422
    r = client.put(url, json={"members": []}, headers=auth)
    assert r.status_code == 422
    r = client.put(url, json={"members": [{"instrument_id": "violin", "players": 0}]}, headers=auth)
    assert r.status_code == 422

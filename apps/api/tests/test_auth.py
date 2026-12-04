from tests.conftest import register


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["db"] == "ok"
    assert r.json()["pipeline_profile"] == "mock"


def test_register_login_me_and_errors(client):
    data = register(client)
    assert data["user"]["email"] == "alice@example.com"
    assert "password" not in str(data["user"])
    r = client.post(
        "/api/v1/auth/register", json={"email": "ALICE@example.com", "password": "another-pass1", "display_name": "x"}
    )
    assert r.status_code == 409 and r.json()["code"] == "EMAIL_TAKEN"
    assert r.headers["content-type"].startswith("application/problem+json")

    r = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong-password"})
    assert r.status_code == 401 and r.json()["code"] == "INVALID_CREDENTIALS"
    r = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "whatever-1"})
    assert r.status_code == 401 and r.json()["code"] == "INVALID_CREDENTIALS"

    r = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "correct-horse-1"})
    assert r.status_code == 200
    token = r.json()["access_token"]
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_validation_errors(client):
    r = client.post("/api/v1/auth/register", json={"email": "bad", "password": "short", "display_name": ""})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "VALIDATION_ERROR" and len(body["errors"]) == 3


def test_unauthenticated_and_bad_token(client):
    assert client.get("/api/v1/projects").status_code == 401
    r = client.get("/api/v1/projects", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHENTICATED"


def test_cookie_auth_requires_csrf_for_mutations(client):
    register(client)  # sets httpOnly sm_access + sm_csrf cookies on the client
    assert client.cookies.get("sm_access")
    assert client.get("/api/v1/projects").status_code == 200  # safe method: cookie is enough
    r = client.post("/api/v1/projects", json={"title": "x"})
    assert r.status_code == 403 and r.json()["code"] == "CSRF_FAILED"
    r = client.post("/api/v1/projects", json={"title": "x"}, headers={"X-CSRF-Token": "forged"})
    assert r.status_code == 403
    r = client.post("/api/v1/projects", json={"title": "x"}, headers={"X-CSRF-Token": client.cookies.get("sm_csrf")})
    assert r.status_code == 201


def test_logout_clears_cookies(client):
    register(client)
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_production_settings_reject_insecure_defaults():
    import pytest
    from app.config import Settings
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(app_env="production")
    Settings(app_env="production", jwt_secret="x" * 40, cookie_secure=True)

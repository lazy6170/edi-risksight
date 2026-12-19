"""Email + password sign up / sign in, next to Google sign-in."""
import importlib
import os

import pytest
from fastapi.testclient import TestClient

XHR = {"X-Requested-With": "XmlHttpRequest"}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    os.environ["DATABASE_PATH"] = str(tmp_path_factory.mktemp("db") / "email.db")
    from backend import config
    importlib.reload(config)
    from backend import auth, database, data_service, analysis_service, main
    for m in (database, data_service, analysis_service, auth, main):
        importlib.reload(m)
    main.auth.exchange_code = lambda code: {"sub": code, "email": f"{code}@example.com", "name": code.title(), "picture": ""}
    main.reset_rate_limits()
    with TestClient(main.app):
        yield main


def test_password_hashing(app):
    h = app.auth.hash_password("correct horse")
    assert h.startswith("scrypt$") and "correct horse" not in h
    assert app.auth.check_password("correct horse", h) and not app.auth.check_password("wrong horse", h)
    assert app.auth.hash_password("correct horse") != h          # random salt


def test_sign_up_sign_in_and_isolation(app):
    c = TestClient(app.app)
    r = c.post("/api/auth/signup", json={"name": "Asha", "email": " Asha@Example.com ", "password": "risk-sight-42"}, headers=XHR)
    assert r.status_code == 200, r.text
    me = r.json()["user"]
    assert me["email"] == "asha@example.com" and me["provider"] == "email" and r.json()["state"] == {}
    pid = c.get("/api/portfolios").json()[0]["id"]
    c.put("/api/me/state", json={"pid": pid, "page": "risk"})

    # password never stored in plain text
    with app.database.db() as conn:
        stored = conn.execute("SELECT password_hash FROM password_logins").fetchone()[0]
    assert "risk-sight-42" not in stored

    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/portfolios").status_code == 401

    bad = c.post("/api/auth/login", json={"email": "asha@example.com", "password": "nope-nope"}, headers=XHR)
    unknown = c.post("/api/auth/login", json={"email": "nobody@example.com", "password": "nope-nope"}, headers=XHR)
    assert bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()

    ok = c.post("/api/auth/login", json={"email": "ASHA@example.com", "password": "risk-sight-42"}, headers=XHR)
    assert ok.status_code == 200 and ok.json()["state"]["page"] == "risk"
    assert c.get("/api/portfolios").json()[0]["id"] == pid

    # a Google user cannot see the email user's portfolio
    g = TestClient(app.app)
    assert g.post("/api/auth/google", json={"code": "gina-google-id"}, headers=XHR).status_code == 200
    assert g.get(f"/api/portfolios/{pid}").status_code == 404


@pytest.mark.parametrize("email,password,code", [
    ("not-an-email", "long-enough-1", 422),
    ("x@example.com", "short", 422),
    ("x@example.com", "aaaaaaaaaaaa", 422),
    ("asha@example.com", "another-good-1", 409),               # already registered
    ("gina-google-id@example.com", "another-good-1", 409),     # already a Google account
])
def test_sign_up_rejects(app, email, password, code):
    r = TestClient(app.app).post("/api/auth/signup", json={"email": email, "password": password}, headers=XHR)
    assert r.status_code == code, r.text


def test_needs_xhr_header_and_is_rate_limited(app):
    c = TestClient(app.app)
    assert c.post("/api/auth/login", json={"email": "a@b.co", "password": "x"}).status_code == 400
    app.reset_rate_limits()
    codes = [c.post("/api/auth/login", json={"email": "asha@example.com", "password": f"guess-{i}"}, headers=XHR).status_code
             for i in range(12)]
    assert codes[:10] == [401] * 10 and codes[-1] == 429
    app.reset_rate_limits()

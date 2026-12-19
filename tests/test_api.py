"""End-to-end API test. Uses a temporary database. If Yahoo Finance is unreachable,
the app falls back to clearly labelled demonstration data, which this test checks."""
import importlib
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    os.environ["DATABASE_PATH"] = str(tmp_path_factory.mktemp("db") / "test.db")
    from backend import config
    importlib.reload(config)
    from backend import auth, database, data_service, analysis_service, main
    for m in (database, data_service, analysis_service, auth, main):
        importlib.reload(m)
    # Pretend Google verified the code: the code string becomes the Google account id.
    main.auth.exchange_code = lambda code: {"sub": code, "email": f"{code}@example.com", "name": code.title(), "picture": ""}
    with TestClient(main.app) as c:
        login(c, "alice-google-id")
        yield c


def login(c, sub):
    r = c.post("/api/auth/google", json={"code": sub}, headers={"X-Requested-With": "XmlHttpRequest"})
    assert r.status_code == 200, r.text
    return r.json()


def test_full_flow(client):
    pid = client.get("/api/portfolios").json()[0]["id"]
    for t, mode, v in [("RELIANCE.NS", "amount", 100000), ("TCS.NS", "amount", 80000), ("GOLDBEES.NS", "weight", 10)]:
        r = client.post(f"/api/portfolios/{pid}/assets", json={"ticker": t, "mode": mode, "value": v})
        assert r.status_code == 201, r.text
    assert client.post(f"/api/portfolios/{pid}/assets", json={"ticker": "bad ticker!", "mode": "amount", "value": 1}).status_code == 422

    d = client.get(f"/api/portfolios/{pid}/dashboard?period=2y").json()
    assert d["score"]["score"] is not None and 0 <= d["score"]["score"] <= 100
    assert d["metrics"]["volatility"] > 0 and d["metrics"]["cvar95"] >= d["metrics"]["var95"]
    assert len(d["holdings"]) == 3 and abs(sum(h["weight"] for h in d["holdings"]) - 1) < 1e-9
    if d["is_demo"]:
        assert any("DEMONSTRATION" in w for w in d["warnings"])

    assert client.get(f"/api/portfolios/{pid}/forecast").status_code == 200
    pdf = client.get(f"/api/portfolios/{pid}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    csv = client.get(f"/api/portfolios/{pid}/export.csv?kind=anomalies")
    assert csv.status_code == 200 and csv.text.startswith("date,symbol")
    assert len(client.get(f"/api/portfolios/{pid}/reports").json()) == 2

    # settings persist and change the analysis
    s = client.put("/api/settings", json={"analysis_period": "1y", "zscore_threshold": -2.5}).json()
    assert s["analysis_period"] == "1y" and s["zscore_threshold"] == -2.5
    aid = d["holdings"][0]["id"]
    assert client.delete(f"/api/portfolios/{pid}/assets/{aid}").status_code == 200
    assert len(client.get(f"/api/portfolios/{pid}").json()["assets"]) == 2


def test_login_gate_and_per_user_data(client):
    from fastapi.testclient import TestClient
    from backend import main
    anon = TestClient(main.app)
    assert anon.get("/api/portfolios").status_code == 401
    assert anon.get("/api/auth/me").status_code == 401
    assert anon.get("/api/health").status_code == 200
    assert anon.post("/api/auth/google", json={"code": "bob-google-id"}).status_code == 400   # header required

    # Alice saves where she left off
    pid = client.get("/api/portfolios").json()[0]["id"]
    client.put("/api/me/state", json={"pid": pid, "period": "3y", "page": "risk"})

    # Bob signs in on another browser: clean default state, cannot see Alice's data
    bob = TestClient(main.app)
    me = login(bob, "bob-google-id")
    assert me["user"]["email"] == "bob-google-id@example.com" and me["state"] == {}
    bob_pfs = bob.get("/api/portfolios").json()
    assert len(bob_pfs) == 1 and bob_pfs[0]["id"] != pid and bob_pfs[0]["asset_count"] == 0
    assert bob.get(f"/api/portfolios/{pid}").status_code == 404
    assert bob.get(f"/api/portfolios/{pid}/dashboard").status_code == 404
    assert bob.get("/api/settings").json()["analysis_period"] == "2y"

    # Bob logs out: session gone; logging back in restores his data
    assert bob.post("/api/auth/logout").status_code == 200
    assert bob.get("/api/portfolios").status_code == 401
    login(bob, "bob-google-id")
    assert [p["id"] for p in bob.get("/api/portfolios").json()] == [bob_pfs[0]["id"]]

    # Alice logs out and back in: same portfolio and saved state
    client.post("/api/auth/logout")
    again = login(client, "alice-google-id")
    assert again["state"] == {"pid": pid, "period": "3y", "page": "risk"}
    assert client.get("/api/portfolios").json()[0]["id"] == pid

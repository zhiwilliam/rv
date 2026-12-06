from fastapi.testclient import TestClient

from rv_host.server import app


def test_ui_index_and_demo_canvas():
    client = TestClient(app)
    r = client.get("/")
    assert r.status_code == 200
    assert "Google" in r.text
    assert 'id="gmap"' in r.text
    assert "addThinking" in r.text
    assert client.get("/api/maps-config").status_code == 200

    r2 = client.post("/api/chat", json={"message": "/demo-canvas"})
    assert r2.status_code == 200
    data = r2.json()
    assert data["canvas"]["image_url"]
    assert data["canvas"]["image_url"].startswith("/artifacts/")


def test_demo_login_flow():
    client = TestClient(app)
    assert client.get("/demo/login").status_code == 200
    r = client.post("/demo/login", data={"user": "demo", "password": "demo"}, follow_redirects=False)
    assert r.status_code in (302, 303)
    assert r.headers["location"].endswith("/demo/home")

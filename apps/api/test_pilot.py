import hashlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from infra.pilot import protect


def test_pilot() -> None:
    app = FastAPI()
    with pytest.raises(ValueError):
        protect(app, "")
    password = "a" * 40
    protect(app, password)

    @app.get("/private")
    def private() -> str:
        return "ok"

    client = TestClient(app, base_url="https://example.invalid")
    assert client.get("/ready").status_code == 200
    assert client.get("/private").status_code == 403
    client.cookies.set("__Host-pilot", "bad")
    assert client.get("/private").status_code == 403
    client.cookies.set("__Host-pilot", hashlib.sha256(password.encode()).hexdigest())
    assert client.get("/private").json() == "ok"

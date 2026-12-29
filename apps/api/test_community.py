"""Only mocked Community origins. Never dispatch a call."""

from unittest.mock import Mock

import httpx
import pytest
from fastapi import HTTPException

from apps.api import dograh


@pytest.mark.parametrize(
    "origin",
    [
        "",
        "https://api.dograh.com",
        "http://voice.invalid",
        "http://127.0.0.1:0",
        "https://u:p@voice.invalid",
        "https://voice.invalid/api/v1",
        "https://voice.invalid?bad",
        "https://voice.invalid#fragment",
        "https://voice.invalid:65536",
    ],
)
def test_no_downgrade(monkeypatch: pytest.MonkeyPatch, origin: str) -> None:
    monkeypatch.setenv("DOGRAH_HOSTING", "self_hosted")
    monkeypatch.setenv("DOGRAH_API_ORIGIN", origin)
    transport = Mock()
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(HTTPException):
        dograh.api("GET", "/workflow/fetch/9", config={"DOGRAH_API_KEY": "test"})
    assert not transport.called


def test_select_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOGRAH_API_ORIGIN", raising=False)
    monkeypatch.delenv("DOGRAH_HOSTING", raising=False)
    assert dograh.origin() == "https://api.dograh.com"
    base = "http://127.0.0.1:18361"
    monkeypatch.setenv("DOGRAH_API_ORIGIN", base + "/")
    with pytest.raises(ValueError):
        dograh.origin()
    monkeypatch.setenv("DOGRAH_HOSTING", "self_hosted")
    result = httpx.Response(
        302,
        headers={"Location": "https://outside.invalid"},
        request=httpx.Request("GET", base),
    )
    transport = Mock(return_value=result)
    monkeypatch.setattr(httpx, "request", transport)
    with pytest.raises(HTTPException):
        dograh.api("GET", "/workflow/fetch/9", config={"DOGRAH_API_KEY": "test"})
    assert (
        transport.call_count == 1
        and transport.call_args.args[1] == base + "/api/v1/workflow/fetch/9"
    )
    assert (
        not transport.call_args.kwargs["trust_env"]
        and not transport.call_args.kwargs["follow_redirects"]
    )
    get = Mock(return_value=Mock())
    monkeypatch.setattr(httpx, "get", get)
    data = {
        "status": "ok",
        "edition": "community",
        "deployment_mode": "oss",
        "version": "1.56.0",
        "other": "secret",
    }
    get.return_value.json.return_value = data
    assert dograh.community_health() == {"edition": "community", "version": "1.56.0"}
    assert "headers" not in get.call_args.kwargs
    get.return_value.json.return_value = data | {"edition": "cloud"}
    with pytest.raises(ValueError):
        dograh.community_health()


def test_native_config() -> None:
    import runpy
    from pathlib import Path

    settings = runpy.run_path(str(Path("infra/dograh-community/configure.py")))[
        "settings"
    ]
    db = "postgresql+asyncpg://test:mock@127.0.0.1/voice"
    args = [
        "voice.example.test",
        db,
        "redis://:mock@127.0.0.1/0",
        "media.example.test",
        "voice",
        "synthetic-storage-secret",
    ]
    cfg = settings(*args)
    assert (
        cfg["ENABLE_SIGNUP"]
        == cfg["ENABLE_TELEMETRY"]
        == cfg["ENABLE_CALL_RECORDING_UPLOAD"]
        == "false"
    )
    assert cfg["PUBLIC_BASE_URL"] == "https://voice.example.test"
    assert cfg["OSS_JWT_SECRET"] != cfg["TELEPHONY_WS_TOKEN_SECRET"]
    assert cfg["OSS_JWT_SECRET"] != settings(*args)["OSS_JWT_SECRET"]
    with pytest.raises(ValueError):
        settings(*[args[0], db, "redis://:mock@remote.example.test/0", *args[3:]])
    with pytest.raises(ValueError):
        settings("voice.test/path", *args[1:])

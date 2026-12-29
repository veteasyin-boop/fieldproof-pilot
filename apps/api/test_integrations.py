"""Only synthetic credentials and mocked network destinations."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from apps.api import commerce, dograh, gemini, live
from apps.api import main as core
from apps.api import provider_env as env

BASE = core.P + "/control/integrations"
ORIGIN = "https://test.invalid"


@pytest.fixture
def owner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple:
    for key in env.ALLOWED:
        monkeypatch.delenv(key, raising=False)
    for name, value in {
        "DEMO_SLUG": core.uid(),
        "DEMO": "0",
        "APP_ENV": "production",
        "PUBLIC_URL": ORIGIN,
        "LIVE_SMS": "1",
        "PROVIDER_ENV_FILE": str(tmp_path / "provider.enc"),
        "PROVIDER_ENV_KEY": Fernet.generate_key().decode(),
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(core, "demo", False)
    sms = Mock()
    monkeypatch.setattr(live, "sms", sms)
    env.save({}, initialize=True)
    t = commerce.root()
    with core.db(t) as s:
        s.save(
            "tenant",
            {
                "id": t,
                "production": True,
                "name": "Test",
                "key_check": core.digest("fieldproof owner"),
            },
        )
        u = s.save(
            "users", {"role": "platform", "active": True, "encrypted": "synthetic"}
        )
        token = core.login(s, u)["token"]
        second = core.login(s, u)["token"]
    client = TestClient(
        core.app, base_url=ORIGIN, headers={"Origin": ORIGIN, "X-Fieldproof": "1"}
    )
    client.cookies.set("__Host-session", token)
    return client, sms, t, token, second


def test_demo_is_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "sensitive-test-value")
    client = TestClient(core.app)
    for role in ["admin", "field", "qa", "manager", "viewer", "platform"]:
        token = client.post(core.P + "/demo/" + role).json()["token"]
        client.headers["Authorization"] = "Bearer " + token
        r = client.get(BASE)
        if role == "platform":
            assert r.is_success and not r.json()["editable"]
            assert not any(any(p["fields"].values()) for p in r.json()["providers"])
        else:
            assert r.status_code == 403
        assert client.post(BASE + "/gemini/challenge", json={}).status_code == 403
        assert (
            client.post(
                BASE + "/gemini/rotate",
                json={
                    "challenge": "test",
                    "values": {"GEMINI_API_KEY": "test"},
                    "code": "000000",
                },
            ).status_code
            == 403
        )
        assert client.post(BASE + "/dograh/validate", json={}).status_code == 403


def test_write_only_and_rotation(
    owner: tuple, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sms, t, token, second = owner
    url = BASE + "/gemini"
    first = "test-credential-v1"
    new = "test-credential-v2"
    assert client.get(BASE).json()["editable"]
    assert (
        client.post(
            url + "/challenge", json={}, headers={"Origin": "https://untrusted.invalid"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            url + "/challenge", json={}, headers={"X-Fieldproof": "0"}
        ).status_code
        == 403
    )
    assert not sms.called

    def challenge() -> dict:
        r = client.post(url + "/challenge", json={})
        assert set(r.json()) == {"challenge"}
        return r.json() | {
            "code": sms.call_args.args[1],
            "values": {"GEMINI_API_KEY": first, "GEMINI_MODEL": "synthetic-model"},
        }

    d = challenge()
    assert client.post(url + "/challenge", json={}).status_code == 429
    assert client.post(BASE + "/openai/rotate", json=d).status_code == 403
    client.cookies.set("__Host-session", second)
    assert client.post(url + "/rotate", json=d).status_code == 403
    client.cookies.set("__Host-session", token)
    assert client.post(url + "/rotate", json=d | {"code": "wrong"}).status_code == 403
    for k in ("LIVE_CALLS", "SECRET", "DATABASE_URL", "OPENAI_API_KEY", "SMTP_HOST"):
        assert (
            client.post(url + "/rotate", json=d | {"values": {k: first}}).status_code
            == 422
        )
    assert not env.values()
    r = client.post(url + "/rotate", json=d)
    assert r.is_success and first not in r.text
    assert client.post(url + "/rotate", json=d).status_code == 409
    r = client.get(BASE)
    assert "no-store" in r.headers["cache-control"] and first not in r.text
    assert all(
        next(p for p in r.json()["providers"] if p["id"] == "gemini")["fields"].values()
    )
    assert (
        gemini.request("a", "b", live.Extraction)["headers"]["x-goog-api-key"] == first
    )
    now = core.time.time()
    monkeypatch.setattr(core.time, "time", lambda: now + 65)
    d = challenge() | {"values": {"GEMINI_API_KEY": new}}
    assert client.post(url + "/rotate", json=d).is_success
    assert gemini.request("a", "b", live.Extraction)["headers"]["x-goog-api-key"] == new
    with core.db(t) as s:
        assert len(s.rows("audit", action="provider credentials updated")) == 2
        for secret in (first, new):
            assert secret not in str(s.rows("audit") + s.rows("otp"))
            assert secret.encode() not in (tmp_path / "provider.enc").read_bytes()
    assert (tmp_path / "provider.enc").stat().st_mode & 0o077 == 0
    monkeypatch.setenv("PROVIDER_ENV_KEY", Fernet.generate_key().decode())
    assert client.get(BASE).status_code == 503
    with pytest.raises(env.Unavailable):
        env.values()


def test_dograh_check(owner: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    client, sms, *_ = owner
    url = BASE + "/dograh"
    challenge = client.post(url + "/challenge", json={}).json()
    values = {
        "DOGRAH_API_KEY": "synthetic-value",
        "DOGRAH_AGENT_UUID": core.uid(),
        "DOGRAH_WORKFLOW_ID": "89",
        "DOGRAH_WEBHOOK_SECRET": "a" * 36,
    }
    data = challenge | {"code": sms.call_args.args[1], "values": values}
    for key, value in [
        ("DOGRAH_AGENT_UUID", "bad"),
        ("DOGRAH_WORKFLOW_ID", "0"),
        ("DOGRAH_WEBHOOK_SECRET", "short"),
    ]:
        assert (
            client.post(
                url + "/rotate", json=data | {"values": values | {key: value}}
            ).status_code
            == 422
        )
    assert client.post(url + "/rotate", json=data).is_success
    api = Mock(
        side_effect=[{"workflow_uuid": values["DOGRAH_AGENT_UUID"]}, {"is_valid": True}]
    )
    monkeypatch.setattr(dograh, "api", api)
    assert client.post(url + "/validate", json={}).json() == {"valid": True}
    assert [c.args[1] for c in api.call_args_list] == [
        "/workflow/fetch/89",
        "/workflow/89/validate",
    ]
    assert api.call_args.kwargs["config"]["DOGRAH_API_KEY"] == values["DOGRAH_API_KEY"]


def test_production_guards(owner: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, _t, *_ = owner
    monkeypatch.delenv("PROVIDER_ENV_FILE")
    monkeypatch.delenv("PROVIDER_ENV_KEY")
    assert not client.get(BASE).json()["editable"]
    assert client.post(BASE + "/gemini/challenge", json={}).status_code == 403
    monkeypatch.setenv("DEMO_SLUG", core.uid())
    assert client.get(BASE).status_code == 403


def test_all_provider_consumers_and_storage(
    owner: tuple, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import base64
    from unittest.mock import MagicMock

    from apps.api import delivery

    client, sms, t, *_ = owner
    now = core.time.time()
    values = {
        "twilio": {
            "TWILIO_ACCOUNT_SID": "AC" + "1" * 32,
            "TWILIO_AUTH_TOKEN": "test-token",
        },
        "razorpay": {
            "RAZORPAY_KEY_ID": "synthetic",
            "RAZORPAY_KEY_SECRET": "test-key",
            "RAZORPAY_WEBHOOK_SECRET": "test-webhook",
        },
        "smtp": {"SMTP_USERNAME": "synthetic", "SMTP_PASSWORD": "test-password"},
        "openai": {"OPENAI_API_KEY": "test-openai", "OPENAI_MODEL": "synthetic"},
    }
    for group, fields in values.items():
        now += 65
        monkeypatch.setattr(core.time, "time", lambda current=now: current)
        path = BASE + "/" + group
        request = client.post(path + "/challenge", json={}).json()
        assert client.post(
            path + "/rotate",
            json=request | {"code": sms.call_args.args[1], "values": fields},
        ).is_success
    assert live.credentials() == tuple(values["twilio"].values())
    assert env.values()["OPENAI_API_KEY"] == "test-openai"
    transport = Mock()
    monkeypatch.setattr(commerce.httpx, "request", transport)
    commerce.razor("GET")
    assert transport.call_args.kwargs["auth"] == ("synthetic", "test-key")
    for name, value in {
        "SMTP_HOST": "mail.invalid",
        "SMTP_FROM": "test@example.invalid",
        "LIVE_MAIL": "1",
    }.items():
        monkeypatch.setenv(name, value)
    smtp = MagicMock()
    monkeypatch.setattr(delivery.smtplib, "SMTP_SSL", smtp)
    with core.db(t) as s:
        email = "test@example.invalid"
        user = s.save("users", {"role": "admin", "active": True, "email": email})
        s.save(
            "outbox",
            {
                "status": "queued",
                "user": user["id"],
                "recipient": email,
                "eml": base64.b64encode(b"Subject: Test\n\nTest").decode(),
            },
        )
    delivery.deliver(t)
    smtp.return_value.__enter__.return_value.login.assert_called_once_with(
        "synthetic", "test-password"
    )
    with pytest.raises(env.Unavailable):
        env.save({}, initialize=True)
    assert env.values()["SMTP_USERNAME"] == "synthetic"
    (tmp_path / "provider.enc").write_bytes(b"damaged")
    with pytest.raises(env.Unavailable):
        env.values()


def test_expired_or_exhausted_code(
    owner: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sms, *_ = owner
    path = BASE + "/openai"
    now = core.time.time()

    def requested() -> dict:
        otp = client.post(path + "/challenge", json={}).json()
        return otp | {
            "code": sms.call_args.args[1],
            "values": {
                "OPENAI_API_KEY": "test-value",
                "OPENAI_MODEL": "synthetic-model",
            },
        }

    d = requested()
    for _ in range(5):
        assert (
            client.post(path + "/rotate", json=d | {"code": "bad"}).status_code == 403
        )
    assert client.post(path + "/rotate", json=d).status_code == 403
    monkeypatch.setattr(core.time, "time", lambda: now + 65)
    d = requested()
    monkeypatch.setattr(core.time, "time", lambda: now + 400)
    assert client.post(path + "/rotate", json=d).status_code == 403
    assert not env.values()


def test_community_draft_and_owner_check(
    owner: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sms, *_ = owner
    monkeypatch.setenv("DOGRAH_HOSTING", "self_hosted")
    monkeypatch.setenv("DOGRAH_API_ORIGIN", "http://127.0.0.1:18361")
    monkeypatch.setenv("LIVE_CALLS", "0")
    path = BASE + "/dograh"
    health = Mock(return_value={"edition": "community", "version": "test"})
    monkeypatch.setattr(dograh, "community_health", health)
    assert client.get(BASE).json()["community"]
    assert client.post(path + "/health", json={}).json() == health.return_value
    key = "fake-community-key"
    agent, tool, credential = core.uid(), core.uid(), core.uid()
    transport = Mock(
        side_effect=[
            {"uuid": credential},
            {"tool_uuid": tool},
            {"id": 5},
            {},
            {"workflow_uuid": agent},
            {"workflow_uuid": agent},
            {"is_valid": True},
        ]
    )
    monkeypatch.setattr(dograh, "api", transport)
    issue = client.post(path + "/challenge", json={}).json()
    data = issue | {
        "code": sms.call_args.args[1],
        "values": {"DOGRAH_API_KEY": key},
        "create_agent": True,
    }
    assert (
        client.post(path + "/rotate", json=data | {"code": "wrong"}).status_code == 403
    )
    assert not transport.called
    monkeypatch.setenv("DOGRAH_HOSTING", "cloud")
    assert client.post(path + "/rotate", json=data).status_code == 409
    monkeypatch.setenv("DOGRAH_HOSTING", "self_hosted")
    r = client.post(path + "/rotate", json=data)
    assert r.is_success and key not in r.text
    saved = env.values()
    assert saved["DOGRAH_AGENT_UUID"] == agent and saved["DOGRAH_WORKFLOW_ID"] == "5"
    secret = saved["DOGRAH_WEBHOOK_SECRET"]
    assert len(secret) >= 32 and secret not in client.get(BASE).text
    calls = transport.call_args_list
    assert [c.args[1] for c in calls] == [
        "/credentials/",
        "/tools/",
        "/workflow/create/definition",
        "/workflow/5",
        "/workflow/fetch/5",
        "/workflow/fetch/5",
        "/workflow/5/validate",
    ]
    assert calls[0].args[2]["credential_data"] == {"token": secret}
    cfg = calls[1].args[2]["definition"]["config"]
    assert (
        cfg["credential_uuid"] == credential
        and cfg["url"] == ORIGIN + "/api/v1/webhooks/dograh/opt-out"
    )
    assert {v["name"] for v in cfg["preset_parameters"]} == {
        "tenant_ref",
        "attempt_ref",
        "workflow_run_id",
    }
    body = calls[2].args[2]
    assert secret not in str(body) and key not in str(body)
    start, verify, end, callback = body["workflow_definition"]["nodes"]
    assert (
        "एआई" in start["data"]["greeting"]
        and not start["data"]["allow_greeting_interrupt"]
    )
    assert end["data"]["is_end"] and verify["data"]["tool_uuids"] == [tool]
    assert len(verify["data"]["extraction_variables"]) == 7
    assert callback["data"]["credential_uuid"] == credential
    assert (
        callback["data"]["endpoint_url"] == ORIGIN + "/api/v1/webhooks/dograh/complete"
    )
    settings = calls[3].args[2]["workflow_configurations"]
    assert (
        settings["max_call_duration"] == 180 and len(settings["call_dispositions"]) == 9
    )
    assert client.post(path + "/rotate", json=data).status_code == 409
    assert transport.call_count == 7


def test_community_setup_stops_on_error(
    owner: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sms, *_ = owner
    monkeypatch.setenv("DOGRAH_HOSTING", "self_hosted")
    monkeypatch.setenv("LIVE_CALLS", "0")
    path = BASE + "/dograh"
    monkeypatch.setattr(
        dograh, "community_health", Mock(side_effect=ValueError("sensitive"))
    )
    data = client.post(path + "/challenge", json={}).json()
    r = client.post(
        path + "/rotate",
        json=data
        | {
            "code": sms.call_args.args[1],
            "create_agent": True,
            "values": {"DOGRAH_API_KEY": "fake-community-key"},
        },
    )
    assert r.status_code == 502 and "sensitive" not in r.text and not env.values()


def test_community_google_provider(
    owner: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sms, *_ = owner
    path = BASE + "/dograh_gemini"
    monkeypatch.setenv("DOGRAH_HOSTING", "cloud")
    assert client.post(path + "/challenge", json={}).status_code == 403
    monkeypatch.setenv("DOGRAH_HOSTING", "self_hosted")
    monkeypatch.setenv("LIVE_CALLS", "0")
    env.save(
        {
            "DOGRAH_API_KEY": "test-key",
            "DOGRAH_AGENT_UUID": core.uid(),
            "DOGRAH_WORKFLOW_ID": "14",
            "DOGRAH_WEBHOOK_SECRET": "a" * 34,
        }
    )
    ref = core.uid()
    api = Mock(return_value={"uuid": ref, "is_active": True, "provider": "google"})
    monkeypatch.setattr(dograh, "api", api)
    monkeypatch.setattr(dograh, "community_health", Mock(return_value={}))
    now = core.time.time()
    for method in ("POST", "PATCH"):
        request = client.post(path + "/challenge", json={}).json()
        key = "synthetic-secret-" + method
        data = request | {
            "code": sms.call_args.args[1],
            "values": {
                "DOGRAH_GEMINI_MODEL": "gemini-test",
                "DOGRAH_GEMINI_API_KEY": key,
            },
        }
        r = client.post(path + "/rotate", json=data)
        assert r.is_success and key not in r.text and key not in client.get(BASE).text
        assert api.call_args.args[0] == method
        assert api.call_args.args[1] == "/model-connections/provider-connections" + (
            "/" + ref if method == "PATCH" else ""
        )
        assert api.call_args.args[2]["credentials"] == {"api_key": key}
        assert env.values()["DOGRAH_GEMINI_CONNECTION"] == ref
        assert key not in str(env.load())
        now += 65
        monkeypatch.setattr(core.time, "time", lambda current=now: current)

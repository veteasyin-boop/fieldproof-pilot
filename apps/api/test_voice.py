"""Synthetic end-to-end callbacks. No test makes a phone call."""

import secrets
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from apps.api import conversation as cv
from apps.api import dograh, live
from apps.api import main as core


@pytest.fixture
def sample(monkeypatch: pytest.MonkeyPatch) -> tuple:
    t = core.uid()
    secret = secrets.token_urlsafe()
    for k, v in {
        "TWILIO_ACCOUNT_SID": "synthetic",
        "PUBLIC_URL": "https://test.invalid",
        "TWILIO_AUTH_TOKEN": secret,
        "DOGRAH_WEBHOOK_SECRET": secret,
        "DOGRAH_AGENT_UUID": core.uid(),
        "DOGRAH_WORKFLOW_ID": "7",
        "TWILIO_HINDI_VOICE": "mock",
        "LIVE_CALLS": "1",
        "OPERATOR_APPROVED": "1",
        "STOP_CALLS": "0",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(
        live, "post", Mock(side_effect=AssertionError("External transport blocked"))
    )
    monkeypatch.setattr(
        dograh, "api", Mock(side_effect=AssertionError("External transport blocked"))
    )
    monkeypatch.setattr(core, "demo", False)
    with core.db(t) as s:
        core.seed_users(s, "Synthetic")
        p = s.save("products", {"name": "Hidden product", "messages": ["growth"]})
        m = s.save(
            "meetings", {"product_id": p["id"], "village": "Test", "date": "2026-12-01"}
        )
        f = s.save("farmers", core.phone(str(6800000000)) | {"blocked": False})
        x = s.save(
            "calls",
            live.Reservation().dial(core.uid(), "Hello")
            | {
                "at": core.time.time(),
                "cost": 0,
                "meeting": m["id"],
                "farmer": f["id"],
                "questions": ["Recall", "Understanding", "Intent"],
                "sid": core.uid(),
                "history": [],
                "turn": 0,
                "state": "dialed",
                "mode": "conversation",
                "prices": {"partial": 1, "completed": 4},
                "rubric": core.RUBRIC,
            },
        )
    return t, x, f, secret


def test_relay(sample: tuple) -> None:
    t, x, f, secret = sample
    with core.db(t) as s:
        xml = live.process(s, x, "start", {"CallSid": x["sid"]})
        assert "ConversationRelay" in xml and "Gather" not in xml
    url = cv.relay_url(t, x["id"])
    sig = RequestValidator(secret).compute_signature(url, {})
    with (
        TestClient(core.app) as client,
        client.websocket_connect(
            urlsplit(url).path, headers={"x-twilio-signature": sig}
        ) as ws,
    ):
        ws.send_json(
            {
                "type": "setup",
                "accountSid": "synthetic",
                "callSid": x["sid"],
                "sessionId": "synthetic",
            }
        )
        ws.send_json({"type": "prompt", "last": False, "voicePrompt": "जी"})
        ws.send_json({"type": "prompt", "last": True, "voicePrompt": "जी हाँ"})
        assert "Test" in ws.receive_json()["token"]
        ws.send_json({"type": "interrupt", "utteranceUntilInterrupt": "क्या आप"})
        ws.send_json(
            {"type": "prompt", "last": True, "voicePrompt": "दोबारा फोन मत करना"}
        )
        assert ws.receive_json()["type"] == "end"
    with core.db(t) as s:
        item = s.get("calls", x["id"])
        assert item["outcome"] == "opted_out" and item["interruptions"] == 1
        assert s.get("farmers", f["id"])["blocked"]


def test_dialogue(sample: tuple) -> None:
    _, x, _, _ = sample
    qs = ["Permission", "Attendance", "Recall", "Use", "Intent", "Close"]

    def speak(act: str, text: str = "sample", reply: str = "") -> tuple:
        return cv.advance(x, qs, text, cv.Decision(act=act, speech=reply), ["Hidden"])

    assert speak("explain")[0].endswith("Permission")
    assert speak("yes")[0] == "Attendance"
    assert speak("yes")[0] == "Recall"
    assert speak("repeat")[0] == "Recall"
    assert speak("answer")[0] == "Use"
    assert (
        speak("clarify", "growth", "और क्या बताया गया था?")[0] == "और क्या बताया गया था?"
    )
    assert speak("answer", "prevention")[0] == "Intent"
    assert x["history"][-1]["answer"] == "growth prevention"
    assert speak("answer")[0] == "Close"
    assert speak("question")[1] and x["outcome"] == "completed"


def test_dograh(sample: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    t, x, f, secret = sample
    transport = Mock(return_value={"workflow_run_id": 55})
    monkeypatch.setattr(dograh, "api", transport)
    with core.db(t) as s:
        x = s.save("calls", dograh.initiate(s, x | {"mode": "dograh"}, f))
    method, path, payload = transport.call_args.args
    assert method == "POST" and "/public/agent/workflow/" in path
    assert "Hidden product" not in str(payload)
    g = {
        "permission": True,
        "call_disposition": "completed",
        "attended": "no",
        "question_or_complaint": "When is the next meeting?",
    }
    data = {
        "id": 55,
        "workflow_id": 7,
        "call_type": "outbound",
        "is_completed": True,
        "initial_context": payload["initial_context"],
        "gathered_context": g,
        "cost_info": {"call_duration_seconds": 45},
    }
    transport.return_value = data
    notice = {"tenant_ref": t, "attempt_ref": x["id"], "workflow_run_id": 55}
    client = TestClient(core.app)
    path = core.P + "/webhooks/dograh/complete"
    headers = {"Authorization": "Bearer " + secret}
    assert client.post(path, json=notice).status_code == 403
    assert (
        client.post(
            path, json=notice | {"workflow_run_id": 56}, headers=headers
        ).status_code
        == 409
    )
    for _ in range(2):
        assert client.post(path, json=notice, headers=headers).is_success
    with core.db(t) as s:
        item = s.get("calls", x["id"])
        assert (
            item["cost"] == 4 and item["duration"] == 45 and len(s.rows("tickets")) == 1
        )
        live.extract(s, item)
        assert s.get("calls", x["id"])["score"] == 0


def test_opt_out_and_mismatch(sample: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    t, x, f, secret = sample
    with core.db(t) as s:
        x = s.save("calls", x | {"mode": "dograh", "workflow": 7, "run": 11})
    monkeypatch.setattr(
        dograh,
        "api",
        Mock(
            return_value={
                "workflow_id": 7,
                "id": 11,
                "call_type": "outbound",
                "initial_context": {"attempt_ref": core.uid()},
            }
        ),
    )
    with pytest.raises(HTTPException):
        dograh.sync(t, x["id"])
    notice = {"tenant_ref": t, "attempt_ref": x["id"], "workflow_run_id": 11}
    assert (
        TestClient(core.app)
        .post(
            core.P + "/webhooks/dograh/opt-out",
            json=notice,
            headers={"Authorization": "Bearer " + secret},
        )
        .is_success
    )
    with core.db(t) as s:
        assert s.get("farmers", f["id"])["blocked"]
        dograh.apply(
            s,
            s.get("calls", x["id"]),
            {
                "is_completed": True,
                "gathered_context": {"call_disposition": "completed"},
            },
        )
        assert s.get("calls", x["id"])["outcome"] == "opted_out"


@pytest.mark.parametrize(
    ("permission", "outcome", "cost"), [(False, "refused", 0), (True, "partial", 1)]
)
def test_missing_answers(
    sample: tuple, permission: bool, outcome: str, cost: int
) -> None:
    t, x, _, _ = sample
    with core.db(t) as s:
        dograh.apply(
            s,
            x,
            {
                "is_completed": True,
                "gathered_context": {
                    "permission": permission,
                    "call_disposition": "completed",
                    "attended": "yes",
                },
            },
        )
        row = s.get("calls", x["id"])
        assert row["outcome"] == outcome and row["cost"] == cost and "score" not in row


def test_agent_validation_only(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = core.uid()
    monkeypatch.setenv("DOGRAH_WORKFLOW_ID", "12")
    monkeypatch.setenv("DOGRAH_AGENT_UUID", agent)
    transport = Mock(side_effect=[{"workflow_uuid": agent}, {"is_valid": True}])
    monkeypatch.setattr(dograh, "api", transport)
    dograh.validate_agent()
    assert [v.args for v in transport.call_args_list] == [
        ("GET", "/workflow/fetch/12"),
        ("POST", "/workflow/12/validate"),
    ]


def test_artifact_allowlist() -> None:
    from contextlib import nullcontext
    from unittest.mock import patch

    redirect = Mock(
        is_redirect=True, headers={"location": "https://unlisted.invalid/archive"}
    )
    with (
        patch.object(
            dograh.httpx, "stream", return_value=nullcontext(redirect)
        ) as transport,
        pytest.raises(HTTPException),
    ):
        dograh.artifact({"public_access_token": core.uid()}, "recording")
    assert transport.call_count == 1


def test_community_conversation_override(
    sample: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    t, x, f, _ = sample
    ref = core.uid()
    monkeypatch.setenv("DOGRAH_HOSTING", "self_hosted")
    monkeypatch.setenv("DOGRAH_GEMINI_CONNECTION", ref)
    monkeypatch.setenv("DOGRAH_GEMINI_MODEL", "gemini-test")
    monkeypatch.setenv("GEMINI_API_KEY", "analysis-secret")
    transport = Mock(return_value={"workflow_run_id": 90})
    monkeypatch.setattr(dograh, "api", transport)
    with core.db(t) as s:
        dograh.initiate(s, x | {"mode": "dograh"}, f)
    payload = transport.call_args.args[2]
    assert payload["model_overrides"] == {
        "llm": {"provider_connection_uuid": ref, "settings": {"model": "gemini-test"}}
    }
    assert "analysis-secret" not in str(payload)

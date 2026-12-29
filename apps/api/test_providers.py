"""Provider contract checks with synthetic IDs. Never connect to external services."""

import hmac
import json
import secrets
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from openai import OpenAI
from twilio.request_validator import RequestValidator

from apps.api import main as core
from apps.api.main import commerce, live


def test_production_contracts(monkeypatch: pytest.MonkeyPatch) -> None:
    slug = core.uid()
    secret = secrets.token_urlsafe(32)
    t = core.uid("tenant:" + slug)
    number = str(6800000000)
    monkeypatch.setattr(core, "demo", False)
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("PUBLIC_URL", "https://mock.invalid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", secret)
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC" + core.uid().replace("-", ""))
    monkeypatch.setenv("TWILIO_HINDI_VOICE", "Mock")
    monkeypatch.setenv("OPENAI_MODEL", "synthetic")
    sms = Mock()
    monkeypatch.setattr(live, "sms", sms)
    client = TestClient(
        core.app, base_url="https://mock.invalid", headers={"X-Fieldproof": "1"}
    )
    with core.db(t) as s:
        s.save(
            "tenant",
            {
                "id": t,
                "production": True,
                "name": "Sample",
                "monthly": 250,
                "gst": 18,
                "plan": "Pilot",
            },
        )
        core.save_user(s, {"name": "Owner", "phone": number, "role": "admin"})
        invoice = commerce.issue(s, commerce.cycle())
        prod = s.save("products", {"name": "Sample", "messages": ["growth"]})
        m = s.save(
            "meetings",
            {"date": "2026-12-03", "village": "test", "product_id": prod["id"]},
        )
        f = s.save("farmers", {"blocked": False})
        x = s.save(
            "calls",
            {
                "meeting": m["id"],
                "sid": core.uid(),
                "at": core.time.time(),
                "cost": 0,
                "state": "dialed",
                "farmer": f["id"],
                "history": [],
                "turn": 0,
                "questions": ["Product", "Usage", "Intent"],
                "rubric": core.RUBRIC,
                "prices": {"completed": 4, "partial": 2},
                **live.Reservation().dial(core.uid(), "Intro"),
            },
        )
    assert client.post(core.P + "/demo/admin").status_code == 403
    login = {"tenant": slug, "phone": number}
    challenge = client.post(core.P + "/auth/otp/request", json=login).json()
    assert "mockCode" not in challenge
    r = client.post(
        core.P + "/auth/otp/verify",
        json=login | challenge | {"code": sms.call_args.args[1]},
    )
    assert "token" not in r.json() and "HttpOnly" in r.headers["set-cookie"]
    assert client.get(core.P + "/commerce").is_success
    i = invoice["id"]
    link = {
        "id": "plink_" + core.uid().replace("-", ""),
        "reference_id": i,
        "short_url": "https://example.invalid/hosted",
    }
    gateway = Mock(return_value=link)
    monkeypatch.setattr(commerce, "razor", gateway)
    assert (
        client.post(core.P + f"/invoices/{i}/checkout").json()["url"]
        == link["short_url"]
    )
    assert gateway.call_args.kwargs["data"]["amount"] == 29500

    def pay(amount: int) -> int:
        entity = link | {
            "status": "paid",
            "currency": "INR",
            "amount": 29500,
            "amount_paid": amount,
            "notes": {"tenant": t},
        }
        raw = json.dumps(
            {
                "event": "payment_link.paid",
                "payload": {"payment_link": {"entity": entity}},
            }
        ).encode()
        path = core.P + "/webhooks/razorpay"
        assert client.post(path, content=raw).status_code == 403
        return client.post(
            path,
            content=raw,
            headers={
                "X-Razorpay-Signature": hmac.digest(
                    secret.encode(), raw, "sha256"
                ).hex()
            },
        ).status_code

    assert pay(1) == 409 and pay(29500) == 200 and pay(29500) == 200
    assert client.get(core.P + "/commerce").json()["invoices"][0]["status"] == "Paid"

    def callback(stage: str, **data: str) -> str:
        target = live.url(t, x["id"], stage)
        data["CallSid"] = x["sid"]
        sig = RequestValidator(secret).compute_signature(target, data)
        assert client.post(target, data=data).status_code == 403
        resp = client.post(target, data=data, headers={"X-Twilio-Signature": sig})
        assert resp.is_success
        return resp.text

    assert "<Gather" in callback("start")
    callback("0", Digits="1")
    callback("0", Digits="1")
    callback("1", Digits="1")
    callback("2", SpeechResult="Sample")
    callback("3", SpeechResult="growth")
    callback("4", SpeechResult="Yes")
    assert "Hangup" in callback("5")
    callback("status", CallStatus="completed", CallDuration="72")
    fake = Mock(spec=OpenAI)
    fake.responses = Mock()
    fake.responses.parse.return_value = SimpleNamespace(
        output_parsed=live.Extraction(
            recall=True,
            matched=[0],
            intent="yes",
            confidence=0.9,
            evidence=["Sample", "growth"],
        )
    )
    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: fake)
    with core.db(t) as s:
        item = s.get("calls", x["id"])
        assert len(item["history"]) == 6 and item["cost"] == 4
        live.extract(s, item)
        assert s.get("calls", item["id"])["score"] == 100
        assert len(s.rows("audit", action="payment verified")) == 1

import base64
import hmac
import io
import json
import os

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from apps.api.main import (
    DEFAULT,
    IST,
    RUBRIC,
    MockVoice,
    P,
    analyze,
    app,
    db,
    dispatch,
    dt,
    eligible,
    mail,
    report,
    review,
    run_calls,
    sample,
    scope,
    score,
    seed_users,
    uid,
)

client = TestClient(app)


def test_isolation() -> None:
    t = uid()
    with db(t) as s:
        seed_users(s, "A")
        assert scope(s, s.get("users", uid("manager"))) == {
            uid("manager"),
            uid("field"),
        }
    with db(uid()) as s:
        assert not s.c.execute(
            "select * from records where tenant_id=%s", (t,)
        ).fetchall()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            s.c.execute("insert into records values (%s,%s,'users','{}')", (t, uid()))


def test_roles() -> None:
    token = client.post(P + "/demo/field").json()["token"]
    h = {"Authorization": "Bearer " + token}
    assert len(client.get(P + "/users", headers=h).json()) == 1
    assert client.post(P + "/users", json={}, headers=h).status_code == 403
    assert client.post(P + "/auth/logout", headers=h).is_success
    assert client.get(P + "/users", headers=h).status_code == 401


def session(role: str) -> dict:
    return {
        "Authorization": "Bearer " + client.post(P + "/demo/" + role).json()["token"]
    }


def draft() -> tuple:
    p = client.post(
        P + "/products",
        headers=session("admin"),
        json={"name": "Seed " + uid()[:4], "messages": ["Yield"]},
    ).json()
    h = session("field")
    b = io.BytesIO()
    Image.new("RGB", (16, 16)).save(b, "JPEG")
    data = {
        "uuid": uid(),
        "photo": "data:," + base64.b64encode(b.getvalue()).decode(),
        "lat": 26,
        "lng": 76,
        "village": "Test",
        "district": "Test",
        "date": dt.datetime.now(IST).isoformat()[:16],
        "product": p["id"],
        "attendees": [{"name": "Test", "phone": str(7000000000)}],
    }

    def send() -> dict:
        return client.post(P + "/meetings", json=data, headers=h).json()

    m = send()
    assert send()["id"] == m["id"]
    return h, m


def test_offline() -> None:
    _h, m = draft()
    with db(uid("tenant:" + os.environ["DEMO_SLUG"])) as s:
        assert len(s.rows("attendees", meeting=m["id"])) == 1
        assert eligible(s, m) == []


def test_dispatch() -> None:
    now = dt.datetime(2026, 1, 1, 10, tzinfo=IST).timestamp()
    pool = [
        {"id": str(i), "farmer": str(i), "meeting": "one", "consent": "verified"}
        for i in range(10000)
    ]
    assert sample(pool, "seed", DEFAULT) == sample(pool, "seed", DEFAULT)
    ids = set()
    for v in pool:
        history = []
        for n in range(4):
            r = dispatch(MockVoice(), v, history, now + 14400 * n, DEFAULT, "Mock")
            if not r:
                break
            assert r["provider_id"] not in ids
            ids.add(r["provider_id"])
            history.append(r)
            assert not dispatch(MockVoice(), v, history, r["at"] + 60, DEFAULT, "Mock")
        assert 1 <= len(history) <= 3
    assert not dispatch(MockVoice(), pool[0], [], now - 7200, DEFAULT, "Mock")
    assert not dispatch(
        MockVoice(), pool[0] | {"blocked": True}, [], now, DEFAULT, "Mock"
    )


def test_replay() -> None:
    _h, m = draft()
    with db(uid("tenant:" + os.environ["DEMO_SLUG"])) as s:
        x = s.save(
            "calls",
            {
                "meeting": m["id"],
                "attendee": uid(),
                "farmer": uid(),
                "at": 0,
                "duration": 60,
                "cost": 4,
                "opening": "AI",
                "provider_id": uid(),
                "outcome": "completed",
            },
        )
        analyze(s, m, x)
        r = s.get("calls", x["id"])
        assert score(r["answers"], r["rubric"]) == r["score"]
        assert (
            score(
                {
                    "attended": "yes",
                    "recall": True,
                    "understanding": 0.5,
                    "intent": "maybe",
                    "confidence": 1,
                    "evidence": [],
                },
                RUBRIC,
            )
            == 75
        )


def test_totals() -> None:
    session("admin")
    with db(uid("tenant:" + os.environ["DEMO_SLUG"])) as s:
        rows = report(s, s.get("users", uid("admin")))["meetings"]
        assert sum(m["attendees"] for m in rows) == len(s.rows("attendees"))
        assert sum(m["total"] for m in rows) == sum(
            x.get("score", 0) for x in s.rows("calls")
        )
        assert sum(x["cost"] for m in rows for x in m["calls"]) == sum(
            x["cost"] for x in s.rows("calls")
        )


def test_e2e(monkeypatch: pytest.MonkeyPatch) -> None:
    h, m = draft()
    path = P + "/meetings/" + m["id"]
    for i in range(1, 4):
        assert client.post(
            path + "/attendees",
            headers=h,
            json={"name": "Sample", "phone": str(7100000000 + i)},
        ).is_success
    people = client.get(path, headers=h).json()["attendees"]
    for v in people:
        route = P + "/attendees/" + v["id"] + "/consent/"
        otp = client.post(route + "request", json={}, headers=h).json()
        answer = {"challenge": otp["challenge"], "code": otp["mockCode"]}
        assert client.post(route + "verify", json=answer, headers=h).is_success
        assert client.post(route + "verify", json=answer, headers=h).status_code == 403
    assert client.post(path + "/submit", headers=h).is_success
    assert client.post(path + "/attendees", headers=h, json={}).status_code == 403
    monkeypatch.setattr(
        MockVoice,
        "dial",
        lambda self, i, o: {
            "provider_id": i,
            "opening": o,
            "duration": 60,
            "outcome": "completed",
        },
    )
    t = uid("tenant:" + os.environ["DEMO_SLUG"])
    with db(t) as s:
        now = (dt.datetime.now(IST) + dt.timedelta(days=1)).replace(hour=10).timestamp()
        assert run_calls(s, now) == 4
        assert run_calls(s, now) == 0
        review(s)
        mail(s, dt.date.today())
        x = s.rows("calls", meeting=m["id"])[0]
    r = client.get(P + "/dashboard", headers=h).json()
    row = next(v for v in r["meetings"] if v["id"] == m["id"])
    assert row["sample"] == 4 and row["score"] is not None and "calls" not in row
    ah = session("admin")
    assert client.get(
        P + "/calls/" + x["id"] + "/audio", headers=ah
    ).content.startswith(b"RIFF")
    assert client.get(P + "/weekly", headers=ah).content.startswith(b"%PDF")
    assert client.post(
        P + "/exports", headers=ah, json={"ids": [m["id"]], "format": "xlsx"}
    ).content.startswith(b"PK")
    secret = uid()
    monkeypatch.setenv("WEBHOOK_SECRET", secret)
    for sequence, ignored in [(2, False), (2, True), (1, True)]:
        body = json.dumps(
            {
                "sequence": sequence,
                "event": "opted_out",
                "provider_id": x["provider_id"],
                "tenant": t,
            }
        ).encode()
        assert client.post(P + "/webhooks/mock", content=body).status_code == 403
        signature = hmac.digest(secret.encode(), body, "sha256").hex()
        assert (
            client.post(
                P + "/webhooks/mock", content=body, headers={"x-signature": signature}
            ).json()["ignored"]
            == ignored
        )
    with db(t) as s:
        assert s.get("farmers", x["farmer"])["blocked"]


def test_provision() -> None:
    slug = uid()
    d = {
        "name": "Mock tenant",
        "admin": "Tester",
        "phone": str(6200000000),
        "slug": slug,
        "plan": "Basic",
        "rate": 4,
        "partial": 1,
        "gst": 18,
        "setup": 0,
        "monthly": 10,
    }
    assert (
        client.post(P + "/tenants", json=d, headers=session("admin")).status_code == 403
    )
    assert client.post(P + "/tenants", json=d, headers=session("platform")).is_success
    data = {"tenant": slug, "phone": d["phone"]}
    otp = client.post(P + "/auth/otp/request", json=data).json()
    res = client.post(
        P + "/auth/otp/verify",
        json=data | {"code": otp["mockCode"], "challenge": otp["challenge"]},
    ).json()
    h = {"Authorization": "Bearer " + res["token"]}
    assert not client.get(P + "/dashboard", headers=h).json()["meetings"]
    assert client.get(P + "/billing/2026-12", headers=h).json()["gst"] == 1.8


def test_import() -> None:
    h = session("admin")
    p = client.post(
        P + "/products", headers=h, json={"name": "Crop", "messages": ["Seed"]}
    ).json()
    row = {
        "date": dt.datetime.now(IST).isoformat()[:16],
        "district": "District",
        "village": "Village",
        "product": p["name"],
        "name": "Test",
        "phone": str(7400000000),
    }
    r = client.post(
        P + "/imports/meetings",
        headers=h,
        json={"rows": [row, row | {"phone": "bad"}]},
    ).json()
    assert r["saved"] == 1 and r["errors"][0]["row"] == 3


def test_backup_restore() -> None:
    from infra.backup import restore, snapshot

    t = uid()
    with db(t) as s:
        seed_users(s, "Backup check")
        payload = snapshot(s)
        s.c.rollback()
    assert restore(payload) == 7
    with db(t) as s:
        assert s.get("tenant", t)["name"] == "Backup check"
        assert len(s.rows("users")) == 6
    with pytest.raises(ValueError):
        restore(payload)

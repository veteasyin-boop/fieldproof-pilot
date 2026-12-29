import uuid

from fastapi.testclient import TestClient

from apps.api.main import P, app

client = TestClient(app)


def test_account() -> None:
    def signed(role: str) -> dict:
        return {
            "Authorization": "Bearer "
            + client.post(P + "/demo/" + role).json()["token"]
        }

    admin = signed("platform")
    plan = {
        "name": "Team",
        "monthly": 500,
        "gst": 18,
        "calls": 40,
        "seats": 1,
        "partial": 1,
        "rate": 2,
    }
    result = client.post(P + "/control/plans", headers=admin, json=plan)
    assert result.is_success
    p = result.json()
    slug = str(uuid.uuid4())
    d = {
        "name": "Test",
        "admin": "Owner",
        "phone": str(6900000000),
        "slug": slug,
        "plan_id": p["id"],
    }
    assert client.post(P + "/tenants", headers=admin, json=d).is_success
    login = {"tenant": slug, "phone": d["phone"]}
    otp = client.post(P + "/auth/otp/request", json=login).json()
    token = client.post(
        P + "/auth/otp/verify",
        json=login | {"code": otp["mockCode"], "challenge": otp["challenge"]},
    ).json()["token"]
    h = {"Authorization": "Bearer " + token}
    assert client.get(P + "/control", headers=h).status_code == 403
    assert (
        client.post(
            P + "/users",
            json={"name": "two", "phone": str(6900000001), "role": "field"},
            headers=h,
        ).status_code
        == 409
    )
    x = client.get(P + "/commerce", headers=h).json()
    assert x["remaining"] == 40 and x["invoices"][0]["amount"] == 59000
    path = P + "/invoices/" + x["invoices"][0]["id"] + "/checkout"
    assert client.post(path, headers=signed("admin")).status_code == 404
    assert client.post(path, headers=h).json()["status"] == "Paid"
    assert client.post(path, headers=h).status_code == 409
    v = client.post(
        P + "/control/plans",
        headers=admin,
        json=plan | {"previous": p["id"], "monthly": 800},
    ).json()
    assert (
        v["revision"] == 2
        and client.get(P + "/commerce", headers=h).json()["contract"]["monthly"] == 500
    )
    content = {"headline": "New", "body": "Test", "support": "Support"}
    assert client.post(P + "/control/content", headers=admin, json=content).is_success
    assert not client.get(P + "/site").json()["content"]
    assert client.post(
        P + "/control/content", headers=admin, json=content | {"publish": True}
    ).is_success
    assert client.get(P + "/site").json()["content"]["headline"] == "New"


def test_quota_and_suspension() -> None:
    from apps.api import main as core

    t = core.uid()
    now = core.dt.datetime(2026, 11, 9, 11, tzinfo=core.IST).timestamp()
    with core.db(t) as s:
        core.seed_users(s, "Meter")
        tenant = s.save("tenant", s.get("tenant", t) | {"calls": 1})
        m = s.save(
            "meetings",
            {
                "status": "Submitted",
                "date": "2026-11-09T10:00",
                "submitted": now,
                "seed": core.uid(),
            },
        )
        for _ in range(2):
            f = s.save("farmers", {"blocked": False})
            s.save(
                "attendees",
                {"meeting": m["id"], "farmer": f["id"], "consent": "verified"},
            )
        s.save(
            "calls",
            {
                "at": now,
                "meeting": core.uid(),
                "attendee": core.uid(),
                "farmer": core.uid(),
                "outcome": "partial",
                "cost": 1,
                "duration": 34,
            },
        )
        assert core.run_calls(s, now) == 0
        s.save("tenant", tenant | {"calls": 3, "suspended": True})
        assert core.run_calls(s, now) == 0
        s.save("tenant", tenant | {"calls": 3})
        assert core.run_calls(s, now) > 0

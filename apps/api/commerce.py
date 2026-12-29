"""Commercial accounts, closed-period usage, immutable invoices and hosted checkout."""

from __future__ import annotations

import datetime as dt
import hmac
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Annotated

import httpx
from fastapi import Header, HTTPException, Request
from pydantic import BaseModel, Field

from apps.api import provider_env

if TYPE_CHECKING:
    from apps.api import main as core

Amount = Annotated[int, Field(ge=0, le=10000000)]


class Plan(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    monthly: Amount
    setup: Amount = 0
    gst: int = Field(ge=0, le=100)
    rate: Amount
    partial: Amount
    calls: int = Field(gt=0, le=1000000)
    seats: int = Field(gt=0, le=10000)
    published: bool = True
    previous: str = ""


class Content(BaseModel):
    headline: str = Field(max_length=100)
    body: str = Field(max_length=1500)
    support: str = Field(max_length=120)
    publish: bool = False


class Assignment(BaseModel):
    plan_id: str
    suspended: bool = False


def root() -> str:
    from apps.api import main as core

    return core.uid("tenant:" + os.getenv("DEMO_SLUG", "greenfield"))


def cycle(now: float | None = None) -> str:
    from apps.api import main as core

    return dt.datetime.fromtimestamp(
        now if now is not None else time.time(), core.IST
    ).strftime("%Y-%m")


def previous(month: str) -> str:
    return (dt.date.fromisoformat(month + "-01") - dt.timedelta(days=1)).isoformat()[:7]


@contextmanager
def child(s: core.Store, t: str, creating: bool = False) -> Iterator[core.Store]:
    from apps.api import main as core

    core.check(s.t == root() and t != s.t and (creating or s.rows("directory", id=t)))
    s.c.execute(
        "select set_config('app.tenant',%s,true),pg_advisory_xact_lock(hashtext(%s))",
        (t, t),
    )
    yield core.Store(s.c, t)
    s.c.execute("select set_config('app.tenant',%s,true)", (s.t,))


def contract(p: dict) -> dict:
    return {
        k: p[k]
        for k in ("monthly", "setup", "gst", "rate", "partial", "calls", "seats")
    } | {"plan": p["name"], "plan_id": p["id"], "revision": p["revision"]}


def terms(s: core.Store) -> dict:
    t = s.get("tenant", s.t)
    return {
        "rate": 4,
        "partial": 2,
        "calls": 2000,
        "seats": 20,
        "monthly": 0,
        "setup": 0,
        "gst": 0,
        "revision": 1,
        "suspended": False,
    } | t


def stats(xs: list[dict], month: str) -> dict:
    xs = [x for x in xs if cycle(x["at"]) == month]
    return {
        "attempts": len(xs),
        "completed": sum(x["outcome"] == "completed" for x in xs),
        "partial": sum(x["outcome"] == "partial" for x in xs),
        "minutes": round(sum(x["duration"] for x in xs) / 60, 1),
        "cost": sum(x["cost"] for x in xs),
        "pending": sum(x["outcome"] == "pending" for x in xs),
    }


def issue(s: core.Store, month: str) -> dict:
    from apps.api import main as core

    t = terms(s)
    if t.get("started", month) > month or (s.t == root() and not core.demo):
        return {}
    existing = s.rows("invoices", month=month)
    if existing:
        return existing[0]
    prev = previous(month)
    usage = stats(s.rows("calls"), prev)
    if usage["pending"]:
        return {}
    setup = t["setup"] if t.get("started") == month else 0
    base = t["monthly"] + setup + usage["cost"]
    tax = base * t["gst"]
    amount = base * 100 + tax
    due = (
        dt.datetime.strptime(month + "-01", "%Y-%m-%d").replace(tzinfo=core.IST)
        + dt.timedelta(days=7)
    ).timestamp()
    return s.save(
        "invoices",
        {
            "month": month,
            "company": t["name"],
            "plan": t["plan"],
            "monthly": t["monthly"],
            "setup": setup,
            "usage": usage["cost"],
            "period": prev,
            "tax": tax,
            "amount": amount,
            "due": max(due, time.time() + 3 * 86400),
            "status": "Due" if amount else "Paid",
            "created": time.time(),
        },
    )


def overdue(s: core.Store) -> bool:
    return any(
        i["status"] == "Due" and i["due"] < time.time() for i in s.rows("invoices")
    )


def usage(s: core.Store) -> dict:
    t = terms(s)
    issue(s, cycle())
    xs = s.rows("calls")
    current = stats(xs, cycle())
    seats = sum(bool(u["active"]) and u["role"] != "platform" for u in s.rows("users"))
    used = current["completed"] + current["partial"] + current["pending"]
    return {
        "contract": t,
        "cycle": cycle(),
        "stats": current,
        "used": used,
        "remaining": max(0, t["calls"] - used),
        "seats": seats,
        "overdue": overdue(s),
        "invoices": sorted(s.rows("invoices"), key=lambda i: i["month"], reverse=True),
        "history": [
            stats(xs, m) | {"month": m}
            for m in sorted({cycle(x["at"]) for x in xs} | {cycle()})[-6:]
        ],
    }


def razor(method: str, path: str = "", data: dict | None = None) -> dict:
    from apps.api import main as core

    config = provider_env.values()
    core.check(
        not core.demo
        and all(
            config.get(k)
            for k in [
                "RAZORPAY_KEY_ID",
                "RAZORPAY_KEY_SECRET",
                "RAZORPAY_WEBHOOK_SECRET",
            ]
        ),
        "Checkout is not configured",
        503,
    )
    try:
        r = httpx.request(
            method,
            "https://api.razorpay.com/v1/payment_links/" + path,
            auth=(config["RAZORPAY_KEY_ID"], config["RAZORPAY_KEY_SECRET"]),
            json=data,
            timeout=12,
        )
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(
            502, "Unable to confirm checkout. Reconcile the reference before retrying."
        ) from exc


def settle(s: core.Store, i: dict, entity: dict) -> dict:
    from apps.api import main as core

    core.check(
        i.get("link")
        and entity.get("id") == i["link"]
        and entity.get("reference_id") == i["id"]
        and entity.get("currency") == "INR"
        and entity.get("amount") == i["amount"]
        and entity.get("amount_paid") == i["amount"]
        and entity.get("status") == "paid",
        "Payment mismatch",
        409,
    )
    if i["status"] == "Paid":
        return i
    s.audit({"id": "razorpay"}, "payment verified", i["id"])
    return s.save("invoices", i | {"status": "Paid", "paid": time.time()})


def install() -> None:
    from apps.api import main as core

    app, A, P = core.app, core.A, core.P

    @app.get(P + "/site")
    def site() -> dict:
        with core.db(root()) as s:
            return {
                "demo": core.demo,
                "content": next(iter(s.rows("published")), {}),
                "plans": [p for p in s.rows("plans") if p["published"]],
            }

    @app.get(P + "/commerce")
    def dashboard(a: tuple = A) -> dict:
        s, u, _ = a
        core.require(u, "admin")
        return usage(s)

    @app.get(P + "/control")
    def control(a: tuple = A) -> dict:
        s, u, _ = a
        core.require(u, "platform")
        accounts = []
        for d in s.rows("directory"):
            with child(s, d["id"]) as other:
                accounts.append(usage(other))
        s.audit(u, "commercial console", s.t)
        return {
            "accounts": accounts,
            "plans": s.rows("plans"),
            "draft": next(iter(s.rows("draft")), {}),
            "published": next(iter(s.rows("published")), {}),
            "audit": s.rows("audit")[-20:][::-1],
        }

    @app.post(P + "/control/plans")
    def plans(d: Plan, a: tuple = A) -> dict:
        s, u, _ = a
        core.require(u, "platform")
        rev = 1
        if d.previous:
            old = s.get("plans", d.previous)
            core.check(
                not s.rows("plans", previous=d.previous),
                "Version already superseded",
                409,
            )
            rev = old["revision"] + 1
            s.save("plans", old | {"published": False})
        p = s.save("plans", d.model_dump() | {"revision": rev})
        s.audit(u, "plan version " + str(rev), p["id"])
        return p

    @app.post(P + "/control/content")
    def content(d: Content, a: tuple = A) -> dict:
        s, u, _ = a
        core.require(u, "platform")
        copy = d.model_dump(exclude={"publish"}) | {"at": time.time()}
        s.save("draft", copy | {"id": core.uid("draft")})
        if d.publish:
            s.save("published", copy | {"id": core.uid("published")})
        s.audit(u, "publish notice" if d.publish else "save draft", s.t)
        return copy

    @app.post(P + "/control/{t}/assign")
    def assign(t: str, d: Assignment, a: tuple = A) -> dict:
        s, u, _ = a
        core.require(u, "platform")
        p = s.get("plans", d.plan_id)
        with child(s, t) as other:
            old = other.get("tenant", t)
            issue(other, cycle())
            new = other.save("tenant", old | contract(p) | {"suspended": d.suspended})
            other.audit(u, "contract " + p["id"], t)
        s.audit(u, "suspend" if d.suspended else "assign " + p["name"], t)
        return s.save("directory", new)

    @app.post(P + "/invoices/{i}/checkout")
    def checkout(i: str, a: tuple = A) -> dict:
        s, u, _ = a
        core.require(u, "admin")
        inv = s.get("invoices", i)
        core.check(inv["status"] == "Due", "Already settled", 409)
        if core.demo:
            s.audit(u, "demo payment", i)
            return s.save(
                "invoices",
                inv | {"status": "Paid", "paid": time.time(), "simulated": True},
            )
        if inv.get("link"):
            entity = razor("GET", inv["link"])
            if entity["status"] == "paid":
                return settle(s, inv, entity)
            core.check(
                entity["status"] == "created",
                "Link no longer active. Contact billing support.",
                409,
            )
            return inv
        entity = razor(
            "POST",
            data={
                "amount": inv["amount"],
                "currency": "INR",
                "reference_id": i,
                "description": "Fieldproof " + inv["month"],
                "accept_partial": False,
                "notes": {"tenant": s.t},
            },
        )
        core.check(
            entity["reference_id"] == i
            and re.fullmatch("plink_[A-Za-z0-9]+", entity["id"])
            and entity["short_url"].startswith("https://"),
            "Invalid checkout response",
            502,
        )
        s.audit(u, "checkout created", i)
        return s.save(
            "invoices", inv | {"link": entity["id"], "url": entity["short_url"]}
        )

    @app.post(P + "/webhooks/razorpay")
    async def paid(request: Request, x_razorpay_signature: str = Header("")) -> dict:
        secret = provider_env.values().get("RAZORPAY_WEBHOOK_SECRET")
        core.check(
            not core.demo
            and secret
            and hmac.compare_digest(
                hmac.digest(secret.encode(), await request.body(), "sha256").hex(),
                x_razorpay_signature,
            )
        )
        event = await request.json()
        if event["event"] != "payment_link.paid":
            return {"ignored": True}
        e = event["payload"]["payment_link"]["entity"]
        with core.db(e["notes"]["tenant"]) as s:
            settle(s, s.get("invoices", e["reference_id"]), e)
        return {"ok": True}

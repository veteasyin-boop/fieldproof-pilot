import base64
import csv
import datetime as dt
import hmac
import io
import math
import os
import random
import re
import secrets
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from email.message import EmailMessage
from typing import Literal, Protocol
from zipfile import ZipFile

import openpyxl
import psycopg
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from PIL import Image
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from reportlab.pdfgen import canvas

from apps.api import commerce, conversation, dograh, integrations, live
from apps.api.speech import render

load_dotenv()
app = FastAPI()
P = "/api/v1"
demo = os.getenv("DEMO") == "1"
if demo == (os.getenv("APP_ENV") == "production"):
    raise RuntimeError("Use DEMO=1 locally or APP_ENV=production with DEMO=0")
key = os.environ["SECRET"].encode()
cipher = Fernet(key)
roles = ["admin", "manager", "field", "viewer", "qa", "platform"]


def check(ok: object, msg: str = "Access denied", status: int = 403) -> None:
    if not ok:
        raise HTTPException(status, msg)


@app.exception_handler(RequestValidationError)
async def invalid(request: object, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Invalid input"}, 422)


@app.exception_handler(psycopg.IntegrityError)
async def conflict(request: object, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Duplicate record"}, 409)


def uid(s: str = "") -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, s) if s else uuid.uuid4())


def digest(s: str) -> str:
    return hmac.digest(key, s.encode(), "sha256").hex()


def phone(s: str) -> dict:
    s = re.sub(r"^\+91", "", str(s).strip())
    check(re.fullmatch("[6-9][0-9]{9}", s), "Enter a 10-digit Indian mobile", 422)
    return {
        "hash": digest("+91" + s),
        "encrypted": cipher.encrypt(("+91" + s).encode()).decode(),
        "mobile": "••••••" + s[-4:],
    }


class Store:
    def __init__(self, c: psycopg.Connection, t: str) -> None:
        self.c = c
        self.t = t

    def rows(self, k: str, **q: object) -> list[dict]:
        return [
            r[0]
            for r in self.c.execute(
                "select data from records where tenant_id=%s and kind=%s and data @> %s order by created_at,id",
                (self.t, k, Jsonb(q)),
            )
        ]

    def get(self, k: str, i: str) -> dict:
        r = self.c.execute(
            "select data from records where tenant_id=%s and kind=%s and id::text=%s",
            (self.t, k, i),
        ).fetchone()
        check(r, "Record unavailable", 404)
        return r[0]

    def save(self, k: str, d: dict) -> dict:
        d.setdefault("id", uid())
        r = self.c.execute(
            "insert into records(tenant_id,id,kind,data) values(%s,%s,%s,%s) on conflict(tenant_id,id) do update set data=excluded.data,updated_at=now() where records.kind=excluded.kind returning id",
            (self.t, d["id"], k, Jsonb(d)),
        ).fetchone()
        check(r, "ID conflict", 409)
        return d

    def audit(self, u: dict, action: str, target: str) -> None:
        self.save(
            "audit",
            {"actor": u["id"], "action": action, "target": target, "time": time.time()},
        )


@contextmanager
def db(t: str) -> Iterator[Store]:
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        if (
            demo
            and c.execute("select to_regclass('fieldproof_production')").fetchone()[0]
        ):
            raise RuntimeError("Cannot run demo services on a production database")
        c.execute(
            "select set_config('app.tenant',%s,true),pg_advisory_xact_lock(hashtext(%s))",
            (t, t),
        )
        yield Store(c, t)


def public(d: dict) -> dict:
    return {k: v for k, v in d.items() if k not in ("hash", "encrypted", "secret")}


def scope(s: Store, u: dict) -> set[str]:
    users = s.rows("users")
    if u["role"] in ["admin", "viewer"]:
        return {v["id"] for v in users}
    ids = {u["id"]}
    if u["role"] == "manager":
        while more := {v["id"] for v in users if v.get("manager") in ids} - ids:
            ids |= more
    return ids


def require(u: dict, *allowed: str) -> None:
    check(u["role"] in allowed)


def auth(request: Request, authorization: str = Header("")) -> Iterator[tuple]:
    token = (
        authorization.removeprefix("Bearer ")
        if demo
        else request.cookies.get("__Host-session", "")
    )
    if not demo:
        check(request.headers.get("X-Fieldproof") == "1")
    check("." in token, "Sign in", 401)
    t = token.split(".")[0]
    check(re.fullmatch("[0-9a-f-]{36}", t), "Invalid session", 401)
    with db(t) as s:
        sessions = s.rows("sessions", hash=digest(token))
        check(sessions and sessions[0]["expires"] > time.time(), "Session expired", 401)
        u = s.get("users", sessions[0]["user"])
        check(u["active"])
        yield s, u, sessions[0]


A = Depends(auth)


def login(s: Store, u: dict) -> dict:
    check(u["active"])
    token = s.t + "." + secrets.token_urlsafe(32)
    s.save(
        "sessions",
        {"user": u["id"], "hash": digest(token), "expires": time.time() + 28800},
    )
    return {
        "token": token,
        "tenant_id": s.t,
        "user": public(u),
        "company": s.get("tenant", s.t)["name"],
    }


def issue_session(s: Store, u: dict, response: Response) -> dict:
    result = login(s, u)
    if not demo:
        response.set_cookie(
            "__Host-session",
            result.pop("token"),
            secure=True,
            httponly=True,
            samesite="strict",
            max_age=28800,
        )
    return result


class OTPProvider(Protocol):
    def send(self, s: Store, target: str) -> dict: ...
    def verify(self, s: Store, target: str, d: dict) -> None: ...


class MockOTP:
    def send(self, s: Store, target: str) -> dict:
        now = time.time()
        old = s.rows("otp", target=target)
        check(sum(x["expires"] > now for x in old) < 5, "Try again later", 429)
        for x in old:
            if not x["used"]:
                s.save("otp", x | {"used": True})
        code = str(secrets.randbelow(900000) + 100000)
        item = s.save(
            "otp",
            {
                "target": target,
                "hash": digest(code),
                "expires": now + 300,
                "used": False,
                "tries": 0,
            },
        )
        return {"challenge": item["id"], "mockCode": code}

    def verify(self, s: Store, target: str, d: dict) -> None:
        x = s.get("otp", d.get("challenge", ""))
        check(
            x["target"] == target
            and not x["used"]
            and x["tries"] < 5
            and x["expires"] > time.time(),
            "Request a new code",
        )
        if not hmac.compare_digest(digest(str(d.get("code"))), x["hash"]):
            s.save("otp", x | {"tries": x["tries"] + 1})
            s.c.commit()
            check(False, "Incorrect code")
        s.save("otp", x | {"used": True})


otp: OTPProvider = MockOTP()


def deliver(s: Store, target: str, person: dict) -> dict:
    result = otp.send(s, target)
    if not demo:
        live.sms(person["encrypted"], result.pop("mockCode"))
    return result


@app.post(P + "/auth/otp/{step}")
def signin(step: str, d: dict, response: Response) -> dict:
    with db(uid("tenant:" + d.get("tenant", "greenfield"))) as s:
        users = s.rows("users", hash=phone(d.get("phone", ""))["hash"])
        check(users and users[0]["active"])
        if not demo:
            check(s.get("tenant", s.t).get("production"), "Production account required")
        u = users[0]
        if step == "request":
            return deliver(s, u["id"], u)
        check(step == "verify")
        otp.verify(s, u["id"], d)
        return issue_session(s, u, response)


@app.post(P + "/auth/logout")
@app.post(P + "/auth/refresh")
def renew(request: Request, response: Response, a: tuple = A) -> dict:
    s, u, x = a
    s.save("sessions", x | {"expires": 0})
    if request.url.path.endswith("refresh"):
        return issue_session(s, u, response)
    response.delete_cookie(
        "__Host-session", secure=True, httponly=True, samesite="strict"
    )
    return {}


@app.get(P + "/users")
def users(a: tuple = A, offset: int = 0, limit: int = 100) -> list:
    s, u, _ = a
    ids = scope(s, u)
    return [public(v) for v in s.rows("users") if v["id"] in ids][
        offset : offset + limit
    ]


def save_user(s: Store, d: dict, i: str = "") -> dict:
    v = s.get("users", i) if i else {"active": True, "id": uid()}
    check(v.get("role") != "platform")
    if d.get("phone"):
        v.update(phone(d["phone"]))
    v.update(
        {k: d[k] for k in ("name", "role", "manager", "email", "active") if k in d}
    )
    check(
        v.get("role") in roles[:-1] and v.get("name") and v.get("hash"),
        "Invalid user",
        422,
    )
    if v.get("email"):
        check(
            re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", v["email"]),
            "Invalid email",
            422,
        )
    if v.get("role") not in ["admin", "manager"]:
        check(
            not s.rows("users", manager=v["id"]), "Reassign direct reports first", 422
        )
    parent = v.get("manager")
    seen = {v["id"]}
    while parent:
        check(parent not in seen, "Hierarchy cycle", 422)
        seen.add(parent)
        manager = s.get("users", parent)
        check(manager["role"] in ["admin", "manager"])
        parent = manager.get("manager")
    if v["active"] and not s.rows("users", id=v["id"], active=True):
        check(
            len(s.rows("users", active=True)) < commerce.terms(s)["seats"],
            "Seat limit reached",
            409,
        )
    return public(s.save("users", v))


@app.post(P + "/users")
@app.patch(P + "/users/{i}")
def user(d: dict, i: str = "", a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "admin")
    check(i != u["id"])
    v = save_user(s, d, i)
    s.audit(u, "user", v["id"])
    return v


@app.post(P + "/users/import")
def import_users(d: list[dict], a: tuple = A) -> list:
    s, u, _ = a
    require(u, "admin")
    return [save_user(s, x) for x in d]


def seed_users(s: Store, name: str) -> None:
    s.save("tenant", {"id": s.t, "name": name, "plan": "Pilot"})
    for role, n in zip(
        roles,
        [
            "Ananya Rao",
            "Arjun Singh",
            "Vikram Patel",
            "Mira Joshi",
            "Dev Shah",
            "Platform admin",
        ],
    ):
        s.save(
            "users",
            dict(
                id=uid(role),
                name=n,
                role=role,
                active=True,
                manager=uid("manager") if role == "field" else None,
                **phone(str(6000000000 + roles.index(role))),
            ),
        )


@app.post(P + "/demo/{role}")
def enter(role: str) -> dict:
    check(demo and role in roles)
    with db(uid("tenant:" + os.getenv("DEMO_SLUG", "greenfield"))) as s:
        if not s.rows("tenant"):
            seed_users(s, "Greenfield Agri")
        return login(s, s.get("users", uid(role)))


def visible(s: Store, u: dict) -> list:
    ids = scope(s, u)
    if u["role"] == "qa":
        assigned = {x["meeting"] for x in s.rows("flags", reviewer=u["id"])}
        return [m for m in s.rows("meetings") if m["id"] in assigned]
    return [m for m in s.rows("meetings") if m["owner"] in ids]


def meeting(s: Store, u: dict, i: str) -> dict:
    m = s.get("meetings", i)
    check(
        m["owner"] in scope(s, u)
        or (u["role"] == "qa" and s.rows("flags", meeting=i, reviewer=u["id"]))
    )
    return m


@app.get(P + "/products")
def products(a: tuple = A, offset: int = 0, limit: int = 100) -> list:
    return a[0].rows("products")[offset : offset + limit]


@app.post(P + "/products")
@app.put(P + "/products/{i}/key-messages")
def product(d: dict, i: str = "", a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "admin")
    p = s.get("products", i) if i else {"name": d.get("name"), "version": 0}
    check(p["name"] and d.get("messages"), "Name and messages required", 422)
    return s.save(
        "products",
        p
        | {
            "messages": d["messages"],
            "version": p["version"] + 1,
            "aliases": d.get("aliases", []),
        },
    )


def add(s: Store, m: dict, d: dict) -> dict:
    check(m["status"] == "Draft", "Meeting locked")
    ph = phone(d.get("phone", ""))
    f = next(iter(s.rows("farmers", hash=ph["hash"])), None)
    if not f:
        f = s.save(
            "farmers",
            dict(
                name=d.get("name", ""),
                language=d.get("language", "Hindi"),
                blocked=False,
                **ph,
            ),
        )
    old = s.rows("attendees", farmer=f["id"], meeting=m["id"])
    if old:
        return old[0]
    return s.save(
        "attendees",
        {
            "meeting": m["id"],
            "farmer": f["id"],
            "name": f["name"],
            "mobile": f["mobile"],
            "consent": "pending",
            "added": time.time(),
        },
    )


def eligible(s: Store, m: dict) -> list:
    return [
        v
        for v in s.rows("attendees", meeting=m["id"])
        if v["consent"] == "verified" and not s.get("farmers", v["farmer"])["blocked"]
    ]


def safe_meeting(m: dict, u: dict) -> dict:
    return {
        k: v
        for k, v in m.items()
        if k not in ("seed", "selection") or u["role"] == "admin"
    }


@app.get(P + "/meetings")
def meetings(a: tuple = A, offset: int = 0, limit: int = 100) -> list:
    return [safe_meeting(m, a[1]) for m in visible(*a[:2])[offset : offset + limit]]


@app.get(P + "/meetings/{i}")
def detail(i: str, a: tuple = A) -> dict:
    s, u, _ = a
    m = meeting(s, u, i)
    return safe_meeting(m, u) | {
        "attendees": s.rows("attendees", meeting=i) if u["role"] != "qa" else [],
        "photos": s.rows("photos", meeting=i),
        "link": s.rows("links", meeting=i)[0]["id"]
        if m["status"] == "Draft" and u["role"] in ["admin", "field"]
        else "",
    }


@app.post(P + "/meetings")
def capture(d: dict, a: tuple = A, idempotency_key: str = Header("")) -> dict:
    s, u, _ = a
    require(u, "field", "admin")
    i = uid(u["id"] + (idempotency_key or d.get("uuid") or uid()))
    if s.rows("meetings", id=i):
        return safe_meeting(meeting(s, u, i), u)
    p = s.get("products", d.get("product", ""))
    check(
        all(d.get(x) for x in ["village", "district", "date", "photo"]),
        "Complete all fields",
        422,
    )
    try:
        lat = float(d["lat"])
        lng = float(d["lng"])
        if not (abs(lat) <= 90 and abs(lng) <= 180):
            raise ValueError
        dt.datetime.fromisoformat(d["date"])
        raw = base64.b64decode(d["photo"].split(",")[1], validate=True)
        if len(raw) >= 4000000:
            raise ValueError
        img = Image.open(io.BytesIO(raw))
        img.thumbnail((1100, 1100))
        img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, "JPEG")
        gray = img.convert("L").resize((8, 8))
        avg = sum(gray.get_flattened_data()) / 64
        phash = "".join(str(int(v > avg)) for v in gray.get_flattened_data())
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        Image.DecompressionBombError,
    ) as exc:
        raise HTTPException(422, "Valid date, GPS and photo required") from exc
    m = s.save(
        "meetings",
        {
            "id": i,
            "village": d["village"],
            "district": d["district"],
            "state": d.get("state", ""),
            "date": d["date"],
            "product": p["name"],
            "product_id": p["id"],
            "additional_products": [
                s.get("products", v)["name"] for v in d.get("extra", []) if v != p["id"]
            ],
            "executive": u["name"],
            "owner": u["id"],
            "lat": lat,
            "lng": lng,
            "status": "Draft",
        },
    )
    s.save(
        "photos",
        {
            "meeting": i,
            "phash": phash,
            "url": "data:image/jpeg;base64,"
            + base64.b64encode(out.getvalue()).decode(),
        },
    )
    s.save("links", {"meeting": i})
    for v in d.get("attendees", []):
        add(s, m, v)
    return m


@app.post(P + "/meetings/{i}/attendees")
def attendee(i: str, d: dict, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "field", "admin")
    return add(s, meeting(s, u, i), d)


@app.post(P + "/register/{t}/{link}")
def register(t: str, link: str, d: dict) -> dict:
    with db(t) as s:
        m = s.get("meetings", s.get("links", link)["meeting"])
        add(s, m, d)
        return {"ok": True}


@app.post(P + "/attendees/{i}/consent/{step}")
def consent(i: str, step: str, d: dict, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "field", "admin")
    v = s.get("attendees", i)
    meeting(s, u, v["meeting"])
    f = s.get("farmers", v["farmer"])
    if step == "withdraw":
        s.save("farmers", f | {"blocked": True})
        for c in s.rows("consents", farmer=f["id"]):
            s.save("consents", c | {"withdrawn": time.time()})
        for x in s.rows("attendees", farmer=f["id"]):
            s.save("attendees", x | {"consent": "withdrawn"})
        return {}
    check(not f["blocked"], "Calls blocked")
    if step == "request":
        return deliver(s, i, f)
    check(step == "verify")
    otp.verify(s, i, d)
    s.save(
        "consents",
        {
            "farmer": f["id"],
            "attendee": i,
            "method": "mock OTP",
            "version": 1,
            "captured": time.time(),
        },
    )
    return s.save("attendees", v | {"consent": "verified"})


@app.post(P + "/meetings/{i}/submit")
def submit(i: str, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "field", "admin")
    m = meeting(s, u, i)
    check(s.rows("attendees", meeting=i), "Add an attendee first", 422)
    if m["status"] == "Draft":
        s.audit(u, "submit", i)
        m = s.save(
            "meetings",
            m
            | {
                "status": "Submitted",
                "submitted": time.time(),
                "seed": uid(),
                "campaign": config(s)["name"],
            },
        )
    return safe_meeting(m, u)


IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DEFAULT = {
    "name": "Meeting verification",
    "mode": "Fixed",
    "value": 5,
    "start": 9,
    "end": 20,
    "days": 7,
    "budget": 5000,
    "active": True,
    "rate": 4,
    "partial": 2,
}


def config(s: Store) -> dict:
    return next(iter(s.rows("campaigns")), DEFAULT)


@app.get(P + "/campaigns")
def campaigns(a: tuple = A) -> list:
    require(a[1], "admin", "viewer")
    return [config(a[0])]


@app.post(P + "/campaigns")
def campaign(d: dict, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "admin")
    c = config(s).copy()
    for k in ["value", "start", "end", "days", "budget"]:
        if k in d:
            c[k] = int(d[k])
    check(
        0 <= c["start"] < c["end"] <= 24
        and min(c[k] for k in ["budget", "days", "value", "rate", "partial"]) >= 0,
        "Invalid settings",
        422,
    )
    if "rubric" in d:
        weights = {k: int(d["rubric"][k]) for k in RUBRIC}
        check(
            sum(weights.values()) == 100 and min(weights.values()) >= 0,
            "Weights must total 100",
            422,
        )
        c["rubric"] = weights
    if "questions" in d:
        qs = d["questions"].strip().splitlines()
        check(len(qs) == 3 and all(q.strip() for q in qs), "Enter three questions", 422)
        c.update(questions=qs, script_version=uid())
    if "threshold" in d:
        threshold = float(d["threshold"])
        check(0 <= threshold <= 1, "Invalid confidence", 422)
        c["threshold"] = threshold
    check(
        d.get("mode", c["mode"]) in ["Fixed", "Percentage", "All"],
        "Invalid sampling mode",
        422,
    )
    c.update(mode=d.get("mode", c["mode"]), name=d.get("name", c["name"]))
    return s.save("campaigns", c)


@app.post(P + "/campaigns/{i}/{action}")
def toggle(i: str, action: str, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "admin")
    return s.save("campaigns", s.get("campaigns", i) | {"active": action == "start"})


def sample(pool: list, seed: str, c: dict) -> tuple:
    n = len(pool)
    size = {
        "Fixed": c["value"],
        "Percentage": math.ceil(n * c["value"] / 100),
        "All": n,
    }[c["mode"]]
    return random.Random(seed).sample(sorted(pool, key=lambda x: x["id"]), n), min(
        n, size
    )


class VoiceProvider(Protocol):
    def dial(self, attempt: str, opening: str) -> dict: ...


class MockVoice:
    def dial(self, attempt: str, opening: str) -> dict:
        outcome = random.Random(attempt).choices(
            [
                "completed",
                "partial",
                "no_answer",
                "busy",
                "switched_off",
                "wrong_number",
                "refused",
                "opted_out",
                "failed",
            ],
            weights=[72, 6, 10, 4, 2, 2, 2, 1, 1],
        )[0]
        return {
            "provider_id": attempt,
            "opening": opening,
            "outcome": outcome,
            "duration": 75
            if outcome == "completed"
            else 30
            if outcome == "partial"
            else 0,
        }


def dispatch(
    provider: VoiceProvider, v: dict, history: list, now: float, c: dict, company: str
) -> dict:
    if (
        not c["active"]
        or os.getenv("STOP_CALLS") == "1"
        or v["consent"] != "verified"
        or v.get("blocked")
    ):
        return {}
    if not c["start"] <= dt.datetime.fromtimestamp(now, IST).hour < c["end"]:
        return {}
    if (
        len(history) >= 3
        or history
        and (
            now - history[-1]["at"] < 14400
            or history[-1]["outcome"]
            not in ["busy", "failed", "no_answer", "switched_off"]
        )
    ):
        return {}
    attempt = uid(v["id"] + ":" + str(len(history)))
    r = provider.dial(
        attempt,
        f"नमस्ते, मैं {company} की तरफ़ से AI सहायक बोल रहा हूँ। यह कॉल रिकॉर्ड हो रही है। क्या एक मिनट बात कर सकते हैं?",
    )
    return r | {
        "at": now,
        "attendee": v["id"],
        "meeting": v["meeting"],
        "farmer": v["farmer"],
        "cost": c["rate"]
        if r["outcome"] == "completed"
        else c["partial"]
        if r["outcome"] == "partial"
        else 0,
    }


def run_calls(s: Store, now: float) -> int:
    if not demo and (not live.enabled() or not s.get("tenant", s.t).get("production")):
        return 0
    contract = commerce.terms(s)
    if contract["suspended"] or commerce.overdue(s):
        return 0
    c = config(s) | {"rate": contract["rate"], "partial": contract["partial"]}
    calls = s.rows("calls")
    month = commerce.stats(calls, commerce.cycle(now))
    available = (
        contract["calls"] - month["completed"] - month["partial"] - month["pending"]
    )
    count = 0
    today = dt.datetime.fromtimestamp(now, IST).date()
    spent = sum(
        x["cost"]
        for x in calls
        if dt.datetime.fromtimestamp(x["at"], IST).date() == today
    )
    if not demo:
        pending = [x for x in calls if x["outcome"] == "pending"]
        available = min(
            available, max(0, int(os.getenv("CONCURRENCY", "2")) - len(pending))
        )
        spent += sum(max(x["prices"].values()) for x in pending)
    for m in s.rows("meetings", status="Submitted"):
        held = dt.datetime.fromisoformat(m["date"]).replace(tzinfo=IST).timestamp()
        if now < held:
            continue
        if now - min(held, m["submitted"]) > 72 * 3600:
            s.save("meetings", m | {"status": "Closed"})
            continue
        pool, target = sample(eligible(s, m), m["seed"], c)
        done = sum(
            x["meeting"] == m["id"] and x["outcome"] == "completed" for x in calls
        )
        reserved = done
        for v in pool:
            if (
                available <= 0
                or reserved >= target
                or spent + max(c["rate"], c["partial"]) > c["budget"]
            ):
                break
            hist = sorted(
                [x for x in calls if x["attendee"] == v["id"]], key=lambda x: x["at"]
            )
            if not hist and any(
                x["farmer"] == v["farmer"] and now - x["at"] < 86400 * c["days"]
                for x in calls
            ):
                continue
            r = dispatch(
                MockVoice() if demo else live.Reservation(),
                v,
                hist,
                now,
                c,
                s.get("tenant", s.t)["name"],
            )
            if r:
                if not demo:
                    r.update(
                        mode=os.getenv("VOICE_PROVIDER", "twilio"),
                        questions=c.get(
                            "questions",
                            [
                                "किस उत्पाद के बारे में बताया गया था?",
                                "उसका उपयोग क्या है?",
                                "क्या आप इसे इस्तेमाल करेंगे?",
                            ],
                        ),
                        rubric=c.get("rubric", RUBRIC),
                        prices={"completed": c["rate"], "partial": c["partial"]},
                    )
                    spent += max(c["rate"], c["partial"])
                s.save("calls", r)
                calls.append(r)
                available -= int(r["outcome"] in ["completed", "partial", "pending"])
                hist.append(r)
                count += 1
                spent += r["cost"]
                if r["outcome"] == "opted_out":
                    s.save("farmers", s.get("farmers", v["farmer"]) | {"blocked": True})
                if r["outcome"] == "completed":
                    done += 1
                    reserved += 1
            if (
                not hist
                or hist[-1]["outcome"] == "pending"
                or len(hist) < 3
                and hist[-1]["outcome"]
                in ["busy", "failed", "no_answer", "switched_off"]
            ):
                reserved += 1
        if (
            target
            and done >= target
            and not s.rows("attendees", meeting=m["id"], consent="pending")
        ):
            s.save("meetings", m | {"status": "Closed"})
    return count


class Answers(BaseModel):
    attended: Literal["yes", "no", "unsure"]
    recall: bool
    understanding: float = Field(ge=0, le=1)
    intent: Literal["yes", "maybe", "no"]
    confidence: float = Field(ge=0, le=1)
    evidence: list[str]


RUBRIC = {"attended": 25, "recall": 25, "understanding": 30, "intent": 20}


def score(d: dict, rubric: dict) -> float:
    a = Answers(**d)
    return round(
        rubric["attended"] * {"yes": 1, "no": 0, "unsure": 0.4}[a.attended]
        + (
            0
            if a.attended == "no"
            else rubric["recall"] * a.recall
            + rubric["understanding"] * a.understanding
            + rubric["intent"] * {"yes": 1, "maybe": 0.5, "no": 0}[a.intent]
        ),
        1,
    )


def flag(s: Store, m: dict, kind: str, evidence: str, call: str = "") -> None:
    if s.rows("flags", meeting=m["id"], kind=kind, call=call):
        return
    reviewers = s.rows("users", role="qa")
    s.save(
        "flags",
        {
            "meeting": m["id"],
            "kind": kind,
            "evidence": evidence,
            "call": call,
            "status": "Open",
            "reviewer": reviewers[0]["id"] if reviewers else "",
        },
    )


class Extractor(Protocol):
    def extract(self, lines: list[str], product: dict, confidence: float) -> dict: ...


class MockExtractor:
    """Parse only the fixed speaker turns emitted by the mock."""

    def extract(self, lines: list[str], product: dict, confidence: float) -> dict:
        attendance = {"हाँ": "yes", "नहीं": "no"}.get(lines[3], "unsure")
        evidence = lines[3:-2:2]
        named, understanding, intent = (
            evidence[1:] if len(evidence) == 4 else ("", "", "")
        )
        messages = product["messages"]
        return Answers(
            attended=attendance,
            recall=named in [product["name"], *product.get("aliases", [])],
            intent={"हाँ": "yes", "शायद": "maybe"}.get(intent, "no"),
            understanding=sum(m in understanding.split(", ") for m in messages)
            / max(1, len(messages)),
            confidence=confidence,
            evidence=evidence,
        ).model_dump()


def analyze(s: Store, m: dict, x: dict) -> None:
    if x["outcome"] != "completed" or "score" in x:
        return
    if not demo:
        return live.analyze(s, x)
    rng = random.Random(x["provider_id"])
    att = rng.choices(["yes", "unsure", "no"], [91, 5, 4])[0]
    recall = rng.random() < 0.89 and att != "no"
    intent = rng.choice(["yes", "yes", "maybe", "no"]) if att != "no" else "no"
    product = s.get("products", m["product_id"])
    messages = product["messages"]
    campaign = config(s)
    known = rng.sample(messages, rng.randint(0, len(messages))) if att != "no" else []
    evidence = [{"yes": "हाँ", "no": "नहीं", "unsure": "याद नहीं"}[att]]
    lines = [
        x["opening"],
        "हाँ",
        f"क्या आप {m['date'][:10]} को {m['village']} में हुई किसान मीटिंग में थे?",
        evidence[0],
    ]
    if att != "no":
        evidence.extend(
            [
                m["product"] if recall else "याद नहीं",
                ", ".join(known) or "याद नहीं",
                {"yes": "हाँ", "maybe": "शायद", "no": "नहीं"}[intent],
            ]
        )
        for q, v in zip(
            campaign.get("questions")
            or [
                "किस उत्पाद के बारे में बताया गया था?",
                "उसका उपयोग क्या है?",
                "क्या आप इसे इस्तेमाल करेंगे?",
            ],
            evidence[1:],
        ):
            lines.extend([q, v])
    complaint = rng.random() < 0.025
    lines.extend(["कोई सवाल या शिकायत?", "पैकेट खराब था" if complaint else "नहीं, धन्यवाद"])
    answers = MockExtractor().extract(lines, product, round(rng.uniform(0.67, 1), 2))
    rubric = campaign.get("rubric", RUBRIC)
    s.save(
        "calls",
        x
        | {
            "answers": answers,
            "script_version": campaign.get("script_version", "v1"),
            "messages": messages,
            "product_version": product["version"],
            "transcript": lines,
            "rubric": rubric,
            "version": uid(str(rubric)),
            "score": score(answers, rubric),
        },
    )
    if answers["confidence"] < campaign.get("threshold", 0.7):
        flag(s, m, "Low confidence", str(answers["confidence"]), x["id"])
    if complaint:
        s.save(
            "tickets",
            {"meeting": m["id"], "call": x["id"], "text": lines[-1], "status": "Open"},
        )


def review(s: Store) -> None:
    ms = {m["id"]: m for m in s.rows("meetings")}
    previous = {}
    for m in sorted(ms.values(), key=lambda m: m["date"]):
        if "lat" not in m:
            continue
        last = previous.get(m["owner"])
        previous[m["owner"]] = m
        if last:
            duration = (
                abs(
                    (
                        dt.datetime.fromisoformat(m["date"]).replace(tzinfo=None)
                        - dt.datetime.fromisoformat(last["date"]).replace(tzinfo=None)
                    ).total_seconds()
                )
                / 3600
            )
            distance = 111 * math.hypot(
                m["lat"] - last["lat"],
                (m["lng"] - last["lng"]) * math.cos(math.radians(m["lat"])),
            )
            if distance > max(2, duration * 150):
                flag(
                    s,
                    m,
                    "Impossible travel",
                    f"{distance:.1f} km in {duration * 60:.0f} min",
                )
    photos = {}
    for p in s.rows("photos"):
        if p["phash"] in photos:
            flag(s, ms[p["meeting"]], "Photo reused", ms[photos[p["phash"]]]["village"])
        photos[p["phash"]] = p["meeting"]
    staff = {u["hash"] for u in s.rows("users")}
    farmers = {f["id"]: f for f in s.rows("farmers")}
    from collections import Counter, defaultdict

    attendees = s.rows("attendees")
    freq = Counter(v["farmer"] for v in attendees)
    times = defaultdict(list)
    for v in attendees:
        m = ms[v["meeting"]]
        times[m["id"]].append(v["added"])
        if freq[v["farmer"]] >= 4:
            flag(s, m, "Repeat attendee", v["mobile"])
        if farmers[v["farmer"]]["hash"] in staff:
            flag(s, m, "Staff number", v["mobile"])
    for i, values in times.items():
        values.sort()
        if any(b - a < 5 for a, b in zip(values, values[9:])):
            flag(s, ms[i], "Bulk registration", "10 within five seconds")
    groups = defaultdict(list)
    for x in s.rows("calls"):
        analyze(s, ms[x["meeting"]], x)
        groups[x["meeting"]].append(x)
    for i, xs in groups.items():
        n = sum(x.get("answers", {}).get("attended") == "no" for x in xs)
        if n >= 2:
            flag(s, ms[i], "Attendance disputed", f"{n} denials")
        if (
            len(xs) >= 3
            and sum(x["outcome"] == "wrong_number" for x in xs) / len(xs) > 0.25
        ):
            flag(s, ms[i], "Wrong numbers", "Over 25%")


def accessible(s: Store, u: dict, k: str) -> list:
    require(u, "admin", "viewer", "qa", "manager")
    ids = {m["id"] for m in visible(s, u)}
    data = [x for x in s.rows(k) if x["meeting"] in ids]
    if u["role"] == "qa":
        flags = s.rows("flags", reviewer=u["id"])
        return (
            flags
            if k == "flags"
            else [x for x in data if x["id"] in {f["call"] for f in flags}]
        )
    return data


@app.get(P + "/calls")
def calls(a: tuple = A, offset: int = 0, limit: int = 100) -> list:
    return accessible(*a[:2], "calls")[offset : offset + limit]


@app.get(P + "/flags")
def flags(a: tuple = A, offset: int = 0, limit: int = 100) -> list:
    return accessible(*a[:2], "flags")[offset : offset + limit]


@app.get(P + "/calls/{i}")
def call(i: str, a: tuple = A) -> dict:
    for x in accessible(*a[:2], "calls"):
        if x["id"] == i:
            return x
    raise HTTPException(404, "Unavailable")


@app.post(P + "/calls/{i}/override")
def override(i: str, d: dict, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "qa", "admin")
    x = call(i, a)
    check(
        "score" in x and d.get("note", "").strip() and 0 <= float(d["score"]) <= 100,
        "Score and reason required",
        422,
    )
    s.audit(u, f"Override {x['score']} → {d['score']} {d['note']}", i)
    return s.save(
        "calls",
        x
        | {
            "original": x.get("original", x["score"]),
            "score": float(d["score"]),
            "reason": d["note"],
        },
    )


@app.post(P + "/flags/{i}/resolve")
def resolve(i: str, d: dict, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "qa", "manager", "admin")
    f = s.get("flags", i)
    check(f in accessible(s, u, "flags"))
    check(
        d.get("note", "").strip() and d.get("status") in ["Confirmed", "Dismissed"],
        "Review note required",
        422,
    )
    s.audit(u, "resolve", i)
    return s.save("flags", f | {"note": d["note"], "status": d["status"]})


def report(s: Store, u: dict) -> dict:
    ms = visible(s, u)
    ids = {m["id"] for m in ms}
    from collections import Counter, defaultdict

    groups = defaultdict(list)
    for x in s.rows("calls"):
        if x["meeting"] in ids:
            groups[x["meeting"]].append(x)
    counts = Counter(v["meeting"] for v in s.rows("attendees"))
    for m in ms:
        xs = groups[m["id"]]
        scored = [x for x in xs if "score" in x]
        reached = {
            x["attendee"]
            for x in xs
            if x["outcome"] in ["completed", "partial", "refused", "opted_out"]
        }
        m.update(
            attendees=counts[m["id"]],
            attempted=len({x["attendee"] for x in xs}),
            reached=len(reached),
            confirmed=sum(x["answers"]["attended"] == "yes" for x in scored),
            total=sum(x["score"] for x in scored),
            sample=len(scored),
            score=round(sum(x["score"] for x in scored) / len(scored), 1)
            if len(scored) >= 3
            else None,
        )
        m.setdefault("campaign", "Meeting verification")
        m.pop("seed", None)
        if u["role"] not in ("field", "qa"):
            m["calls"] = [
                {
                    k: x[k]
                    for k in ("id", "at", "outcome", "cost", "duration", "score")
                    if k in x
                }
                for x in xs
            ]
    return {
        "tenant": s.get("tenant", s.t) if u["role"] == "admin" else {},
        "meetings": sorted(ms, key=lambda x: x["date"], reverse=True),
        "flags": accessible(s, u, "flags") if u["role"] != "field" else [],
        "tickets": [v for v in s.rows("tickets") if v["meeting"] in ids]
        if u["role"] in ["admin", "manager", "viewer"]
        else [],
        "products": s.rows("products"),
        "campaign": config(s) if u["role"] == "admin" else {},
        "users": users((s, u, None)),
    }


@app.get(P + "/dashboard")
def dashboard(a: tuple = A) -> dict:
    return report(*a[:2])


@app.post(P + "/exports")
def export(d: dict, a: tuple = A) -> Response:
    s, u, _ = a
    require(u, "admin", "viewer")
    rows = report(s, u)["meetings"]
    keys = [
        "date",
        "village",
        "district",
        "executive",
        "product",
        "attendees",
        "reached",
        "attempted",
        "score",
        "sample",
        "status",
    ]
    table = [keys] + [
        [
            (
                "'" + m[k]
                if isinstance(m[k], str) and m[k].startswith(("=", "+", "-", "@"))
                else m[k]
            )
            for k in keys
        ]
        for m in rows
        if m["id"] in d["ids"]
    ]
    s.audit(u, "export", str(len(table) - 1))
    if d["format"] == "xlsx":
        book = openpyxl.Workbook()
        for row in table:
            book.active.append(row)
        b = io.BytesIO()
        book.save(b)
        return Response(
            b.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    out = io.StringIO()
    csv.writer(out).writerows(table)
    return Response(out.getvalue(), media_type="text/csv")


@app.get(P + "/calls/{i}/audio")
def playback(i: str, a: tuple = A) -> Response:
    s, u, _ = a
    x = call(i, a)
    s.audit(u, "playback", i)
    if x.get("mode") == "dograh":
        content, mime = dograh.playback(x)
        return Response(content, media_type=mime, headers={"Cache-Control": "no-store"})
    check("transcript" in x)
    return Response(
        render(x["transcript"]) if demo else live.audio(x),
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


@app.post(P + "/imports/preview")
def preview(d: dict, a: tuple = A) -> list:
    require(a[1], "admin")
    try:
        raw = base64.b64decode(d["content"].split(",")[1], validate=True)
        if len(raw) > 3000000:
            raise ValueError
        if d["xlsx"]:
            with ZipFile(io.BytesIO(raw)) as z:
                if sum(v.file_size for v in z.infolist()) > 12000000:
                    raise ValueError
            sheet = openpyxl.load_workbook(
                io.BytesIO(raw), read_only=True, data_only=True
            ).active
            rows = sheet.iter_rows(
                max_col=min(sheet.max_column or 30, 30), values_only=True
            )
        else:
            rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
        result = []
        for row in rows:
            if len(result) > 500 or len(row) > 30:
                raise ValueError
            result.append([str(v or "").strip() for v in row])
        if len(result) < 2:
            raise ValueError
        return result
    except Exception:  # noqa: BLE001 - malformed workbooks have multiple parser error types
        raise HTTPException(
            422, "Use a CSV or XLSX with headers, up to 500 rows and 30 columns"
        )


@app.post(P + "/imports/meetings")
def history(d: dict, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "admin")
    errors = []
    saved = 0
    check(len(d["rows"]) <= 500, "Limit 500 rows", 422)
    for n, row in enumerate(d["rows"], 2):
        try:
            with s.c.transaction():
                check(
                    all(
                        row.get(k)
                        for k in [
                            "village",
                            "district",
                            "product",
                            "date",
                            "phone",
                            "name",
                        ]
                    ),
                    "Missing field",
                    422,
                )
                products = s.rows("products", name=row["product"])
                check(products, "Unknown product", 422)
                p = products[0]
                when = dt.datetime.fromisoformat(row["date"]).isoformat()[:16]
                i = uid("|".join([s.t, when, row["village"], row["district"], p["id"]]))
                m = next(iter(s.rows("meetings", id=i)), None)
                if not m:
                    m = s.save(
                        "meetings",
                        {
                            "id": i,
                            "village": row["village"],
                            "district": row["district"],
                            "state": row.get("state", ""),
                            "date": when,
                            "product": p["name"],
                            "product_id": p["id"],
                            "owner": u["id"],
                            "executive": u["name"],
                            "status": "Draft",
                            "historical": True,
                        },
                    )
                    s.save("links", {"meeting": i})
                v = add(s, m, row)
                if (
                    d.get("basis", "").strip()
                    and v["consent"] == "pending"
                    and not s.get("farmers", v["farmer"])["blocked"]
                ):
                    s.save(
                        "consents",
                        {
                            "method": "declaration",
                            "basis": d["basis"],
                            "farmer": v["farmer"],
                            "attendee": v["id"],
                            "captured": time.time(),
                            "version": 1,
                        },
                    )
                    s.save("attendees", v | {"consent": "verified"})
                saved += 1
        except (HTTPException, ValueError, KeyError) as err:
            errors.append(
                {"row": n, "error": getattr(err, "detail", "Invalid date or mapping")}
            )
    s.audit(u, "import", str(saved))
    return {"saved": saved, "errors": errors}


@app.get(P + "/tenants")
def tenants(a: tuple = A) -> list:
    s, u, _ = a
    require(u, "platform")
    s.audit(u, "list tenants", s.t)
    return s.rows("directory")


@app.post(P + "/tenants")
def provision(d: dict, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "platform")
    slug = d.get("slug", "")
    check(
        re.fullmatch("[a-z0-9-]{3,40}", slug) and uid("tenant:" + slug) != s.t,
        "Invalid or reserved slug",
        422,
    )
    t = uid("tenant:" + slug)
    if d.get("plan_id"):
        plan = s.get("plans", d["plan_id"])
        check(plan["published"], "Select a published plan", 422)
        terms = commerce.contract(plan)
    else:
        check(demo, "Select a plan", 422)
        terms = {
            k: d[k] for k in ("monthly", "setup", "gst", "plan", "rate", "partial")
        }
    check(d.get("admin") and d.get("name"), "Administrator and company required", 422)
    with commerce.child(s, t, creating=True) as child:
        check(not child.rows("tenant"), "Slug already registered", 409)
        tenant = child.save(
            "tenant",
            terms
            | {
                "id": t,
                "production": not demo,
                "name": d["name"],
                "slug": slug,
                "started": commerce.cycle(),
            },
        )
        save_user(
            child,
            {
                "name": d["admin"],
                "role": "admin",
                "phone": d["phone"],
                "email": d.get("email", ""),
            },
        )
        child.save("campaigns", config(child).copy())
        commerce.issue(child, commerce.cycle())
        child.audit(u, "provision", t)
    s.audit(u, "provision", t)
    return s.save("directory", tenant)


@app.post(P + "/webhooks/mock")
async def webhook(request: Request, x_signature: str = Header("")) -> dict:
    check(demo)
    secret = os.getenv("WEBHOOK_SECRET")
    check(
        secret
        and hmac.compare_digest(
            hmac.digest(secret.encode(), await request.body(), "sha256").hex(),
            x_signature,
        )
    )
    d = await request.json()
    with db(str(uuid.UUID(d["tenant"]))) as s:
        rows = s.rows("calls", provider_id=d["provider_id"])
        check(rows, "Unknown call", 404)
        x = rows[0]
        if d["sequence"] <= x.get("sequence", -1):
            return {"ignored": True}
        if d["event"] == "opted_out":
            s.save("farmers", s.get("farmers", x["farmer"]) | {"blocked": True})
        s.save("calls", x | {"sequence": d["sequence"], "provider_event": d["event"]})
        return {"ignored": False}


def weekly(s: Store, u: dict, end: dt.date) -> bytes:
    start = end - dt.timedelta(days=6)
    ms = [
        m for m in report(s, u)["meetings"] if str(start) <= m["date"][:10] <= str(end)
    ]
    out = io.BytesIO()
    pdf = canvas.Canvas(out)
    pdf.setTitle("Fieldproof weekly verification")
    pdf.setFillColorRGB(0.07, 0.27, 0.2)
    pdf.rect(0, 698, 596, 146, fill=1, stroke=0)
    pdf.setFillColorRGB(1, 1, 1)
    pdf.setFont("Helvetica-Bold", 22)
    pdf.drawString(48, 778, "Fieldproof   /   Weekly verification")
    pdf.setFont("Helvetica", 13)
    pdf.drawString(
        48, 740, f"{start} through {end}   |   {s.get('tenant', s.t)['name']}"
    )

    def total(k: str) -> float:
        return sum(m[k] for m in ms)

    n = total("sample")
    attempts = total("attempted")
    values = [
        ("Meetings", len(ms)),
        ("Attendees", total("attendees")),
        ("Scored calls", n),
        ("Reach rate", f"{total('reached') / attempts:.1%}" if attempts else "-"),
        ("Attendance confirmed", total("confirmed")),
        ("Mean score", round(total("total") / n, 1) if n >= 3 else "Insufficient data"),
    ]
    pdf.setFillColorRGB(0.07, 0.27, 0.2)
    for i, (k, v) in enumerate(values):
        pdf.drawString(48, 640 - i * 52, k)
        pdf.drawRightString(544, 640 - i * 52, str(v))
    pdf.save()
    return out.getvalue()


def mail(s: Store, end: dt.date) -> None:
    for u in s.rows("users", role="admin", active=True):
        if s.rows("outbox", week=str(end), user=u["id"]):
            continue
        if not demo and (os.getenv("LIVE_MAIL") != "1" or not u.get("email")):
            continue
        message = EmailMessage()
        message["Subject"] = "Weekly verification " + str(end)
        message["To"] = "admin@example.invalid" if demo else u["email"]
        if not demo:
            message["From"] = os.environ["SMTP_FROM"]
        message.set_content("Weekly meeting verification summary attached.")
        message.add_attachment(
            weekly(s, u, end),
            maintype="application",
            subtype="pdf",
            filename="summary.pdf",
        )
        s.save(
            "outbox",
            {
                "week": str(end),
                "user": u["id"],
                "recipient": str(message["To"]),
                "status": "mock" if demo else "queued",
                "eml": base64.b64encode(message.as_bytes()).decode(),
            },
        )
        s.audit(u, "weekly mock email" if demo else "queue weekly report", str(end))


@app.get(P + "/weekly")
def pdf_report(a: tuple = A) -> Response:
    s, u, _ = a
    require(u, "admin", "viewer")
    s.audit(u, "export", "weekly")
    return Response(
        weekly(s, u, dt.datetime.now(IST).date()), media_type="application/pdf"
    )


@app.get(P + "/billing/{month}")
def statement(month: str, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "admin")
    t = s.get("tenant", s.t)
    xs = [
        x
        for x in s.rows("calls")
        if dt.datetime.fromtimestamp(x["at"], IST).strftime("%Y-%m") == month
    ]
    fees = t.get("monthly", 0) + (t.get("setup", 0) if t.get("started") == month else 0)
    base = sum(x["cost"] for x in xs) + fees
    return {
        "minutes": round(sum(x["duration"] for x in xs) / 60, 2),
        "fees": fees,
        "subtotal": base,
        "gst": round(base * t.get("gst", 0) / 100, 2),
        "items": [
            {
                "type": k,
                "count": sum(x["outcome"] == k for x in xs),
                "amount": sum(x["cost"] for x in xs if x["outcome"] == k),
            }
            for k in ["completed", "partial"]
        ],
    }


@app.post(P + "/tickets/{i}/close")
def close_ticket(i: str, a: tuple = A) -> dict:
    s, u, _ = a
    require(u, "manager", "admin")
    t = s.get("tickets", i)
    meeting(s, u, t["meeting"])
    s.audit(u, "close ticket", i)
    return s.save("tickets", t | {"status": "Closed"})


@app.get(P + "/health")
def health() -> dict:
    with db(commerce.root()) as s:
        tenant = s.get("tenant", s.t)
        check(demo or tenant.get("production"), "Provisioning required", 503)
        return {
            "status": "ok",
            "mode": "demo" if demo else "production",
            "calling": live.enabled(),
            "voice_provider": "mock" if demo else os.getenv("VOICE_PROVIDER", "twilio"),
        }


commerce.install()
live.install()
conversation.install()
dograh.install()
integrations.install()

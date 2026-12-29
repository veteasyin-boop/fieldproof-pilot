"""Dograh Community and Cloud outbound calls. Only the worker can dial. Callbacks never supply scores."""

from __future__ import annotations

import hmac
import logging
import os
import re
import time
import uuid
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx
from fastapi import Header, HTTPException
from pydantic import BaseModel, PositiveInt

from apps.api import live, provider_env

if TYPE_CHECKING:
    from apps.api.main import Store

CLOUD_ORIGIN = "https://api.dograh.com"


def origin() -> str:
    """A deployment chooses one destination. Never fall back on self-host errors."""
    mode = os.getenv("DOGRAH_HOSTING", "cloud")
    target = os.getenv("DOGRAH_API_ORIGIN", "").rstrip("/")
    if mode == "cloud" and not target:
        return CLOUD_ORIGIN
    if mode != "self_hosted" or not re.fullmatch(
        r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", target
    ):
        raise ValueError("Set DOGRAH_HOSTING and a server-only DOGRAH_API_ORIGIN")
    parts = urlsplit(target)
    if (
        not parts.hostname
        or parts.hostname.rstrip(".") == "api.dograh.com"
        or parts.port == 0
    ):
        raise ValueError("Invalid Dograh Community origin")
    if parts.scheme != "https" and parts.hostname != "127.0.0.1":
        raise ValueError("Dograh requires HTTPS outside loopback")
    return target


def community_health() -> dict:
    if os.getenv("DOGRAH_HOSTING") != "self_hosted":
        raise ValueError("Select self_hosted to check a Community server")
    response = httpx.get(
        origin() + "/api/v1/health", timeout=8, follow_redirects=False, trust_env=False
    )
    response.raise_for_status()
    data = response.json()
    if (
        not isinstance(data, dict)
        or data.get("status") != "ok"
        or data.get("deployment_mode") != "oss"
        or data.get("edition") != "community"
    ):
        raise ValueError("Expected a healthy Dograh Community API")
    return {"edition": "community", "version": str(data.get("version", "unknown"))[:40]}


log = logging.getLogger(__name__)


def api(
    method: str,
    path: str,
    body: dict | None = None,
    *,
    config: dict[str, str] | None = None,
) -> dict:
    if config is None:
        config = provider_env.values()
    try:
        r = httpx.request(
            method,
            origin() + "/api/v1" + path,
            follow_redirects=False,
            trust_env=False,
            headers={"X-API-Key": config["DOGRAH_API_KEY"]},
            json=body,
            timeout=12,
        )
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, dict):
            raise TypeError
        return data
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(
            502, "Dograh request failed. Check the run in Dograh before retrying."
        ) from exc


def validate_agent(config: dict[str, str] | None = None) -> None:
    if config is None:
        config = provider_env.values()
    workflow = int(config["DOGRAH_WORKFLOW_ID"])
    agent = api("GET", f"/workflow/fetch/{workflow}", config=config)
    if str(agent.get("workflow_uuid")) != str(uuid.UUID(config["DOGRAH_AGENT_UUID"])):
        raise ValueError("Agent UUID does not match workflow ID")
    if (
        api("POST", f"/workflow/{workflow}/validate", config=config).get("is_valid")
        is not True
    ):
        raise ValueError("Fix validation errors in Dograh before publishing")


def initiate(s: Store, x: dict, f: dict) -> dict:
    from apps.api import main as core

    core.check(live.enabled() and x["mode"] == "dograh" and not f["blocked"])
    m = s.get("meetings", x["meeting"])
    config = provider_env.values()
    agent = str(uuid.UUID(config["DOGRAH_AGENT_UUID"]))
    workflow = int(config["DOGRAH_WORKFLOW_ID"])
    # Deliberately exclude product, expected messages, previous scores and internal user data.
    context = {
        "tenant_ref": s.t,
        "attempt_ref": x["id"],
        "company": s.get("tenant", s.t)["name"],
        "meeting_date": m["date"][:10],
        "village": m["village"],
        "language": f.get("language", "Hindi"),
    }
    body = {
        "phone_number": core.cipher.decrypt(f["encrypted"].encode()).decode(),
        "initial_context": context,
    }
    if os.getenv("DOGRAH_HOSTING") == "self_hosted" and config.get(
        "DOGRAH_GEMINI_CONNECTION"
    ):
        body["model_overrides"] = {
            "llm": {
                "provider_connection_uuid": str(
                    uuid.UUID(config["DOGRAH_GEMINI_CONNECTION"])
                ),
                "settings": {"model": config["DOGRAH_GEMINI_MODEL"]},
            }
        }
    for key in ("telephony_configuration_id", "from_phone_number_id"):
        value = os.getenv("DOGRAH_" + key.upper())
        if value:
            body[key] = int(value)
    result = api("POST", "/public/agent/workflow/" + agent, body, config=config)
    run = result["workflow_run_id"]
    core.check(type(run) is int and run > 0, "Invalid Dograh run", 502)
    return x | {
        "state": "dialed",
        "workflow": workflow,
        "run": run,
        "turn": 0,
        "history": [],
    }


def read(x: dict) -> dict:
    from apps.api import main as core

    result = api("GET", f"/workflow/{x['workflow']}/runs/{x['run']}")
    context = result.get("initial_context") or {}
    core.check(
        result.get("id") == x["run"]
        and result.get("workflow_id") == x["workflow"]
        and result.get("call_type") == "outbound"
        and context.get("attempt_ref") == x["id"],
        "Unmatched Dograh run",
        409,
    )
    return result


def artifact(run: dict, kind: str) -> tuple[bytes, str]:
    from apps.api import main as core

    token = str(uuid.UUID(run["public_access_token"]))
    base = origin()
    allowed = {
        h.strip().lower()
        for h in os.getenv("DOGRAH_MEDIA_HOSTS", "").split(",")
        if h.strip()
    }
    url = f"{base}/api/v1/public/download/workflow/{token}/{kind}"
    for _ in range(3):
        parsed = urlsplit(url)
        core.check(
            (
                f"{parsed.scheme}://{parsed.netloc}" == base
                or (
                    parsed.scheme == "https"
                    and parsed.hostname in allowed
                    and parsed.port in (None, 443)
                )
            )
            and parsed.username is None
            and parsed.password is None
            and not parsed.fragment,
            "Check trusted Dograh media hosts",
            502,
        )
        with httpx.stream(
            "GET", url, timeout=12, follow_redirects=False, trust_env=False
        ) as r:
            if r.is_redirect:
                url = r.headers["location"]
                continue
            core.check(r.is_success, "Artifact unavailable", 502)
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf.extend(chunk)
                core.check(
                    len(buf) < (25000000 if kind == "recording" else 500000),
                    "Artifact too large",
                    502,
                )
            return bytes(buf), r.headers.get("content-type", "").split(";")[0]
    raise HTTPException(502, "Too many redirects")


def playback(x: dict) -> tuple[bytes, str]:
    from apps.api import main as core

    core.check(
        not core.demo and time.time() - x["at"] < 90 * 86400,
        "Recording unavailable",
        404,
    )
    try:
        audio, mime = artifact(read(x), "recording")
        return audio, mime if mime.startswith("audio/") else "audio/wav"
    except (ValueError, KeyError, httpx.HTTPError) as exc:
        raise HTTPException(502, "Recording unavailable") from exc


def block(s: Store, x: dict) -> None:
    f = s.get("farmers", x["farmer"])
    if not f["blocked"]:
        s.save("farmers", f | {"blocked": True})
        s.audit({"id": "dograh"}, "voice opt-out", x["id"])
    if x["outcome"] == "pending":
        s.save("calls", x | {"do_not_call": True})


def apply(s: Store, x: dict, run: dict) -> None:
    from apps.api import main as core

    if x["outcome"] != "pending" or run.get("is_completed") is not True:
        return
    g = run.get("gathered_context") or {}
    code = (
        str(g.get("call_disposition") or g.get("call_status", ""))
        .lower()
        .replace("-", "_")
    )
    status = {
        "do_not_call": "opted_out",
        "voicemail_detected": "no_answer",
        "callback_requested": "refused",
    }.get(code, code)
    if x.get("do_not_call") or g.get("opt_out") is True or status == "opted_out":
        block(s, x)
        status = "opted_out"
    elif status not in (
        "completed",
        "partial",
        "no_answer",
        "busy",
        "switched_off",
        "wrong_number",
        "refused",
        "failed",
    ):
        status = "failed"
        core.flag(
            s,
            s.get("meetings", x["meeting"]),
            "Unknown Dograh disposition",
            code[:90],
            x["id"],
        )

    def value(k: str) -> str:
        return str(g.get(k) or "").strip()[:2000]

    attendance = {"yes": "1", "no": "2", "unsure": "3"}.get(value("attended").lower())
    answers = [value(k) for k in ("recall", "understanding", "intent")]
    complaint = value("question_or_complaint")
    if complaint and complaint.lower() not in ("none", "null", "no", "नहीं"):
        s.save(
            "tickets",
            {
                "meeting": x["meeting"],
                "call": x["id"],
                "text": complaint,
                "status": "Open",
            },
        )
    if status in ("completed", "partial") and g.get("permission") is not True:
        status = "refused"
    if status == "completed" and (
        not attendance or attendance != "2" and not all(answers)
    ):
        status = "partial"
        core.flag(
            s,
            s.get("meetings", x["meeting"]),
            "Incomplete Dograh extraction",
            "Check answers",
            x["id"],
        )
    if status == "completed":
        x["history"] = [
            {"turn": i, "answer": a}
            for i, a in enumerate(["1", attendance, *answers, complaint])
        ]
    x["duration"] = max(
        0, int(float((run.get("cost_info") or {}).get("call_duration_seconds") or 0))
    )
    x["provider_answers"] = {
        "attendance": value("attended"),
        "recall": answers[0],
        "understanding": answers[1],
        "intent": answers[2],
    }
    x["turn"] = 5 if status == "completed" else 0
    live.finish(x, status)
    s.save("calls", x)


def sync(t: str, i: str, run_id: int | None = None) -> None:
    from apps.api import main as core

    with core.db(t) as s:
        x = s.get("calls", i)
        core.check(
            x.get("mode") == "dograh"
            and x.get("run")
            and (run_id is None or x["run"] == run_id),
            "Unmatched attempt",
            409,
        )
        if x["outcome"] != "pending":
            return
    result = read(x)
    core.check(result["initial_context"].get("tenant_ref") == t)
    with core.db(t) as s:
        apply(s, s.get("calls", i), result)


def poll(t: str) -> None:
    from apps.api import main as core

    if core.demo or not provider_env.values().get("DOGRAH_API_KEY"):
        return
    with core.db(t) as s:
        ids = [
            x["id"]
            for x in s.rows("calls", mode="dograh", state="dialed", outcome="pending")
        ]
    for i in ids:
        try:
            sync(t, i)
        except (HTTPException, ValueError, TypeError, KeyError):
            log.warning("Dograh result pending %s", i)


class Notice(BaseModel):
    tenant_ref: uuid.UUID
    attempt_ref: uuid.UUID
    workflow_run_id: PositiveInt


def install() -> None:
    from apps.api import main as core

    @core.app.post(core.P + "/webhooks/dograh/{action}")
    def callback(action: str, d: Notice, authorization: str = Header("")) -> dict:
        secret = provider_env.values().get("DOGRAH_WEBHOOK_SECRET")
        core.check(
            not core.demo
            and secret
            and hmac.compare_digest(authorization, "Bearer " + secret)
        )
        t, i = str(d.tenant_ref), str(d.attempt_ref)
        if action == "complete":
            sync(t, i, d.workflow_run_id)
        elif action == "opt-out":
            with core.db(t) as s:
                x = s.get("calls", i)
                core.check(
                    x.get("mode") == "dograh" and x.get("run") == d.workflow_run_id
                )
                block(s, x)
        else:
            raise HTTPException(404, "Unknown action")
        return {"ok": True}

    @core.app.get(core.P + "/calls/{i}/transcript")
    def transcript(i: str, a: tuple = core.A) -> dict:
        x = core.call(i, a)
        core.check(not core.demo and x.get("mode") == "dograh")
        try:
            raw, _ = artifact(read(x), "transcript")
        except (ValueError, KeyError, httpx.HTTPError) as exc:
            raise HTTPException(502, "Transcript unavailable") from exc
        a[0].audit(a[1], "transcript", i)
        return {"text": raw.decode("utf-8", errors="replace")}

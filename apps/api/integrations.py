"""Write-only, OTP-protected provider administration."""

from __future__ import annotations

import os
import secrets
import time
from typing import TYPE_CHECKING

import httpx
from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from apps.api import commerce, dograh, dograh_setup, live
from apps.api import provider_env as env

if TYPE_CHECKING:
    from apps.api.main import Store


class Rotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    challenge: str = Field(max_length=36)
    code: SecretStr
    create_agent: bool = False
    values: dict[str, SecretStr] = Field(min_length=1, max_length=4)


def owner(a: tuple) -> tuple[Store, dict, dict]:
    from apps.api import main as core

    s, u, session = a
    core.require(u, "platform")
    core.check(s.t == commerce.root())
    if not core.demo:
        tenant = s.get("tenant", s.t)
        core.check(
            tenant.get("production")
            and tenant.get("key_check") == core.digest("fieldproof owner")
        )
    return s, u, session


def editing(a: tuple, request: Request, group: str) -> tuple[Store, dict, dict]:
    from apps.api import main as core

    s, u, session = owner(a)
    core.check(not core.demo and env.managed(), "Key changes are disabled")
    core.check(group in env.GROUPS, "Unknown provider", 404)
    if group == "dograh_gemini":
        core.check(os.getenv("DOGRAH_HOSTING") == "self_hosted", "Community required")
    origin = os.getenv("PUBLIC_URL", "")
    core.check(
        origin.startswith("https://") and request.headers.get("origin") == origin
    )
    core.check(
        request.headers.get("content-type", "").split(";")[0] == "application/json"
    )
    return s, u, session


def install() -> None:
    from apps.api import main as core

    prefix = core.P + "/control/integrations"

    @core.app.exception_handler(env.Unavailable)
    async def unavailable(request: Request, exc: env.Unavailable) -> JSONResponse:
        return JSONResponse(
            {
                "detail": "Provider settings unavailable. Contact the server administrator."
            },
            503,
            headers={"Cache-Control": "no-store"},
        )

    @core.app.get(prefix)
    def status(response: Response, a: tuple = core.A) -> dict:
        s, u, _ = owner(a)
        response.headers["Cache-Control"] = "no-store"
        configured = {} if core.demo else env.values()
        community = not core.demo and os.getenv("DOGRAH_HOSTING") == "self_hosted"
        latest = {
            x["target"]: x["time"]
            for x in s.rows("audit", action="provider credentials updated")
        }
        s.audit(u, "view integration status", s.t)
        return {
            "demo": core.demo,
            "editable": not core.demo
            and env.managed()
            and os.getenv("LIVE_SMS") == "1",
            "calling": live.enabled(),
            "community": community,
            "voice": "mock" if core.demo else os.getenv("VOICE_PROVIDER", "twilio"),
            "llm": "mock" if core.demo else os.getenv("LLM_PROVIDER", "openai"),
            "providers": [
                {
                    "id": group,
                    "updated": latest.get(group),
                    "fields": {
                        name: bool(
                            configured.get(
                                "DOGRAH_GEMINI_CONNECTION"
                                if name == "DOGRAH_GEMINI_API_KEY"
                                else name
                            )
                        )
                        for name in fields
                    },
                }
                for group, fields in env.GROUPS.items()
                if group != "dograh_gemini" or community
            ],
        }

    @core.app.post(prefix + "/{group}/challenge")
    def challenge(group: str, request: Request, a: tuple = core.A) -> dict:
        from apps.api import main as core

        s, u, session = editing(a, request, group)
        revision, _ = env.load()
        target = "provider:" + u["id"]
        old = s.rows("otp", target=target)
        core.check(
            not any(x["expires"] > time.time() + 240 for x in old),
            "Wait one minute before requesting another code",
            429,
        )
        issued = core.deliver(s, target, u)
        item = s.get("otp", issued["challenge"])
        s.save(
            "otp",
            item | {"group": group, "session": session["id"], "revision": revision},
        )
        s.audit(u, "provider confirmation requested", group)
        return {"challenge": item["id"]}

    @core.app.post(prefix + "/{group}/rotate")
    def rotate(group: str, d: Rotation, request: Request, a: tuple = core.A) -> dict:
        from apps.api import main as core

        s, u, session = editing(a, request, group)
        item = s.get("otp", d.challenge)
        core.check(
            item.get("session") == session["id"] and item.get("group") == group,
            "Request a new code",
        )
        revision, overrides = env.load()
        core.check(
            item["revision"] == revision, "Settings changed. Request a new code", 409
        )
        changes = {name: value.get_secret_value() for name, value in d.values.items()}
        current = env.effective(overrides)
        if group == "dograh_gemini":
            core.check(
                not live.enabled()
                and all(current.get(k) for k in env.GROUPS["dograh"]),
                "Connect Dograh and turn off calling first",
                409,
            )
        if d.create_agent:
            core.check(
                group == "dograh"
                and os.getenv("DOGRAH_HOSTING") == "self_hosted"
                and not live.enabled()
                and set(changes) == {"DOGRAH_API_KEY"}
                and not any(current.get(k) for k in env.GROUPS["dograh"]),
                "Use a new Community installation with calls disabled",
                409,
            )
            changes["DOGRAH_WEBHOOK_SECRET"] = secrets.token_urlsafe(36)
        try:
            env.validate(group, changes, current, create_agent=d.create_agent)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        core.otp.verify(
            s,
            "provider:" + u["id"],
            {"challenge": d.challenge, "code": d.code.get_secret_value()},
        )
        if d.create_agent:
            try:
                changes.update(dograh_setup.create(changes, os.environ["PUBLIC_URL"]))
                env.validate(group, changes, current)
                dograh.validate_agent(changes)
            except (
                HTTPException,
                KeyError,
                TypeError,
                ValueError,
                httpx.HTTPError,
                OSError,
            ):
                raise HTTPException(
                    502,
                    "Setup incomplete. Check Community credentials, tools and drafts before retrying. No keys were saved.",
                ) from None
            s.audit(u, "created Community workflow", group)
        if group == "dograh_gemini" and "DOGRAH_GEMINI_API_KEY" in changes:
            try:
                changes["DOGRAH_GEMINI_CONNECTION"] = dograh_setup.voice_connection(
                    current, changes.pop("DOGRAH_GEMINI_API_KEY")
                )
            except (HTTPException, KeyError, ValueError, TypeError, httpx.HTTPError):
                raise HTTPException(
                    502,
                    "Check the Google key and provider connection in Dograh before retrying.",
                ) from None
        s.audit(u, "provider credentials updated", group)
        env.save(overrides | changes)
        return {"updated": group}

    @core.app.post(prefix + "/dograh/health")
    def health(request: Request, a: tuple = core.A) -> dict:
        editing(a, request, "dograh")
        try:
            return dograh.community_health()
        except (ValueError, httpx.HTTPError):
            raise HTTPException(
                502, "Check the configured Community API and its deployment mode"
            ) from None

    @core.app.post(prefix + "/dograh/validate")
    def validate(request: Request, a: tuple = core.A) -> dict:
        s, u, _ = editing(a, request, "dograh")
        try:
            dograh.validate_agent()
        except (HTTPException, KeyError, ValueError, TypeError):
            raise HTTPException(
                422, "Check Dograh credentials, workflow ID, agent UUID and graph"
            ) from None
        s.audit(u, "validated Dograh workflow", "dograh")
        return {"valid": True}

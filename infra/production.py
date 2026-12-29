"""Validate live configuration, initialize the platform owner and never seed demo records."""

import os
import re
from pathlib import Path

import psycopg
from cryptography.fernet import Fernet
from dotenv import load_dotenv

from apps.api import provider_env


def validate() -> None:
    if os.getenv("APP_ENV") != "production" or os.getenv("DEMO") != "0":
        raise SystemExit("Production requires APP_ENV=production and DEMO=0")
    env = dict(os.environ) | provider_env.values()
    keys = [
        "DATABASE_URL",
        "SECRET",
        "PLATFORM_PHONE",
        "DEMO_SLUG",
        "PUBLIC_URL",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_SMS_FROM",
        "OTP_TEMPLATE",
    ]
    billing = provider_env.GROUPS["razorpay"]
    if not provider_env.managed() or any(env.get(k) for k in billing):
        keys.extend(billing)
    provider = os.getenv("VOICE_PROVIDER", "twilio")
    if provider not in ("dograh", "conversation", "twilio"):
        raise SystemExit("Unknown VOICE_PROVIDER")
    if provider == "dograh":
        from apps.api.dograh import origin

        origin()
    llm = os.getenv("LLM_PROVIDER", "openai")
    if llm not in ("openai", "gemini"):
        raise SystemExit("Unknown LLM_PROVIDER")
    if os.getenv("LIVE_CALLS") == "1":
        keys.extend(
            [
                *(
                    [
                        "DOGRAH_API_KEY",
                        "DOGRAH_AGENT_UUID",
                        "DOGRAH_WORKFLOW_ID",
                        "DOGRAH_WEBHOOK_SECRET",
                    ]
                    if provider == "dograh"
                    else ["TWILIO_VOICE_FROM", "TWILIO_HINDI_VOICE"]
                ),
                f"{llm.upper()}_API_KEY",
                f"{llm.upper()}_MODEL",
            ]
        )
        if os.getenv("OPERATOR_APPROVED") != "1":
            raise SystemExit("Calling requires operator approval")
    if os.getenv("LIVE_MAIL") == "1":
        keys.extend(["SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM"])
    absent = [k for k in keys if not env.get(k)]
    if absent:
        raise SystemExit("Missing " + ", ".join(absent))
    if not re.fullmatch("https://[a-z0-9.-]+", os.environ["PUBLIC_URL"]) or os.environ[
        "PUBLIC_URL"
    ].endswith(".invalid"):
        raise SystemExit("Set the canonical HTTPS origin without a trailing slash")
    if not re.fullmatch("[a-z0-9-]{3,40}", os.environ["DEMO_SLUG"]) or not re.fullmatch(
        "[6-9][0-9]{9}", os.environ["PLATFORM_PHONE"]
    ):
        raise SystemExit("Invalid platform login settings")
    if os.getenv("LIVE_SMS") != "1" or "{code}" not in os.environ["OTP_TEMPLATE"]:
        raise SystemExit(
            "Set an approved SMS template containing {code} and enable SMS"
        )
    if (
        env.get("RAZORPAY_WEBHOOK_SECRET")
        and env["RAZORPAY_WEBHOOK_SECRET"] == env["RAZORPAY_KEY_SECRET"]
    ):
        raise SystemExit("Use an independent payment webhook secret")
    if provider == "dograh" and os.getenv("LIVE_CALLS") == "1":
        import uuid

        uuid.UUID(env["DOGRAH_AGENT_UUID"])
        if (
            int(env["DOGRAH_WORKFLOW_ID"]) <= 0
            or len(env["DOGRAH_WEBHOOK_SECRET"]) < 32
            or env["DOGRAH_WEBHOOK_SECRET"] == env["DOGRAH_API_KEY"]
        ):
            raise SystemExit(
                "Set Dograh workflow ID and independent random callback secret"
            )
    Fernet(os.environ["SECRET"])
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        if c.execute(
            "select rolsuper or rolbypassrls from pg_roles where rolname=current_user"
        ).fetchone()[0]:
            raise SystemExit("Runtime database role must enforce row security")
        if c.execute("select to_regclass('records')").fetchone()[0]:
            if not c.execute(
                "select relrowsecurity and relforcerowsecurity from pg_class where oid='records'::regclass"
            ).fetchone()[0]:
                raise SystemExit("Missing forced RLS")
            if (
                c.execute("select to_regclass('fieldproof_production')").fetchone()[0]
                is None
            ):
                raise SystemExit(
                    "Start with a fresh dedicated database. Existing demo schemas cannot be promoted."
                )


def bootstrap() -> None:
    load_dotenv(".env.production")
    validate()
    import infra.setup  # noqa: F401
    from apps.api.main import commerce, db, digest, phone, uid

    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        c.execute(Path("infra/production/marker.sql").read_text())
    with db(commerce.root()) as s:
        existing = s.rows("tenant")
        if existing:
            if existing[0].get("key_check") != digest("fieldproof owner"):
                raise SystemExit("Invalid production key")
        else:
            s.save(
                "tenant",
                {
                    "id": s.t,
                    "name": os.getenv("PLATFORM_NAME", "Fieldproof"),
                    "production": True,
                    "key_check": digest("fieldproof owner"),
                    "plan": "Platform",
                },
            )
            s.save(
                "users",
                {
                    "id": uid(),
                    "name": "Platform owner",
                    "role": "platform",
                    "active": True,
                    **phone(os.environ["PLATFORM_PHONE"]),
                },
            )
    print(
        "Configuration, application role and platform owner verified. No provider requests made."
    )


if __name__ == "__main__":
    bootstrap()

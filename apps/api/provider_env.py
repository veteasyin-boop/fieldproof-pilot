"""Encrypted provider environment for a production API and worker on one host."""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

# Only these variables may be overridden. Never allow changing a destination,
# a live/approval switch, the master keys or the database through the console.
GROUPS = {
    "dograh": (
        "DOGRAH_API_KEY",
        "DOGRAH_AGENT_UUID",
        "DOGRAH_WORKFLOW_ID",
        "DOGRAH_WEBHOOK_SECRET",
    ),
    "dograh_gemini": ("DOGRAH_GEMINI_API_KEY", "DOGRAH_GEMINI_MODEL"),
    "gemini": ("GEMINI_API_KEY", "GEMINI_MODEL"),
    "openai": ("OPENAI_API_KEY", "OPENAI_MODEL"),
    "twilio": ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN"),
    "razorpay": ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"),
    "smtp": ("SMTP_USERNAME", "SMTP_PASSWORD"),
}
# The Community server keeps this key. Only the UUID and model persist here.
ALLOWED = (
    frozenset(name for fields in GROUPS.values() for name in fields)
    - {"DOGRAH_GEMINI_API_KEY"}
) | {"DOGRAH_GEMINI_CONNECTION"}


class Unavailable(RuntimeError):
    pass


def managed() -> bool:
    return (
        os.getenv("APP_ENV") == "production"
        and os.getenv("DEMO") == "0"
        and bool(os.getenv("PROVIDER_ENV_FILE") or os.getenv("PROVIDER_ENV_KEY"))
    )


def settings() -> tuple[Path, Fernet]:
    try:
        path = Path(os.environ["PROVIDER_ENV_FILE"])
        key = os.environ["PROVIDER_ENV_KEY"]
        if (
            not managed()
            or not path.is_absolute()
            or path.suffix != ".enc"
            or path.is_symlink()
            or path.parent.stat().st_mode & 0o077
            or key == os.environ["SECRET"]
        ):
            raise ValueError
        return path, Fernet(key)
    except (KeyError, ValueError, OSError):
        raise Unavailable(
            "Check provider environment key and private directory"
        ) from None


def load() -> tuple[str, dict[str, str]]:
    if not managed():
        return "", {}
    path, cipher = settings()
    try:
        if path.stat().st_mode & 0o077:
            raise ValueError
        blob = json.loads(cipher.decrypt(path.read_bytes()))
        values = blob["values"]
        if (
            not isinstance(values, dict)
            or not values.keys() <= ALLOWED
            or not all(isinstance(v, str) for v in values.values())
        ):
            raise ValueError
        return str(uuid.UUID(blob["revision"])), values
    except (OSError, KeyError, ValueError, TypeError, AttributeError, InvalidToken):
        raise Unavailable("Provider environment is unavailable") from None


def save(values: dict[str, str], *, initialize: bool = False) -> str:
    # Updates are serialized under the platform tenant transaction lock.
    path, cipher = settings()
    if not values.keys() <= ALLOWED:
        raise ValueError("Unsupported credential")
    revision = str(uuid.uuid4())
    data = cipher.encrypt(json.dumps({"revision": revision, "values": values}).encode())
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            try:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
                if initialize:
                    os.link(tmp.name, path)
                else:
                    os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
    except OSError:
        raise Unavailable("Cannot publish provider environment") from None
    return revision


def effective(overrides: dict[str, str]) -> dict[str, str]:
    return {key: os.environ[key] for key in ALLOWED if key in os.environ} | overrides


def values() -> dict[str, str]:
    return effective(load()[1])


def validate(
    group: str,
    changes: dict[str, str],
    current: dict[str, str],
    *,
    create_agent: bool = False,
) -> None:
    fields = GROUPS[group]
    if not changes or not changes.keys() <= set(fields):
        raise ValueError("Select fields from one provider")
    for name, value in changes.items():
        if not re.fullmatch(r"[ -~]{1,512}", value) or value != value.strip():
            raise ValueError("Use single-line values without surrounding spaces")
        if (
            name.endswith(("_SECRET", "_TOKEN", "_PASSWORD", "_API_KEY"))
            and len(value) < 8
        ):
            raise ValueError("Credential is too short")
        if name.endswith("_MODEL") and not re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}", value
        ):
            raise ValueError("Check the model ID")
    after = current | changes
    if create_agent:
        if (
            group != "dograh"
            or after.get("DOGRAH_WORKFLOW_ID")
            or after.get("DOGRAH_AGENT_UUID")
        ):
            raise ValueError("Choose a new Dograh installation")
        fields = ("DOGRAH_API_KEY", "DOGRAH_WEBHOOK_SECRET")
    if group == "dograh_gemini":
        if current.get("DOGRAH_GEMINI_CONNECTION"):
            fields = ("DOGRAH_GEMINI_MODEL",)
        if not re.fullmatch(
            r"gemini-[A-Za-z0-9.-]{1,110}", after.get("DOGRAH_GEMINI_MODEL", "")
        ):
            raise ValueError("Use an AI Studio Gemini model ID")
    if not all(after.get(k) for k in fields):
        raise ValueError("Complete all missing fields for this provider")
    if group == "dograh" and not create_agent:
        try:
            uuid.UUID(after["DOGRAH_AGENT_UUID"])
        except ValueError:
            raise ValueError("Use the stable Dograh agent UUID") from None
        if not re.fullmatch("[1-9][0-9]{0,17}", after["DOGRAH_WORKFLOW_ID"]):
            raise ValueError("Use the numeric workflow ID")
    if group == "dograh" and (
        len(after["DOGRAH_WEBHOOK_SECRET"]) < 32
        or after["DOGRAH_WEBHOOK_SECRET"] == after["DOGRAH_API_KEY"]
    ):
        raise ValueError(
            "Use a separate Dograh webhook secret of at least 32 characters"
        )
    if group == "twilio" and not re.fullmatch(
        "AC[0-9a-fA-F]{32}", after["TWILIO_ACCOUNT_SID"]
    ):
        raise ValueError("Check the Twilio account SID")
    if (
        group == "razorpay"
        and after["RAZORPAY_WEBHOOK_SECRET"] == after["RAZORPAY_KEY_SECRET"]
    ):
        raise ValueError("Use an independent Razorpay webhook secret")
    if group == "gemini" and ":" in after["GEMINI_MODEL"]:
        raise ValueError("Check the Gemini model ID")


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv("/etc/fieldproof.env")
    save({}, initialize=True)
    print("Initialized encrypted provider environment")

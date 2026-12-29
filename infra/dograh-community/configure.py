"""Create a private Dograh configuration without command-line credentials."""

import os
import re
import secrets
import sys
from getpass import getpass
from pathlib import Path
from urllib.parse import urlsplit

DEST = Path("/etc/fieldproof-dograh.env")


def required(label: str) -> str:
    value = getpass(label + " (hidden): ")
    if not re.fullmatch(r"[a-zA-Z0-9_:/?.@+%=&,~-]+", value):
        raise SystemExit(
            "Use URL-safe credentials and percent-encode special characters in URLs."
        )
    return value


def settings(
    domain: str, db: str, redis: str, storage: str, access: str, secret: str
) -> dict[str, str]:
    for host in (domain, storage):
        if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host):
            raise ValueError("Use a DNS name without protocol, path or port")
    for uri, schemes in [(db, ("postgresql+asyncpg",)), (redis, ("redis", "rediss"))]:
        parsed = urlsplit(uri)
        if (
            parsed.scheme not in schemes
            or not parsed.hostname
            or not parsed.password
            or not parsed.path.strip("/")
        ):
            raise ValueError(
                "Use a password-protected URL with a database name or Redis index"
            )
        if parsed.scheme == "redis" and parsed.hostname not in (
            "127.0.0.1",
            "localhost",
        ):
            raise ValueError("Remote Redis requires rediss")
    if len(secret) < 16 or access == "minioadmin":
        raise ValueError("Set dedicated storage credentials")
    return {
        "ENVIRONMENT": "production",
        "DEPLOYMENT_MODE": "oss",
        "AUTH_PROVIDER": "local",
        "LOG_LEVEL": "WARNING",
        "LOGURU_DIAGNOSE": "NO",
        "ENABLE_SIGNUP": "false",
        "ENABLE_TELEMETRY": "false",
        "DOGRAH_UPDATES_MODE": "disabled",
        "MPS_API_URL": "http://127.0.0.1:1",
        "DATABASE_URL": db,
        "REDIS_URL": redis,
        "PUBLIC_BASE_URL": "https://" + domain,
        "UI_APP_URL": "https://" + domain,
        "BACKEND_API_ENDPOINT": "https://" + domain,
        "MINIO_ENDPOINT": storage,
        "MINIO_PUBLIC_ENDPOINT": "https://" + storage,
        "MINIO_SECURE": "true",
        "MINIO_BUCKET": "voice-audio",
        "MINIO_ACCESS_KEY": access,
        "MINIO_SECRET_KEY": secret,
        "ENABLE_CALL_RECORDING_UPLOAD": "false",
        "OSS_JWT_EXPIRY_HOURS": "12",
        **{
            k: secrets.token_urlsafe(48)
            for k in (
                "OSS_JWT_SECRET",
                "TELEPHONY_WS_TOKEN_SECRET",
                "DOGRAH_DEVOPS_SECRET",
            )
        },
    }


def main() -> None:
    if (
        os.geteuid() != 0
        or len(sys.argv) != 3
        or DEST.exists()
        or not sys.stdin.isatty()
    ):
        raise SystemExit(
            "Run once as root on a terminal with the editor and storage DNS names. Existing configuration is preserved."
        )
    cfg = settings(
        sys.argv[1],
        required("PostgreSQL + asyncpg URL"),
        required("Redis URL"),
        sys.argv[2],
        required("Storage access key"),
        required("Storage secret key"),
    )
    os.umask(0o077)
    with DEST.open("x") as file:
        for key, value in cfg.items():
            print(key + "=" + value, file=file)
    print("Created", DEST, "with signup and recording uploads disabled.")


if __name__ == "__main__":
    main()

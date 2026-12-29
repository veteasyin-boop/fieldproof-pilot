"""Single-instance, synthetic pilot on a sleeping free web service."""

import hashlib
import hmac
import logging
import os
import re
import subprocess
import sys
import threading
import time

import psycopg
import uvicorn
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request, Response
from starlette.middleware.base import RequestResponseEndpoint


def protect(app: FastAPI, password: str) -> None:
    if not re.fullmatch("[A-Za-z0-9_-]{32,128}", password):
        raise ValueError("Set a random PILOT_PASSWORD")
    ticket = hashlib.sha256(password.encode()).hexdigest()

    @app.middleware("http")
    async def gate(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path == "/ready" and request.method == "GET":
            return Response(status_code=200)
        if not hmac.compare_digest(
            request.cookies.get("__Host-pilot", "").encode(), ticket.encode()
        ):
            return Response(status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response


def main() -> None:
    os.environ.update(
        DEMO="1",
        APP_ENV="development",
        LIVE_CALLS="0",
        LIVE_MAIL="0",
        OPERATOR_APPROVED="0",
    )
    for name in list(os.environ):
        if name.startswith(
            ("RAZORPAY_", "TWILIO_", "DOGRAH_", "SMTP_", "OPENAI_", "GEMINI_")
        ):
            os.environ[name] = ""
    Fernet(os.environ["SECRET"].encode())
    url = os.environ["DATABASE_URL"]
    if not url:
        raise ValueError("Missing DATABASE_URL")
    if psycopg.conninfo.conninfo_to_dict(url).get("sslmode") not in {
        "require",
        "verify-full",
    }:
        raise ValueError("Require TLS in DATABASE_URL")
    with psycopg.connect(url, sslmode="require") as db:
        if db.execute(
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone()[0]:
            raise RuntimeError("Use a restricted Neon role without BYPASSRLS")
    from apps.api.main import app

    protect(app, os.environ["PILOT_PASSWORD"])
    subprocess.run([sys.executable, "infra/setup.py"], check=True)
    subprocess.run([sys.executable, "-m", "infra.seed"], check=True)
    from apps.worker.main import tick

    def simulate() -> None:
        while True:
            try:
                tick(int(time.time()))
            except Exception:
                logging.getLogger(__name__).exception("Pilot simulation failed")
            time.sleep(60)

    threading.Thread(target=simulate, daemon=True).start()
    uvicorn.run(
        app, host="0.0.0.0", port=int(os.environ.get("PORT", "10000")), access_log=False
    )


if __name__ == "__main__":
    main()

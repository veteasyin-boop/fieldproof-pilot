"""Weekly email with an explicit production switch and durable delivery status."""

import base64
import logging
import os
import smtplib
import ssl
import time
from email import policy
from email.parser import BytesParser

from apps.api import provider_env


def deliver(t: str) -> None:
    from apps.api.main import db, demo

    if demo or os.getenv("LIVE_MAIL") != "1":
        return
    config = provider_env.values()
    with db(t) as s:
        queue = s.rows("outbox", status="queued")
        if not queue:
            return
        item = queue[0]
        user = s.get("users", item["user"])
        if (
            not user["active"]
            or user["role"] != "admin"
            or user.get("email") != item["recipient"]
        ):
            s.save("outbox", item | {"status": "cancelled"})
            return
        s.save("outbox", item | {"status": "sending"})
    try:
        msg = BytesParser(policy=policy.default).parsebytes(
            base64.b64decode(item["eml"])
        )
        with smtplib.SMTP_SSL(
            os.environ["SMTP_HOST"],
            int(os.getenv("SMTP_PORT", "465")),
            context=ssl.create_default_context(),
            timeout=15,
        ) as smtp:
            smtp.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
            smtp.send_message(
                msg, from_addr=os.environ["SMTP_FROM"], to_addrs=[item["recipient"]]
            )
        state = "sent"
    except (OSError, smtplib.SMTPException, ValueError, KeyError):
        logging.getLogger(__name__).error(
            "Weekly mail needs reconciliation %s", item["id"]
        )
        state = "reconcile"
    with db(t) as s:
        s.save("outbox", item | {"status": state, "updated": time.time()})

import json
import logging
import os
import time

import procrastinate

from apps.api import commerce, delivery, dograh, live
from apps.api.main import IST, db, dt, mail, review, run_calls
from infra.backup import daily

queue = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=os.environ["DATABASE_URL"])
)


@queue.periodic(cron="* * * * *")
@queue.task
def tick(timestamp: int) -> None:
    root = commerce.root()
    with db(root) as s:
        targets = [root] + [t["id"] for t in s.rows("directory")]
    for t in targets:
        try:
            process_tenant(t)
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).error("Worker tick failed for tenant %s", t)


def process_tenant(t: str) -> None:
    dograh.poll(t)
    with db(t) as s:
        commerce.issue(s, commerce.cycle())
        dispatched = run_calls(s, time.time())
        review(s)
        daily(s)
        logging.getLogger("fieldproof").info(
            json.dumps({"tenant": t, "attempts": dispatched, "event": "tick"})
        )
        today = dt.datetime.now(IST).date()
        if today.weekday() == 0:
            mail(s, today - dt.timedelta(days=1))

    if live.enabled():
        for _ in range(int(os.getenv("CONCURRENCY", "2"))):
            live.send_one(t)
    delivery.deliver(t)


if __name__ == "__main__":
    queue.run_worker(concurrency=1)

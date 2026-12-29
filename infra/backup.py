"""Encrypted logical tenant snapshot. Restore accepts only an empty tenant."""

import argparse
import gzip
import json
import os
from pathlib import Path

from psycopg.types.json import Jsonb

from apps.api.main import IST, Store, cipher, db, dt, uid


def snapshot(s: Store) -> bytes:
    rows = s.c.execute(
        "select kind,data,created_at::text,updated_at::text from records where tenant_id=%s and kind not in ('otp','sessions') order by id",
        (s.t,),
    ).fetchall()
    payload = json.dumps([s.t, rows], ensure_ascii=False).encode()
    return cipher.encrypt(gzip.compress(payload))


def restore(payload: bytes) -> int:
    t, rows = json.loads(gzip.decompress(cipher.decrypt(payload)))
    with db(t) as s:
        if s.c.execute(
            "select 1 from records where tenant_id=%s limit 1", (s.t,)
        ).fetchone():
            raise ValueError("Restore requires an empty tenant")
        with s.c.cursor() as cursor:
            cursor.executemany(
                "insert into records(tenant_id,id,kind,data,created_at,updated_at) values(%s,%s,%s,%s,%s,%s)",
                [
                    (s.t, d["id"], k, Jsonb(d), created, updated)
                    for k, d, created, updated in rows
                ],
            )
    return len(rows)


def daily(s: Store) -> Path:
    folder = Path(os.getenv("BACKUP_DIR", "backups"))
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    filename = folder / f"{s.t}-{dt.datetime.now(IST).date()}.enc"
    if not filename.exists():
        tmp = filename.with_suffix(".tmp")
        tmp.write_bytes(snapshot(s))
        tmp.replace(filename)
    return filename


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--restore", type=Path)
    parser.add_argument("--slug", default=os.getenv("DEMO_SLUG", "greenfield"))
    args = parser.parse_args()
    if args.restore:
        print(restore(args.restore.read_bytes()))
    else:
        with db(uid("tenant:" + args.slug)) as s:
            print(daily(s))

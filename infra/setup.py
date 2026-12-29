import os
import secrets
from pathlib import Path

import procrastinate
import psycopg
from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv()
if (
    Path(".pg/PG_VERSION").exists()
    and os.getenv("DATABASE_URL")
    and os.getenv("DEMO") == "1"
):
    os.environ["XDG_RUNTIME_DIR"] = str(Path(".pg-runtime").resolve())
    import pgserver

    pg = pgserver.get_server(Path(".pg").resolve(), cleanup_mode=None)
if not os.getenv("DATABASE_URL"):
    runtime = Path(".pg-runtime").resolve()
    runtime.mkdir(mode=0o700, exist_ok=True)
    os.environ["XDG_RUNTIME_DIR"] = str(runtime)
    import pgserver

    folder = Path(".pg").resolve()
    folder.mkdir(exist_ok=True)
    pg = pgserver.get_server(folder, cleanup_mode=None)
    url = pg.get_uri()
    password = secrets.token_hex(24)
    with psycopg.connect(url) as db:
        db.execute(f"create role fieldapp login password '{password}'")
        db.execute("grant create on schema public to fieldapp")
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    url = make_conninfo(
        **(conninfo_to_dict(url) | {"user": "fieldapp", "password": password})
    )
    Path(".env").write_text(
        f'DATABASE_URL="{url}"\nSECRET={Fernet.generate_key().decode()}\nDEMO=1\n'
    )
    os.chmod(".env", 0o600)
    load_dotenv()
with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    for migration in sorted(Path("infra").glob("*.sql")):
        db.execute(migration.read_text())

with psycopg.connect(os.environ["DATABASE_URL"]) as db:
    if not db.execute("select to_regclass('procrastinate_jobs')").fetchone()[0]:
        queue = procrastinate.App(
            connector=procrastinate.PsycopgConnector(
                conninfo=os.environ["DATABASE_URL"]
            )
        )
        with queue.open():
            queue.schema_manager.apply_schema()

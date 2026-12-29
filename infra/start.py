"""Launch the three local processes after setup and a production build."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    processes = []
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("Install Node.js LTS")
    subprocess.run([sys.executable, "infra/setup.py"], cwd=root, check=True)
    subprocess.run([sys.executable, "-m", "infra.seed"], cwd=root, check=True)
    try:
        for args, folder in [
            (
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "apps.api.main:app",
                    "--port",
                    "8010",
                    "--host",
                    "127.0.0.1",
                ],
                root,
            ),
            ([sys.executable, "-m", "apps.worker.main"], root),
            (
                [
                    shutil.which("node") or "node",
                    "node_modules/next/dist/bin/next",
                    "start",
                    "-H",
                    os.getenv("WEB_HOST", "127.0.0.1"),
                ],
                root / "apps/web",
            ),
        ]:
            processes.append(subprocess.Popen(args, cwd=folder))
        while all(p.poll() is None for p in processes):
            time.sleep(1)
        raise SystemExit("A service stopped. Check the logs above.")
    except KeyboardInterrupt:
        pass
    finally:
        for p in processes:
            if p.poll() is None:
                p.terminate()
        for p in processes:
            p.wait()


if __name__ == "__main__":
    main()

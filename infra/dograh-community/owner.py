"""Run the pinned local sign-up handler once without opening a network listener."""

import asyncio
import os
import sys
from getpass import getpass


def main() -> None:
    if (
        not sys.stdin.isatty()
        or os.getenv("AUTH_PROVIDER") != "local"
        or os.getenv("ENABLE_SIGNUP") != "false"
    ):
        raise SystemExit("Requires a private terminal and disabled public signup.")
    email = input("Community owner email: ").strip()
    password = getpass("New password (16 to 64 bytes): ")
    if not 16 <= len(password.encode()) <= 64 or password != getpass(
        "Repeat password: "
    ):
        raise SystemExit("Check password length and confirmation.")
    os.environ["ENABLE_SIGNUP"] = "true"
    from api.routes.auth import signup
    from api.schemas.auth import SignupRequest

    try:
        request = SignupRequest(email=email, password=password, name="Fieldproof owner")
        asyncio.run(signup(request))
    except Exception:  # noqa: BLE001 - prevent upstream exceptions from exposing form input
        raise SystemExit(
            "Could not create an owner. Check account, email, database and Redis."
        ) from None
    print("Community owner created. Public signup remains disabled.")


if __name__ == "__main__":
    main()

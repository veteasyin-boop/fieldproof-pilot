"""Create a Dograh agent or validate an existing one. Never initiates calls."""

import argparse
import os

import httpx
from dotenv import load_dotenv
from fastapi import HTTPException

from apps.api import dograh, dograh_setup, provider_env


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["health", "create", "check"])
    parser.add_argument("--env", default="/etc/fieldproof.env")
    args = parser.parse_args()
    load_dotenv(args.env)
    if args.operation == "health":
        try:
            data = dograh.community_health()
        except (ValueError, httpx.HTTPError):
            raise SystemExit("Check the configured Dograh Community server.") from None
        print("Dograh Community", data["version"], "is healthy")
        return
    config = provider_env.values()
    if not config.get("DOGRAH_API_KEY"):
        raise SystemExit("Set DOGRAH_API_KEY in the selected environment.")
    try:
        if args.operation == "check":
            dograh.validate_agent()
            print(
                "Dograh agent identity and graph validation passed. Verify publishing, voice, tools and routing in Dograh."
            )
            return
        if config.get("DOGRAH_AGENT_UUID") or config.get("DOGRAH_WORKFLOW_ID"):
            raise SystemExit("Agent already configured. Use check instead.")
        if os.getenv("DOGRAH_HOSTING") == "self_hosted":
            for key, value in dograh_setup.create(
                config,
                os.environ["PUBLIC_URL"]
                if config.get("DOGRAH_WEBHOOK_SECRET")
                else None,
            ).items():
                print(key + "=" + value)
            print(
                "Review the draft, configure providers, callbacks and dispositions before publishing."
            )
            return
        result = dograh.api(
            "POST",
            "/workflow/create/template",
            {
                "call_type": "outbound",
                "use_case": "Hindi farmer meeting verification",
                "activity_description": dograh_setup.BRIEF.read_text(),
            },
        )
        print("DOGRAH_WORKFLOW_ID=" + str(result["id"]))
        print(
            "DOGRAH_AGENT_UUID="
            + str(result.get("workflow_uuid") or "COPY_FROM_DOGRAH")
        )
        print(
            "Review generated nodes, extraction variables, tools and dispositions before publishing."
        )
    except (HTTPException, ValueError, KeyError, httpx.HTTPError, TypeError):
        raise SystemExit(
            "Could not verify Dograh configuration. Check credentials, workflow identifiers and dashboard before retrying."
        ) from None


if __name__ == "__main__":
    main()

"""Create a reviewable Community workflow from the versioned Fieldproof script."""

from pathlib import Path
from uuid import UUID

from apps.api import dograh

BRIEF = Path(__file__).resolve().parents[2] / "docs" / "DOGRAH_AGENT.txt"
FIELDS = {
    "permission": "True only after explicit consent to this recorded interview.",
    "opt_out": "True if the person requests no future calls, even if the tool fails.",
    "attended": "Personal attendance, yes, no or unsure. Empty if not given.",
    "recall": "Product name recalled without prompting, verbatim.",
    "understanding": "Recalled use and method, verbatim.",
    "intent": "Willingness to use and reason, verbatim.",
    "question_or_complaint": "Any question or complaint, verbatim. Otherwise empty.",
}


def definition() -> dict:
    intro, opening = BRIEF.read_text(encoding="utf-8").split("\nSTART CALL\n")
    opening, instructions = opening.split("\nVERIFICATION AGENT\n")
    instructions, routing = instructions.split("\nROUTING\n")
    routing, extraction = routing.split("\nEXTRACTION\n")
    disclosure, greeting, permission = opening.strip().splitlines()

    def node(key: str, kind: str, name: str, index: int, **data: object) -> dict:
        return {
            "id": key,
            "type": kind,
            "position": {"x": index * 410, "y": 80},
            "data": {"name": name, "add_global_prompt": False, **data},
        }

    def edge(source: str, target: str, label: str, condition: str) -> dict:
        return {
            "id": source + "-" + target,
            "source": source,
            "target": target,
            "type": "custom",
            "data": {"label": label, "condition": condition},
        }

    stop = "Caller declines, is busy, requests no further calls, is the wrong person or asks for a human."
    nodes = [
        node(
            "start",
            "startCall",
            "Permission",
            0,
            is_start=True,
            greeting_type="text",
            greeting=greeting,
            allow_greeting_interrupt=False,
            allow_interrupt=False,
            prompt=disclosure
            + " "
            + permission
            + " Pass the reply to the verification agent immediately without repeating the greeting.",
        ),
        node(
            "verify",
            "agentNode",
            "Verification",
            1,
            allow_interrupt=True,
            prompt=f"{intro}\n{permission}\nThe disclosure has been spoken. Check the reply. Never continue to attendance without explicit consent.\n{instructions}\n{routing}",
            extraction_enabled=True,
            extraction_prompt=extraction.strip(),
            extraction_variables=[
                {
                    "name": key,
                    "type": "boolean" if key in ("permission", "opt_out") else "string",
                    "prompt": hint,
                }
                for key, hint in FIELDS.items()
            ],
        ),
        node(
            "finish",
            "endCall",
            "End Call",
            2,
            is_end=True,
            allow_interrupt=False,
            prompt="If not already said, thank the caller briefly in Hindi and say goodbye. End the call without another question.",
        ),
    ]
    edges = [
        edge(
            "start",
            "verify",
            "Check permission",
            "On any reply, including refusal or unclear permission, hand over immediately to check consent and handle opt-out.",
        ),
        edge(
            "verify",
            "finish",
            "End interview",
            stop
            + " Also finish after the applicable interview, or if consent remains unclear after one clarification. Handle opt-out before ending.",
        ),
    ]
    return {
        "name": "Fieldproof · Hindi meeting verification",
        "workflow_definition": {"nodes": nodes, "edges": edges},
    }


def create(config: dict[str, str], public_url: str | None = None) -> dict[str, str]:
    if config.get("DOGRAH_AGENT_UUID") or config.get("DOGRAH_WORKFLOW_ID"):
        raise ValueError("Workflow already configured")
    dograh.community_health()
    body = definition()
    if public_url is not None:
        callbacks(body["workflow_definition"], config, public_url)
    result = dograh.api("POST", "/workflow/create/definition", body, config=config)
    workflow = int(result["id"])
    if workflow <= 0:
        raise ValueError("Invalid workflow ID")
    dograh.api(
        "PUT",
        f"/workflow/{workflow}",
        body
        | {
            "workflow_configurations": {
                "max_call_duration": 180,
                "call_dispositions": [
                    {"code": code, "description": description}
                    for code, description in OUTCOMES.items()
                ],
            }
        },
        config=config,
    )
    agent = dograh.api("GET", f"/workflow/fetch/{workflow}", config=config)
    return {
        "DOGRAH_WORKFLOW_ID": str(workflow),
        "DOGRAH_AGENT_UUID": str(UUID(agent["workflow_uuid"])),
    }


OUTCOMES = {
    "completed": "Explicit permission and all applicable questions answered, including a definite denial of attendance.",
    "partial": "Consent given but interview incomplete.",
    "refused": "Declines this interview or does not clearly consent.",
    "wrong_number": "Wrong recipient or number.",
    "do_not_call": "Requests no future calls. Takes priority over every other code.",
    "no_answer": "No human answer or voicemail.",
    "busy": "Line busy or person is busy.",
    "switched_off": "Phone switched off.",
    "failed": "Technical failure.",
}


def callbacks(graph: dict, config: dict[str, str], public_url: str) -> None:
    import re

    if not re.fullmatch(r"https://[a-z0-9.-]+", public_url):
        raise ValueError("Expected Fieldproof public HTTPS origin")
    base = public_url + "/api/v1/webhooks/dograh/"
    credential = dograh.api(
        "POST",
        "/credentials/",
        {
            "name": "Fieldproof callbacks",
            "credential_type": "bearer_token",
            "credential_data": {"token": config["DOGRAH_WEBHOOK_SECRET"]},
        },
        config=config,
    )
    ref = str(UUID(credential["uuid"]))
    payload = {
        key: "{{initial_context." + key + "}}"
        for key in ["tenant_ref", "attempt_ref", "workflow_run_id"]
    }
    tool = dograh.api(
        "POST",
        "/tools/",
        {
            "name": "fieldproof_opt_out",
            "description": "Block all future calls immediately on any request to stop contact. Never ask for IDs.",
            "definition": {
                "type": "http_api",
                "config": {
                    "method": "POST",
                    "url": base + "opt-out",
                    "credential_uuid": ref,
                    "preset_parameters": [
                        {
                            "name": name,
                            "type": "number" if name == "workflow_run_id" else "string",
                            "value_template": template,
                        }
                        for name, template in payload.items()
                    ],
                },
            },
        },
        config=config,
    )
    nodes = graph["nodes"]
    nodes[1]["data"]["tool_uuids"] = [str(UUID(tool["tool_uuid"]))]
    nodes.append(
        {
            "id": "result",
            "type": "webhook",
            "position": {"x": 410, "y": 480},
            "data": {
                "name": "Sync result",
                "enabled": True,
                "http_method": "POST",
                "endpoint_url": base + "complete",
                "credential_uuid": ref,
                "payload_template": payload
                | {"workflow_run_id": "{{workflow_run_id}}"},
            },
        }
    )


def voice_connection(config: dict[str, str], key: str) -> str:
    """Store the live voice key only with the selected Community installation."""
    dograh.community_health()
    path = "/model-connections/provider-connections"
    current = config.get("DOGRAH_GEMINI_CONNECTION")
    payload = {"credentials": {"api_key": key}, "connection_settings": {}}
    if current:
        response = dograh.api(
            "PATCH", path + "/" + str(UUID(current)), payload, config=config
        )
    else:
        response = dograh.api(
            "POST",
            path,
            payload | {"name": "Fieldproof Gemini voice", "provider": "google"},
            config=config,
        )
    ref = str(UUID(response["uuid"]))
    if (
        response.get("provider") != "google"
        or response.get("is_active") is not True
        or (current and current != ref)
    ):
        raise ValueError("Check the Google provider connection")
    return ref

"""Structured Gemini requests for verification and direct voice turns."""

import os
import re
from typing import TypeVar

import httpx
from pydantic import BaseModel

from apps.api import provider_env

T = TypeVar("T", bound=BaseModel)


def enabled() -> bool:
    provider = os.getenv("LLM_PROVIDER", "openai")
    if provider not in {"gemini", "openai"}:
        raise ValueError("Unknown LLM_PROVIDER")
    return provider == "gemini"


def request(system: str, user: str, schema: type[T], model: str | None = None) -> dict:
    config = provider_env.values()
    model = model or config.get("GEMINI_MODEL", "")
    key = config.get("GEMINI_API_KEY", "").strip()
    if not key or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model):
        raise ValueError("Invalid Gemini configuration")
    return {
        "url": f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        "headers": {"x-goog-api-key": key},
        "json": {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema.model_json_schema(),
            },
        },
    }


def parse(response: httpx.Response, schema: type[T]) -> T:
    try:
        response.raise_for_status()
        candidate = response.json()["candidates"][0]
        if candidate["finishReason"] != "STOP":
            raise ValueError()
        raw = "".join(
            p["text"] for p in candidate["content"]["parts"] if not p.get("thought")
        )
        return schema.model_validate_json(raw, strict=True)
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
    ):
        raise ValueError("Invalid or incomplete Gemini response") from None


def extract(system: str, user: str, schema: type[T]) -> T:
    try:
        return parse(httpx.post(**request(system, user, schema), timeout=15), schema)
    except httpx.HTTPError:
        raise ValueError("Gemini unavailable") from None


async def turn(system: str, user: str, schema: type[T]) -> T:
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            return parse(
                await client.post(
                    **request(system, user, schema, os.getenv("CONVERSATION_MODEL"))
                ),
                schema,
            )
    except httpx.HTTPError:
        raise ValueError("Gemini unavailable") from None

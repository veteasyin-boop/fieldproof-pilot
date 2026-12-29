import asyncio
import json
from unittest.mock import Mock

import httpx
import pytest

from apps.api import conversation, gemini, live


@pytest.fixture(autouse=True)
def configure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-key")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")


def response(data: dict, reason: str = "STOP") -> httpx.Response:
    return httpx.Response(
        200,
        request=httpx.Request("POST", "https://mock.invalid"),
        json={
            "candidates": [
                {
                    "finishReason": reason,
                    "content": {
                        "parts": [
                            {"thought": True, "text": "ignore"},
                            {"text": json.dumps(data)},
                        ]
                    },
                }
            ]
        },
    )


def test_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONVERSATION_MODEL", "test-turn")

    async def post(self: httpx.AsyncClient, **kwargs: object) -> httpx.Response:
        assert str(kwargs["url"]).endswith("/test-turn:generateContent")
        assert kwargs["headers"] == {"x-goog-api-key": "synthetic-key"}
        assert "synthetic-key" not in str(kwargs["json"])
        return response({"act": "repeat", "speech": "फिर से"})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    assert (
        asyncio.run(
            conversation.decide({"turn": 2}, ["question"] * 6, "Please say that again")
        ).act
        == "repeat"
    )


def test_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Mock()
    store.get.side_effect = [
        {"product_id": "p"},
        {"name": "sample", "messages": ["growth"]},
    ]
    post = Mock(
        return_value=response(
            {
                "recall": True,
                "matched": [0],
                "intent": "yes",
                "confidence": 0.9,
                "evidence": ["invented"],
            }
        )
    )
    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(ValueError, match="Missing evidence"):
        live.extract(
            store,
            {
                "meeting": "m",
                "history": [
                    {"turn": i, "answer": a}
                    for i, a in enumerate(["1", "sample", "growth", "yes"], 1)
                ],
            },
        )
    store.save.assert_not_called()
    assert (
        post.call_args.kwargs["json"]["generationConfig"]["responseJsonSchema"]
        == live.Extraction.model_json_schema()
    )


@pytest.mark.parametrize("reason", ["SAFETY", "MAX_TOKENS", "STOP"])
def test_invalid(reason: str) -> None:
    with pytest.raises(ValueError):
        gemini.parse(
            response({"act": "yes", "speech": ""} if reason != "STOP" else {}, reason),
            conversation.Decision,
        )


def test_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(ValueError):
        gemini.request("", "", live.Extraction)

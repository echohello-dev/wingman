"""Offline contract coverage for the ask endpoint."""
import os
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

with (
    patch.dict(os.environ, {
        "SLACK_BOT_TOKEN": "xoxb-fixture-only",
        "SLACK_SIGNING_SECRET": "fixture-only",
    }),
    patch("slack_sdk.WebClient.auth_test", return_value={
        "ok": True, "bot_id": "BTEST", "user_id": "UTEST", "team_id": "TTEST",
    }),
):
    import app.main as main


@pytest.fixture
def ask_api(monkeypatch):
    monkeypatch.setattr(main, "init_db", lambda: None)
    with (
        patch.object(main.rag_engine, "generate_response", autospec=True) as generate,
        TestClient(main.app) as client,
    ):
        yield client, generate


@pytest.mark.parametrize("context", [
    {"channel_id": "CFIXTURE", "conversation_id": "fixture-conversation", "request_id": "fixture-request"},
    {},
])
def test_ask_returns_the_rag_answer_and_forwards_request_context(ask_api, context):
    client, generate = ask_api
    question = "Where is the VPN guide?"
    answer = {
        "answer": "Use the IT portal.",
        "confidence": "high",
        "sources": [{"source": "operator_rule", "rule_id": "vpn"}],
    }
    generate.return_value = answer

    response = client.post("/api/ask", json={"question": question, **context})

    assert response.status_code == 200
    assert response.json() == answer
    generate.assert_called_once_with(
        question=question,
        channel_id=context.get("channel_id"),
        conversation_id=context.get("conversation_id"),
        request_id=context.get("request_id"),
    )


@pytest.mark.parametrize("body", ["{}", '{"question": 123}', "not json"])
def test_ask_rejects_invalid_input_before_generating(ask_api, body):
    client, generate = ask_api

    response = client.post("/api/ask", content=body, headers={"Content-Type": "application/json"})

    assert response.status_code == 422
    generate.assert_not_called()


def test_ask_returns_server_error_when_generation_fails(ask_api):
    client, generate = ask_api
    generate.side_effect = RuntimeError("Fixture RAG unavailable")

    response = client.post("/api/ask", json={"question": "Where is the VPN guide?"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Fixture RAG unavailable"}

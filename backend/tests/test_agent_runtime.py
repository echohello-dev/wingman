"""Runtime boundary tests without external services or model credentials."""
from unittest.mock import Mock, patch
import importlib.util
import json
from pathlib import Path
import sys
import types

import httpx
import pytest

from app import agent_runtime


def test_transport_retry_keeps_request_id(monkeypatch):
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)
    response = Mock()
    response.json.return_value = {"id": "job-1", "status": "pending"}
    client.post.side_effect = [httpx.ReadTimeout("Lost acknowledgement"), response]
    monkeypatch.setattr(httpx, "Client", Mock(return_value=client))
    monkeypatch.setattr(agent_runtime.time, "sleep", lambda _: None)
    payload = {"request_id": "same-event"}
    assert agent_runtime.submit(payload)["id"] == "job-1"
    assert client.post.call_count == 2
    assert all(call.kwargs["json"] == payload for call in client.post.call_args_list)


def test_feedback_transport_retries_the_same_reaction(monkeypatch):
    requests = []

    def record(request):
        requests.append(request)
        if len(requests) == 1:
            raise httpx.ReadTimeout("Lost acknowledgement")
        return httpx.Response(200, json={"recorded": False})

    client = httpx.Client(
        base_url="http://runtime.invalid",
        transport=httpx.MockTransport(record),
    )
    monkeypatch.setattr(agent_runtime.httpx, "Client", Mock(return_value=client))
    monkeypatch.setattr(agent_runtime.settings, "PI_RUNTIME_TOKEN", "test-secret")
    monkeypatch.setattr(agent_runtime.time, "sleep", lambda _: None)
    agent_runtime.record_slack_feedback("C1", "1712.0002", "U1", "-1")
    assert [request.url.path for request in requests] == ["/slack-feedback"] * 2
    assert requests[0].content == requests[1].content
    assert json.loads(requests[0].content) == {
        "channel": "C1", "message_ts": "1712.0002", "user_id": "U1", "reaction": "-1",
    }
    assert agent_runtime.httpx.Client.call_args.kwargs["headers"] == {"Authorization": "Bearer test-secret"}


@pytest.fixture
def reaction_listener(monkeypatch):
    monkeypatch.setattr(agent_runtime.settings, "SLACK_BOT_TOKEN", "xoxb-fixture-only")
    monkeypatch.setattr(agent_runtime.settings, "SLACK_SIGNING_SECRET", "fixture-only")
    with patch("slack_sdk.WebClient.auth_test", return_value={
        "ok": True, "bot_id": "BTEST", "user_id": "UBOT", "team_id": "TTEST",
    }):
        from app.slack_bot import SlackBot

    listeners = {}

    def event(name):
        def register(listener):
            listeners[name] = listener
            return listener
        return register

    monkeypatch.setattr("app.slack_bot.App", Mock(return_value=Mock(event=event)))
    monkeypatch.setattr("app.slack_bot.WebClient", Mock())
    SlackBot()
    return listeners["reaction_added"]


@pytest.mark.parametrize(("reaction", "expected"), [
    ("+1", "+1"), ("thumbsup", "+1"), ("-1", "-1"), ("thumbsdown::skin-tone-3", "-1"),
])
def test_slack_listener_forwards_message_reactions(reaction_listener, monkeypatch, reaction, expected):
    submit = Mock()
    monkeypatch.setattr(agent_runtime, "record_slack_feedback", submit)
    reaction_listener({
        "reaction": reaction, "user": "UREACTOR", "item_user": "UBOT", "event_ts": "1713.0001",
        "item": {"type": "message", "channel": "C1", "ts": "1712.0002"},
    }, {"bot_user_id": "UBOT"})
    submit.assert_called_once_with("C1", "1712.0002", "UREACTOR", expected)


@pytest.mark.parametrize("event", [
    {"item": None},
    {"item": {"type": "file", "file": "F1"}},
    {"item": {"type": "message", "channel": "C1"}},
    {"reaction": "eyes"}, {"reaction": ["+1"]}, {"user": "UBOT"},
])
def test_slack_listener_ignores_unsupported_or_malformed_events(reaction_listener, monkeypatch, event):
    submit = Mock()
    monkeypatch.setattr(agent_runtime, "record_slack_feedback", submit)
    reaction_listener({
        "reaction": "+1", "user": "UREACTOR",
        "item": {"type": "message", "channel": "C1", "ts": "1712.0002"},
        **event,
    }, {"bot_user_id": "UBOT"})
    submit.assert_not_called()


def test_rag_routes_retrieved_context_and_stable_slack_identity(monkeypatch):
    vector = Mock()
    vector.similarity_search.return_value = [
        {"content": "Correct channel", "metadata": {"channel_id": "C1", "source": "slack"}},
        {"content": "Other channel", "metadata": {"channel_id": "C2", "source": "slack"}},
    ]
    monkeypatch.setitem(sys.modules, "app.vector_store", types.SimpleNamespace(vector_store=vector))
    spec = importlib.util.spec_from_file_location("rag_under_test", Path(__file__).parents[1] / "app/rag.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    submit = Mock(return_value={"id": "job-1", "status": "pending"})
    monkeypatch.setattr(agent_runtime, "submit", submit)
    module.rag_engine.submit_slack("Question", "C1", "team:thread:C1:1.2", "event-1", "1.2")
    vector.similarity_search.assert_called_once_with("Question", channel_id="C1")
    payload = submit.call_args.args[0]
    assert payload["request_id"] == "event-1"
    assert payload["conversation_id"] == "team:thread:C1:1.2"
    assert "Correct channel" in payload["context"]
    assert "Other channel" not in payload["context"]
    assert payload["slack"] == {"channel": "C1", "thread_ts": "1.2"}


def test_failed_job_surfaces_error(monkeypatch):
    monkeypatch.setattr(agent_runtime, "submit", lambda _: {"id": "job-1"})
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)
    client.get.return_value.json.return_value = {"status": "failed", "error": "Model unavailable"}
    monkeypatch.setattr(httpx, "Client", Mock(return_value=client))
    with pytest.raises(RuntimeError, match="Model unavailable"):
        agent_runtime.generate({})

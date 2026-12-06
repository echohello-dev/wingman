"""Exercise Slack conversation routing through the registered bot handlers."""

import os
from unittest.mock import Mock, call, patch

import pytest

with (
    patch.dict(os.environ, {
        "SLACK_BOT_TOKEN": "xoxb-fixture-only",
        "SLACK_SIGNING_SECRET": "fixture-only",
    }),
    patch("slack_sdk.WebClient.auth_test", return_value={
        "ok": True, "bot_id": "BTEST", "user_id": "UBOT", "team_id": "TTEST",
    }),
):
    import app.slack_bot as bot_module


EVENT_TS = "1700000001.000001"
THREAD_TS = "1700000000.000001"
QUESTION = "How do I reset VPN?"


@pytest.fixture
def slack_listeners(monkeypatch):
    listeners = {}

    def event(name):
        def register(listener):
            listeners[name] = listener
            return listener
        return register

    bot = bot_module.slack_bot
    slack = Mock()
    store = Mock()
    rag = Mock()
    monkeypatch.setattr(bot, "app", Mock(event=event))
    monkeypatch.setattr(bot, "client", slack)
    monkeypatch.setattr(bot, "_store_message", store)
    monkeypatch.setattr(bot_module, "rag_engine", rag)
    bot._register_handlers()
    return listeners, slack, store, rag


@pytest.mark.parametrize("thread_ts", [None, THREAD_TS], ids=["top-level", "thread-reply"])
def test_mention_uses_thread_context_and_event_identity(slack_listeners, thread_ts):
    listeners, slack, store, rag = slack_listeners
    event = {"channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "text": f"<@UBOT> {QUESTION}"}
    if thread_ts is not None:
        event["thread_ts"] = thread_ts
    root_ts = thread_ts or EVENT_TS
    messages = [{"ts": root_ts, "user": "UTEST", "text": QUESTION}]
    slack.conversations_replies.return_value = {"messages": messages}

    listeners["app_mention"](event, slack, {"team_id": "TTEST"})

    store.assert_called_once_with(event)
    slack.conversations_replies.assert_called_once_with(channel="CTEST", ts=root_ts)
    assert rag.mock_calls == [
        call.index_slack_thread(messages, "CTEST"),
        call.submit_slack(
            QUESTION, "CTEST", f"TTEST:thread:CTEST:{root_ts}", f"TTEST:mention:CTEST:{EVENT_TS}", root_ts,
        ),
    ]
    slack.chat_postMessage.assert_not_called()


@pytest.mark.parametrize("thread_ts", [None, THREAD_TS], ids=["top-level", "thread-reply"])
def test_dm_preserves_conversation_identity_and_reply_thread(slack_listeners, thread_ts):
    listeners, slack, store, rag = slack_listeners
    event = {"channel": "DTEST", "channel_type": "im", "user": "UTEST", "ts": EVENT_TS, "text": QUESTION}
    if thread_ts is not None:
        event["thread_ts"] = thread_ts

    listeners["message"](event, slack, {"team_id": "TTEST"})

    store.assert_called_once_with(event)
    assert rag.mock_calls == [
        call.submit_slack(
            QUESTION, "DTEST", "TTEST:dm:DTEST:UTEST", f"TTEST:dm:DTEST:{EVENT_TS}", thread_ts or EVENT_TS,
        ),
    ]
    assert slack.mock_calls == []


@pytest.mark.parametrize(
    ("thread_fields", "expected_thread"),
    [({}, EVENT_TS), ({"thread_ts": THREAD_TS}, THREAD_TS)],
    ids=["top-level", "thread-reply"],
)
def test_dm_queue_failure_replies_in_original_thread(slack_listeners, thread_fields, expected_thread):
    listeners, slack, store, rag = slack_listeners
    event = {
        "channel": "DTEST",
        "channel_type": "im",
        "user": "UTEST",
        "ts": EVENT_TS,
        "text": QUESTION,
        **thread_fields,
    }
    rag.submit_slack.side_effect = RuntimeError("queue unavailable")

    listeners["message"](event, slack, {"team_id": "TTEST"})

    store.assert_called_once_with(event)
    rag.submit_slack.assert_called_once_with(
        QUESTION, "DTEST", "TTEST:dm:DTEST:UTEST", f"TTEST:dm:DTEST:{EVENT_TS}", expected_thread,
    )
    slack.chat_postMessage.assert_called_once_with(
        channel="DTEST",
        thread_ts=expected_thread,
        text="I couldn't queue your question. Please try again.",
    )

"""Exercise Slack conversation routing through the registered bot handlers."""

import json
import os
from unittest.mock import Mock, call, patch

import pytest
from slack_sdk.errors import SlackApiError
from slack_sdk.web import SlackResponse
from sqlalchemy.orm import Session

from app.logging_config import JsonFormatter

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
    rag = Mock()
    monkeypatch.setattr(bot, "app", Mock(event=event))
    monkeypatch.setattr(bot, "client", slack)
    monkeypatch.setattr(bot_module, "rag_engine", rag)
    bot._register_handlers()
    return listeners, slack, rag


@pytest.fixture
def store(monkeypatch):
    store = Mock()
    monkeypatch.setattr(bot_module.slack_bot, "_store_message", store)
    return store


@pytest.mark.parametrize("thread_ts", [None, THREAD_TS], ids=["top-level", "thread-reply"])
def test_mention_uses_thread_context_and_event_identity(slack_listeners, store, thread_ts):
    listeners, slack, rag = slack_listeners
    event = {"channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "text": f"<@UBOT> {QUESTION}"}
    if thread_ts is not None:
        event["thread_ts"] = thread_ts
    root_ts = thread_ts or EVENT_TS
    messages = [{"ts": root_ts, "user": "UTEST", "text": QUESTION}]
    slack.conversations_replies.return_value = {"messages": messages}

    listeners["app_mention"](event, slack, {"team_id": "TTEST", "bot_user_id": "UBOT"})

    store.assert_called_once_with(event)
    slack.conversations_replies.assert_called_once_with(channel="CTEST", ts=root_ts, cursor=None, limit=200)
    assert rag.mock_calls == [
        call.index_slack_thread(messages, "CTEST"),
        call.submit_slack(
            QUESTION, "CTEST", f"TTEST:thread:CTEST:{root_ts}", f"TTEST:mention:CTEST:{EVENT_TS}", root_ts,
        ),
    ]
    slack.chat_postMessage.assert_not_called()


def test_mention_indexes_all_thread_pages_before_enqueuing(slack_listeners, store):
    listeners, slack, rag = slack_listeners
    event = {
        "channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "thread_ts": THREAD_TS,
        "text": f"<@UBOT> {QUESTION}",
    }
    root = {"ts": THREAD_TS, "user": "UHELP", "text": "The VPN certificate expired."}
    reply = {"ts": EVENT_TS, "user": "UTEST", "text": QUESTION}
    slack.conversations_replies.side_effect = [
        {"messages": [root], "response_metadata": {"next_cursor": "page-two"}},
        {"messages": [], "response_metadata": {"next_cursor": "page-three"}},
        {"messages": [reply], "response_metadata": {"next_cursor": ""}},
    ]

    listeners["app_mention"](event, slack, {"team_id": "TTEST", "bot_user_id": "UBOT"})

    store.assert_called_once_with(event)
    assert slack.mock_calls == [
        call.conversations_replies(channel="CTEST", ts=THREAD_TS, cursor=None, limit=200),
        call.conversations_replies(channel="CTEST", ts=THREAD_TS, cursor="page-two", limit=200),
        call.conversations_replies(channel="CTEST", ts=THREAD_TS, cursor="page-three", limit=200),
    ]
    assert rag.mock_calls == [
        call.index_slack_thread([root, reply], "CTEST"),
        call.submit_slack(
            QUESTION, "CTEST", f"TTEST:thread:CTEST:{THREAD_TS}", f"TTEST:mention:CTEST:{EVENT_TS}", THREAD_TS,
        ),
    ]


@pytest.mark.parametrize(
    ("returned_cursors", "requested_cursors"),
    [
        (["page-two", "page-two"], [None, "page-two"]),
        (["page-two", "page-three", "page-two"], [None, "page-two", "page-three"]),
    ],
    ids=["repeated-cursor", "cursor-cycle"],
)
def test_mention_keeps_fetched_replies_when_a_cursor_repeats(
    slack_listeners, store, caplog, returned_cursors, requested_cursors,
):
    listeners, slack, rag = slack_listeners
    event = {
        "channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "thread_ts": THREAD_TS,
        "text": f"<@UBOT> {QUESTION}",
    }
    messages = [
        {"ts": THREAD_TS, "user": "UHELP", "text": "The VPN certificate expired."},
        {"ts": EVENT_TS, "user": "UTEST", "text": QUESTION},
        {"ts": "1700000002.000001", "user": "UHELP", "text": "Use the IT portal."},
    ][:len(returned_cursors)]
    slack.conversations_replies.side_effect = [
        {"messages": [message], "response_metadata": {"next_cursor": cursor}}
        for message, cursor in zip(messages, returned_cursors, strict=True)
    ]

    listeners["app_mention"](event, slack, {"team_id": "TTEST", "bot_user_id": "UBOT"})

    assert slack.mock_calls == [
        call.conversations_replies(channel="CTEST", ts=THREAD_TS, cursor=cursor, limit=200)
        for cursor in requested_cursors
    ]
    assert rag.mock_calls == [
        call.index_slack_thread(messages, "CTEST"),
        call.submit_slack(
            QUESTION, "CTEST", f"TTEST:thread:CTEST:{THREAD_TS}", f"TTEST:mention:CTEST:{EVENT_TS}", THREAD_TS,
        ),
    ]
    [record] = caplog.records
    assert record.message == "Slack thread context retrieval stopped"
    assert record.error_type == "RepeatedThreadCursorError"
    assert record.messages_fetched == len(messages)


def test_mention_keeps_fetched_replies_when_a_later_page_fails(slack_listeners, store, caplog):
    listeners, slack, rag = slack_listeners
    event = {
        "channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "thread_ts": THREAD_TS,
        "text": f"<@UBOT> {QUESTION}",
    }
    root = {"ts": THREAD_TS, "user": "UHELP", "text": "The VPN certificate expired."}
    slack.conversations_replies.side_effect = [
        {"messages": [root], "response_metadata": {"next_cursor": "page-two"}},
        RuntimeError("replies unavailable"),
    ]

    listeners["app_mention"](event, slack, {"team_id": "TTEST", "bot_user_id": "UBOT"})

    store.assert_called_once_with(event)
    assert slack.mock_calls == [
        call.conversations_replies(channel="CTEST", ts=THREAD_TS, cursor=None, limit=200),
        call.conversations_replies(channel="CTEST", ts=THREAD_TS, cursor="page-two", limit=200),
    ]
    assert "Slack thread context retrieval stopped" in caplog.text
    assert caplog.records[-1].error_type == "RuntimeError"
    assert rag.mock_calls == [
        call.index_slack_thread([root], "CTEST"),
        call.submit_slack(
            QUESTION, "CTEST", f"TTEST:thread:CTEST:{THREAD_TS}", f"TTEST:mention:CTEST:{EVENT_TS}", THREAD_TS,
        ),
    ]


@pytest.mark.parametrize(
    ("slack_error", "http_status", "has_first_page"),
    [("missing_scope", 200, False), ("ratelimited", 429, True)],
    ids=["missing-scope-on-first-page", "rate-limit-after-first-page"],
)
def test_mention_logs_incomplete_thread_context(
    slack_listeners, store, caplog, slack_error, http_status, has_first_page,
):
    listeners, slack, rag = slack_listeners
    event = {
        "channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "thread_ts": THREAD_TS,
        "text": f"<@UBOT> {QUESTION}",
    }
    fetched = []
    responses = []
    if has_first_page:
        fetched.append({"ts": THREAD_TS, "user": "UHELP", "text": "Private thread context"})
        responses.append({"messages": fetched, "response_metadata": {"next_cursor": "page-two"}})
    response = SlackResponse(
        client=slack, http_verb="GET", api_url="https://slack.com/api/conversations.replies",
        req_args={}, status_code=http_status, headers={},
        data={"ok": False, "error": slack_error, "detail": "Raw Slack response fixture"},
    )
    responses.append(SlackApiError("Thread fetch failed", response))
    slack.conversations_replies.side_effect = responses

    listeners["app_mention"](event, slack, {"team_id": "TTEST", "bot_user_id": "UBOT"})

    store.assert_called_once_with(event)
    assert rag.mock_calls == [
        call.index_slack_thread(fetched, "CTEST"),
        call.submit_slack(
            QUESTION, "CTEST", f"TTEST:thread:CTEST:{THREAD_TS}", f"TTEST:mention:CTEST:{EVENT_TS}", THREAD_TS,
        ),
    ]
    slack.chat_postMessage.assert_not_called()
    [record] = caplog.records
    rendered = JsonFormatter().format(record)
    diagnostic = json.loads(rendered)
    assert diagnostic["level"] == "ERROR"
    assert diagnostic["message"] == "Slack thread context retrieval stopped"
    assert diagnostic["channel_id"] == "CTEST"
    assert diagnostic["thread_ts"] == THREAD_TS
    assert diagnostic["messages_fetched"] == len(fetched)
    assert diagnostic["slack_error"] == slack_error
    assert diagnostic["slack_http_status"] == http_status
    assert "Raw Slack response fixture" not in rendered
    assert "Private thread context" not in rendered


@pytest.mark.parametrize("queue_fails", [False, True], ids=["queued", "queue-failure"])
def test_mention_attempts_queueing_after_thread_indexing_fails(slack_listeners, store, caplog, queue_fails):
    listeners, slack, rag = slack_listeners
    event = {
        "channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "thread_ts": THREAD_TS,
        "text": f"<@UBOT> {QUESTION}",
    }
    messages = [{"ts": THREAD_TS, "user": "UHELP", "text": "Private thread context"}]
    slack.conversations_replies.return_value = {"messages": messages}
    rag.index_slack_thread.side_effect = RuntimeError("Private indexing error details")
    if queue_fails:
        rag.submit_slack.side_effect = RuntimeError("queue unavailable")

    listeners["app_mention"](event, slack, {"team_id": "TTEST", "bot_user_id": "UBOT"})

    store.assert_called_once_with(event)
    assert rag.mock_calls == [
        call.index_slack_thread(messages, "CTEST"),
        call.submit_slack(
            QUESTION, "CTEST", f"TTEST:thread:CTEST:{THREAD_TS}", f"TTEST:mention:CTEST:{EVENT_TS}", THREAD_TS,
        ),
    ]
    diagnostic = json.loads(JsonFormatter().format(caplog.records[0]))
    assert diagnostic["level"] == "ERROR"
    assert diagnostic["message"] == "Slack thread context indexing failed"
    assert diagnostic["channel_id"] == "CTEST"
    assert diagnostic["thread_ts"] == THREAD_TS
    assert diagnostic["error_type"] == "RuntimeError"
    assert "Private indexing error details" not in caplog.text
    if queue_fails:
        assert caplog.messages[-1] == "Failed to enqueue mention"
        slack.chat_postMessage.assert_called_once_with(
            channel="CTEST", thread_ts=THREAD_TS,
            text="I couldn't queue your question. Please try again.",
        )
    else:
        assert caplog.messages == ["Slack thread context indexing failed"]
        slack.chat_postMessage.assert_not_called()


@pytest.mark.parametrize(
    ("text", "bot_identity", "question"),
    [
        ("Can you <@UBOT> help me reset VPN?", {"bot_user_id": "UBOT"}, "Can you help me reset VPN?"),
        (f"{QUESTION} <@UBOT>", {"bot_user_id": "UBOT"}, QUESTION),
        (
            "Ask <@UHELP>, then check <https://example.com|the guide> <@UBOT> about VPN.",
            {"bot_user_id": "UBOT"},
            "Ask <@UHELP>, then check <https://example.com|the guide> about VPN.",
        ),
        ("Can <@UHELP> help with VPN?", {}, "Can <@UHELP> help with VPN?"),
    ],
    ids=["inline", "trailing", "other-slack-markup", "missing-bot-identity"],
)
def test_mention_preserves_question_text(slack_listeners, store, text, bot_identity, question):
    listeners, slack, rag = slack_listeners
    event = {"channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "text": text}
    slack.conversations_replies.return_value = {"messages": []}

    listeners["app_mention"](event, slack, {"team_id": "TTEST", **bot_identity})

    store.assert_called_once_with(event)
    rag.submit_slack.assert_called_once_with(
        question, "CTEST", f"TTEST:thread:CTEST:{EVENT_TS}", f"TTEST:mention:CTEST:{EVENT_TS}", EVENT_TS,
    )
    slack.chat_postMessage.assert_not_called()


@pytest.mark.parametrize(
    ("text", "thread_fields", "expected_thread"),
    [("<@UBOT>", {}, EVENT_TS), ("  <@UBOT> \n", {"thread_ts": THREAD_TS}, THREAD_TS)],
    ids=["top-level", "thread-reply"],
)
def test_mention_without_question_prompts_in_original_thread(
    slack_listeners, store, text, thread_fields, expected_thread,
):
    listeners, slack, rag = slack_listeners
    event = {"channel": "CTEST", "user": "UTEST", "ts": EVENT_TS, "text": text, **thread_fields}
    slack.conversations_replies.return_value = {"messages": []}

    listeners["app_mention"](event, slack, {"team_id": "TTEST", "bot_user_id": "UBOT"})

    store.assert_called_once_with(event)
    assert slack.mock_calls == [
        call.chat_postMessage(
            channel="CTEST", thread_ts=expected_thread,
            text="How can I help you? Please provide a question.",
        ),
    ]
    assert rag.mock_calls == []


@pytest.mark.parametrize("thread_ts", [None, THREAD_TS], ids=["top-level", "thread-reply"])
def test_dm_preserves_conversation_identity_and_reply_thread(slack_listeners, store, thread_ts):
    listeners, slack, rag = slack_listeners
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
def test_dm_queue_failure_replies_in_original_thread(slack_listeners, store, thread_fields, expected_thread):
    listeners, slack, rag = slack_listeners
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


def test_dm_releases_storage_session_after_failed_commit(slack_listeners, monkeypatch, caplog):
    listeners, slack, rag = slack_listeners
    event = {"channel": "DTEST", "channel_type": "im", "user": "UTEST", "ts": EVENT_TS, "text": QUESTION}

    with Session() as session:
        commit = Mock(side_effect=RuntimeError("database unavailable"))
        monkeypatch.setattr(session, "commit", commit)
        monkeypatch.setattr(bot_module, "SessionLocal", lambda: session)

        listeners["message"](event, slack, {"team_id": "TTEST"})

        commit.assert_called_once_with()
        assert not session.in_transaction()

    assert "Error storing message: database unavailable" in caplog.text
    rag.submit_slack.assert_called_once_with(
        QUESTION, "DTEST", "TTEST:dm:DTEST:UTEST", f"TTEST:dm:DTEST:{EVENT_TS}", EVENT_TS,
    )
    slack.chat_postMessage.assert_not_called()

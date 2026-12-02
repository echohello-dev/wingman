"""Offline coverage for the saved Slack message list."""
import os
from datetime import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

with (
    patch.dict(os.environ, {
        "SLACK_BOT_TOKEN": "xoxb-fixture-only",
        "SLACK_SIGNING_SECRET": "fixture-only",
    }),
    patch("slack_sdk.WebClient.auth_test", return_value={
        "ok": True, "bot_id": "BTEST", "user_id": "UTEST", "team_id": "TTEST",
    }),
):
    from app.database import SlackMessage, get_db
    from app.main import app


@pytest.fixture
def messages_client(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    sessions = sessionmaker(bind=engine)

    def get_test_db():
        with sessions() as db:
            yield db

    try:
        SlackMessage.__table__.create(engine)
        with sessions.begin() as db:
            db.add_all([
                SlackMessage(
                    id=1, message_ts="1767258300.000001", channel_id="CHELP", user_id="U1",
                    text="Older help message", created_at=datetime(2026, 1, 1, 9),
                ),
                SlackMessage(
                    id=2, message_ts="1767258000.000002", channel_id="CHELP", user_id="U2",
                    text="Newer help message", created_at=datetime(2026, 1, 1, 9, 1),
                    msg_metadata={"fixture": True},
                ),
                SlackMessage(
                    id=3, message_ts="1767258120.000003", channel_id="COTHER", user_id="U3",
                    text="Newest message from another channel", created_at=datetime(2026, 1, 1, 9, 2),
                ),
            ])
        monkeypatch.setitem(app.dependency_overrides, get_db, get_test_db)
        client = TestClient(app)
        try:
            yield client
        finally:
            client.close()
    finally:
        engine.dispose()


def test_list_returns_recent_messages_in_saved_order(messages_client):
    response = messages_client.get("/api/messages")

    assert response.status_code == 200
    assert [message["id"] for message in response.json()] == [3, 2, 1]
    assert response.json()[1] == {
        "id": 2,
        "message_ts": "1767258000.000002",
        "channel_id": "CHELP",
        "user_id": "U2",
        "text": "Newer help message",
    }


def test_list_filters_channel_before_applying_limit(messages_client):
    response = messages_client.get("/api/messages", params={"channel_id": "CHELP", "limit": 1})

    assert response.status_code == 200
    assert [message["id"] for message in response.json()] == [2]


def test_list_returns_an_empty_array_for_an_unmatched_channel(messages_client):
    response = messages_client.get("/api/messages", params={"channel_id": "CUNKNOWN"})

    assert response.status_code == 200
    assert response.json() == []

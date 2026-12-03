"""Offline contract coverage for the root and health endpoints."""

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
def client():
    with patch.object(main, "init_db", autospec=True), TestClient(main.app) as test_client:
        yield test_client


def test_root_reports_configured_application_identity(client):
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "name": main.settings.APP_NAME,
        "version": main.settings.APP_VERSION,
        "status": "running",
    }


def test_health_reports_healthy(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}

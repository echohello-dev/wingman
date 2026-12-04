"""Prove unmocked Slack calls stop before reaching the transport."""

from unittest.mock import patch

import pytest
from slack_sdk import WebClient
from slack_sdk.socket_mode.builtin import SocketModeClient


def test_unmocked_slack_auth_is_blocked():
    client = WebClient()
    with patch.object(client, "_sync_send", side_effect=AssertionError("HTTP transport reached")) as send:
        with pytest.raises(AssertionError, match="Slack Web API calls must be mocked"):
            client.auth_test()
        send.assert_not_called()


def test_unmocked_slack_socket_mode_is_blocked():
    client = SocketModeClient(app_token="xapp-fixture-only")
    try:
        with patch.object(
            client, "issue_new_wss_url", side_effect=AssertionError("Socket Mode transport reached"),
        ) as issue_url:
            with pytest.raises(AssertionError, match="Slack Socket Mode connections must be mocked"):
                client.connect()
            issue_url.assert_not_called()
    finally:
        client.close()

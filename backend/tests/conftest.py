"""Keep the backend pytest suite offline from Slack."""

import pytest
from slack_sdk import WebClient
from slack_sdk.socket_mode.builtin import SocketModeClient


def _block_slack_api_call(*args, **kwargs):
    raise AssertionError("Slack Web API calls must be mocked in backend tests")


def _block_socket_mode_connection(*args, **kwargs):
    raise AssertionError("Slack Socket Mode connections must be mocked in backend tests")


def pytest_configure(config):
    # Test modules can initialise Slack Bolt during collection.
    patches = pytest.MonkeyPatch()
    config.add_cleanup(patches.undo)
    patches.setattr(WebClient, "api_call", _block_slack_api_call)
    patches.setattr(SocketModeClient, "connect", _block_socket_mode_connection)

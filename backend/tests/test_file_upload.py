"""Offline tests for Slack file upload and processing."""

import os
from unittest.mock import Mock, patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

FIXTURE_TOKEN = "xoxb-fixture-only"
FILE_URL = "https://files.example.test/vpn-guide.txt"
FILE_TEXT = "Use the IT portal to reset VPN."
FILE_EVENT = {"file_id": "FTEST", "channel_id": "CTEST", "user_id": "UTEST"}
SHARE_TS = "1700000000.000001"

with (
    patch.dict(os.environ, {
        "SLACK_BOT_TOKEN": FIXTURE_TOKEN,
        "SLACK_SIGNING_SECRET": "fixture-only",
    }),
    patch("slack_sdk.WebClient.auth_test", return_value={
        "ok": True, "bot_id": "BTEST", "user_id": "UBOT", "team_id": "TTEST",
    }),
):
    import app.slack_bot as bot_module
    from app.database import Document
    from app.slack_bot import slack_bot


@pytest.fixture
def file_upload(monkeypatch):
    engine = create_engine("sqlite://")
    Document.__table__.create(engine)
    sessions = sessionmaker(bind=engine)

    slack = Mock()
    slack.files_info.return_value = {"file": {
        "id": "FTEST",
        "name": "vpn-guide.txt",
        "url_private": FILE_URL,
        "filetype": "txt",
        "mimetype": "text/plain",
        "created": 1700000000,
        "shares": {"public": {"CTEST": [{"ts": SHARE_TS}]}},
    }}
    listeners = {}

    def event(name):
        def register(listener):
            listeners[name] = listener
            return listener
        return register

    download = Mock()
    with patch.object(bot_module.httpx, "Client") as http_client:
        http_client.return_value.__enter__.return_value = download
        index = Mock()
        monkeypatch.setattr(slack_bot, "app", Mock(event=event))
        monkeypatch.setattr(slack_bot, "client", slack)
        monkeypatch.setattr(bot_module.settings, "SLACK_BOT_TOKEN", FIXTURE_TOKEN)
        monkeypatch.setattr(bot_module, "SessionLocal", sessions)
        monkeypatch.setattr(bot_module.rag_engine, "index_document", index)
        slack_bot._register_handlers()
        try:
            yield listeners["file_shared"], sessions, slack, download, index
        finally:
            engine.dispose()


def test_file_shared_saves_and_indexes_download_before_acknowledging(file_upload):
    listener, sessions, slack, download, index = file_upload
    download.get.return_value = httpx.Response(200, content=FILE_TEXT.encode())
    slack.files_info.return_value["file"]["shares"]["public"]["COTHER"] = [
        {"ts": "1700000000.000002"},
    ]
    effects = Mock()
    effects.attach_mock(index, "index")
    effects.attach_mock(slack.reactions_add, "react")

    listener(FILE_EVENT, say=Mock())

    slack.files_info.assert_called_once_with(file="FTEST")
    download.get.assert_called_once_with(FILE_URL, headers={"Authorization": f"Bearer {FIXTURE_TOKEN}"})
    with sessions() as db:
        document = db.query(Document).one()
        assert (document.title, document.content, document.source) == (
            "vpn-guide.txt", FILE_TEXT, "slack_upload",
        )
        assert document.doc_metadata == {
            "channel_id": "CTEST", "user_id": "UTEST", "file_id": "FTEST",
            "file_type": "txt", "uploaded_at": 1700000000,
        }
    index.assert_called_once_with(title="vpn-guide.txt", content=FILE_TEXT, source="slack_upload:CTEST")
    slack.reactions_add.assert_called_once_with(channel="CTEST", timestamp=SHARE_TS, name="white_check_mark")
    assert [effect[0] for effect in effects.mock_calls] == ["index", "react"]


def test_file_shared_without_a_share_in_the_event_channel_skips_acknowledgement(file_upload):
    listener, _, slack, download, index = file_upload
    download.get.return_value = httpx.Response(200, content=FILE_TEXT.encode())
    slack.files_info.return_value["file"]["shares"]["public"] = {
        "COTHER": [{"ts": "1700000000.000002"}],
    }

    listener(FILE_EVENT, say=Mock())

    index.assert_called_once_with(title="vpn-guide.txt", content=FILE_TEXT, source="slack_upload:CTEST")
    slack.reactions_add.assert_not_called()


def test_file_shared_failed_download_skips_saving_indexing_and_acknowledgement(file_upload):
    listener, sessions, slack, download, index = file_upload
    download.get.return_value = httpx.Response(403)

    listener(FILE_EVENT, say=Mock())

    download.get.assert_called_once()
    with sessions() as db:
        assert db.query(Document).count() == 0
    index.assert_not_called()
    slack.reactions_add.assert_not_called()


def test_file_shared_releases_storage_session_after_failed_commit(file_upload, monkeypatch, caplog):
    listener, sessions, slack, download, index = file_upload
    download.get.return_value = httpx.Response(200, content=FILE_TEXT.encode())

    with sessions() as db:
        def fail_commit():
            db.flush()
            raise RuntimeError("database unavailable")

        monkeypatch.setattr(db, "commit", fail_commit)
        monkeypatch.setattr(bot_module, "SessionLocal", lambda: db)

        listener(FILE_EVENT, say=Mock())

        assert not db.in_transaction()

    with sessions() as db:
        assert db.query(Document).count() == 0
    assert "Error processing file: database unavailable" in caplog.text
    assert "Could not index file: vpn-guide.txt" in caplog.text
    index.assert_not_called()
    slack.reactions_add.assert_not_called()


class TestFileContentExtraction:
    """Tests for file content extraction from various formats"""
    
    def test_extract_plain_text(self):
        """Test extracting content from plain text files"""
        content = b"Hello, this is a test file."
        result = slack_bot._extract_file_content(content, "txt", "text/plain")
        
        assert result == "Hello, this is a test file."
    
    def test_extract_markdown(self):
        """Test extracting content from markdown files"""
        content = b"# Title\n\nThis is markdown content."
        result = slack_bot._extract_file_content(content, "md", "text/markdown")
        
        assert "Title" in result
        assert "markdown content" in result
    
    def test_extract_python_file(self):
        """Test extracting content from Python code files"""
        content = b"def hello():\n    return 'world'"
        result = slack_bot._extract_file_content(content, "py", "text/x-python")
        
        assert "def hello" in result
        assert "world" in result
    
    def test_extract_json(self):
        """Test extracting content from JSON files"""
        content = b'{"name": "test", "value": 123}'
        result = slack_bot._extract_file_content(content, "json", "application/json")
        
        assert "name" in result
        assert "test" in result
    
    def test_extract_csv(self):
        """Test extracting content from CSV files"""
        content = b"name,age\nJohn,30\nJane,25"
        result = slack_bot._extract_file_content(content, "csv", "text/csv")
        
        assert "name" in result
        assert "John" in result
        assert "Jane" in result
    
    def test_extract_html(self):
        """Test extracting text content from HTML files"""
        content = b"<html><body><h1>Title</h1><p>Content here</p></body></html>"
        result = slack_bot._extract_file_content(content, "html", "text/html")
        
        # HTML tags should be removed
        assert "<html>" not in result
        assert "<body>" not in result
        # Text content should remain
        assert "Title" in result
        assert "Content here" in result
    
    def test_extract_html_removes_scripts(self):
        """Test that HTML script tags are removed"""
        content = b"<html><script>alert('xss')</script><body>Safe content</body></html>"
        result = slack_bot._extract_file_content(content, "html", "text/html")
        
        assert "alert" not in result
        assert "Safe content" in result
    
    def test_unsupported_file_type(self):
        """Test handling of unsupported file types"""
        content = b"some binary content"
        result = slack_bot._extract_file_content(content, "bin", "application/octet-stream")
        
        # Should return empty string for unsupported types
        assert result == ""
    
    def test_extract_with_encoding_errors(self):
        """Test handling of encoding errors"""
        # Invalid UTF-8 sequence
        content = b"\x80\x81\x82"
        result = slack_bot._extract_file_content(content, "txt", "text/plain")
        
        # Should handle gracefully without crashing
        assert isinstance(result, str)
    
    def test_extract_xml(self):
        """Test extracting content from XML files"""
        content = b"<?xml version='1.0'?><root><item>Test</item></root>"
        result = slack_bot._extract_file_content(content, "xml", "text/xml")
        
        assert "Test" in result
    
    def test_extract_yaml(self):
        """Test extracting content from YAML files"""
        content = b"name: test\nvalue: 123"
        result = slack_bot._extract_file_content(content, "yaml", "text/x-yaml")
        
        assert "name" in result
        assert "test" in result


class TestProcessFileMethod:
    """Tests for file processing and indexing"""
    
    def test_process_file_missing_url(self, file_upload):
        """Test handling of file without URL"""
        file_data = {
            "id": "F123",
            "name": "test.txt"
            # Missing url_private
        }
        
        result = slack_bot._process_and_index_file(file_data, "C123", "U123")
        
        # Should return False when URL is missing
        assert result is False
    
    def test_extract_file_content_empty_bytes(self):
        """Test handling of empty file content"""
        content = b""
        result = slack_bot._extract_file_content(content, "txt", "text/plain")
        
        assert result == ""
    
    def test_javascript_file_extraction(self):
        """Test extracting JavaScript file content"""
        content = b"function test() { return 'hello'; }"
        result = slack_bot._extract_file_content(content, "js", "text/javascript")
        
        assert "function test" in result
        assert "hello" in result
    
    def test_typescript_file_extraction(self):
        """Test extracting TypeScript file content"""
        content = b"const greeting: string = 'hello';"
        result = slack_bot._extract_file_content(content, "ts", "text/typescript")
        
        assert "greeting" in result
        assert "hello" in result
    
    def test_shell_script_extraction(self):
        """Test extracting shell script content"""
        content = b"#!/bin/bash\necho 'Hello World'"
        result = slack_bot._extract_file_content(content, "sh", "text/x-shellscript")
        
        assert "echo" in result
        assert "Hello World" in result

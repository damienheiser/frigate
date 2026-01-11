"""Tests for Telegram cloud storage integration."""

import datetime
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import pytest

from frigate.config.telegram import TelegramConfig
from frigate.integrations.telegram import (
    TelegramClient,
    TelegramError,
    TelegramResponse,
)


class TestTelegramConfig(unittest.TestCase):
    """Tests for TelegramConfig validation."""

    def test_default_values(self):
        """Test default configuration values."""
        config = TelegramConfig()
        assert config.enabled is False
        assert config.bot_token is None
        assert config.chat_id is None
        assert config.api_server == "https://api.telegram.org"
        assert config.upload_clips is True
        assert config.upload_snapshots is True
        assert config.upload_thumbnails is False
        assert config.min_score == 0.0
        assert config.cache_days == 7
        assert config.cache_size_gb == 10.0
        assert config.retry_attempts == 3
        assert config.concurrent_uploads == 2

    def test_valid_bot_token(self):
        """Test valid bot token format."""
        config = TelegramConfig(
            enabled=True,
            bot_token="123456789:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            chat_id=-1001234567890,
        )
        assert ":" in config.bot_token

    def test_invalid_bot_token_no_colon(self):
        """Test invalid bot token without colon."""
        with pytest.raises(ValueError, match="Invalid bot token format"):
            TelegramConfig(
                enabled=True,
                bot_token="invalid_token_no_colon",
                chat_id=-1001234567890,
            )

    def test_invalid_chat_id_zero(self):
        """Test chat ID cannot be zero."""
        with pytest.raises(ValueError, match="Chat ID cannot be 0"):
            TelegramConfig(
                enabled=True,
                bot_token="123456789:ABC-DEF",
                chat_id=0,
            )

    def test_negative_chat_id_valid(self):
        """Test negative chat ID is valid (group chats)."""
        config = TelegramConfig(
            enabled=True,
            bot_token="123456789:ABC-DEF",
            chat_id=-1001234567890,
        )
        assert config.chat_id < 0

    def test_filter_lists_empty_by_default(self):
        """Test filter lists are empty by default (allow all)."""
        config = TelegramConfig()
        assert config.labels == []
        assert config.cameras == []
        assert config.zones == []

    def test_min_score_bounds(self):
        """Test min_score bounds validation."""
        config = TelegramConfig(min_score=0.5)
        assert config.min_score == 0.5

        with pytest.raises(ValueError):
            TelegramConfig(min_score=1.5)

        with pytest.raises(ValueError):
            TelegramConfig(min_score=-0.1)


class TestTelegramClient(unittest.TestCase):
    """Tests for TelegramClient API operations."""

    def setUp(self):
        """Set up test fixtures."""
        self.config = TelegramConfig(
            enabled=True,
            bot_token="123456789:ABC-DEF1234ghIkl",
            chat_id=-1001234567890,
            retry_attempts=2,
        )
        self.client = TelegramClient(self.config)

    def tearDown(self):
        """Clean up."""
        self.client.close()

    def test_base_url_standard_api(self):
        """Test base URL for standard Telegram API."""
        assert "api.telegram.org" in self.client.base_url
        assert self.config.bot_token in self.client.base_url

    def test_base_url_local_api(self):
        """Test base URL detection for local Bot API."""
        config = TelegramConfig(
            enabled=True,
            bot_token="123456789:ABC-DEF",
            chat_id=-100123,
            api_server="http://localhost:8081",
        )
        client = TelegramClient(config)
        assert client.is_local_api is True
        client.close()

    def test_is_local_api_detection(self):
        """Test local API detection."""
        # Standard API
        assert self.client.is_local_api is False

        # Local API variations
        for url in [
            "http://localhost:8081",
            "http://telegram-bot-api:8081",
            "http://192.168.1.100:8081",
        ]:
            config = TelegramConfig(
                enabled=True,
                bot_token="123:ABC",
                chat_id=-100,
                api_server=url,
            )
            client = TelegramClient(config)
            assert client.is_local_api is True
            client.close()

    @patch("frigate.integrations.telegram.requests.Session")
    def test_send_photo_success(self, mock_session_class):
        """Test successful photo upload."""
        mock_session = MagicMock()
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "ok": True,
            "result": {
                "message_id": 12345,
                "photo": [
                    {"file_id": "small_photo_id", "file_size": 1000},
                    {"file_id": "large_photo_id", "file_size": 5000},
                ],
            },
        }
        mock_session.post.return_value = mock_response
        mock_session_class.return_value = mock_session

        # Create new client with mocked session
        client = TelegramClient(self.config)
        client._session = mock_session

        result = client.send_photo(b"fake_photo_data", "Test caption")

        assert result.success is True
        assert result.message_id == 12345
        assert result.file_id == "large_photo_id"  # Should get largest

    @patch("frigate.integrations.telegram.requests.Session")
    def test_send_photo_failure(self, mock_session_class):
        """Test photo upload failure."""
        mock_session = MagicMock()
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "ok": False,
            "description": "Bad Request: chat not found",
        }
        mock_response.status_code = 400
        mock_session.post.return_value = mock_response
        mock_session_class.return_value = mock_session

        client = TelegramClient(self.config)
        client._session = mock_session

        result = client.send_photo(b"fake_photo_data", "Test caption")

        assert result.success is False
        assert "chat not found" in result.error

    @patch("frigate.integrations.telegram.requests.Session")
    def test_send_video_file_not_found(self, mock_session_class):
        """Test video upload with missing file."""
        result = self.client.send_video("/nonexistent/video.mp4", "caption")
        assert result.success is False
        assert "not found" in result.error.lower()

    @patch("frigate.integrations.telegram.requests.Session")
    def test_send_video_success(self, mock_session_class):
        """Test successful video upload."""
        mock_session = MagicMock()
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "ok": True,
            "result": {
                "message_id": 12346,
                "video": {"file_id": "video_file_id", "file_size": 50000},
            },
        }
        mock_session.post.return_value = mock_response
        mock_session_class.return_value = mock_session

        # Create temp video file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"fake video content")
            temp_path = f.name

        try:
            client = TelegramClient(self.config)
            client._session = mock_session
            result = client.send_video(temp_path, "Test video")

            assert result.success is True
            assert result.message_id == 12346
        finally:
            os.unlink(temp_path)

    @patch("frigate.integrations.telegram.requests.Session")
    def test_get_file_success(self, mock_session_class):
        """Test file download."""
        mock_session = MagicMock()

        # First call: getFile
        get_file_response = MagicMock()
        get_file_response.json.return_value = {
            "ok": True,
            "result": {"file_path": "photos/file_123.jpg"},
        }

        # Second call: download
        download_response = MagicMock()
        download_response.content = b"downloaded file content"
        download_response.raise_for_status = MagicMock()

        mock_session.get.side_effect = [get_file_response, download_response]
        mock_session_class.return_value = mock_session

        client = TelegramClient(self.config)
        client._session = mock_session

        result = client.get_file("test_file_id")

        assert result == b"downloaded file content"

    @patch("frigate.integrations.telegram.requests.Session")
    def test_delete_message_success(self, mock_session_class):
        """Test message deletion."""
        mock_session = MagicMock()
        mock_response = MagicMock()
        mock_response.json.return_value = {"ok": True, "result": True}
        mock_session.post.return_value = mock_response
        mock_session_class.return_value = mock_session

        client = TelegramClient(self.config)
        client._session = mock_session

        result = client.delete_message(12345)
        assert result is True

    @patch("frigate.integrations.telegram.requests.Session")
    def test_get_me_success(self, mock_session_class):
        """Test bot info retrieval."""
        mock_session = MagicMock()
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "ok": True,
            "result": {
                "id": 123456789,
                "is_bot": True,
                "first_name": "TestBot",
                "username": "test_bot",
            },
        }
        mock_session.get.return_value = mock_response
        mock_session_class.return_value = mock_session

        client = TelegramClient(self.config)
        client._session = mock_session

        result = client.get_me()
        assert result["is_bot"] is True
        assert result["username"] == "test_bot"


class TestTelegramCaptionFormatting(unittest.TestCase):
    """Tests for caption formatting with hashtags."""

    def test_basic_caption(self):
        """Test basic caption generation."""
        caption = TelegramClient.format_caption(
            camera="front_door",
            label="person",
            score=0.95,
            timestamp=datetime.datetime(2024, 1, 15, 14, 32, 15),
        )

        assert "#person" in caption
        assert "#front_door" in caption
        assert "95%" in caption
        assert "2024-01-15" in caption

    def test_caption_with_zones(self):
        """Test caption with zone hashtags."""
        caption = TelegramClient.format_caption(
            camera="backyard",
            label="car",
            score=0.88,
            timestamp=datetime.datetime(2024, 1, 15, 14, 32, 15),
            zones=["driveway", "street"],
        )

        assert "#driveway" in caption
        assert "#street" in caption
        assert "Zones: driveway, street" in caption

    def test_caption_with_sub_label(self):
        """Test caption with recognized identity."""
        caption = TelegramClient.format_caption(
            camera="entrance",
            label="person",
            score=0.92,
            timestamp=datetime.datetime(2024, 1, 15, 14, 32, 15),
            sub_label="John Smith",
        )

        assert "Identified: John Smith" in caption

    def test_caption_with_attributes(self):
        """Test caption with attributes."""
        caption = TelegramClient.format_caption(
            camera="gate",
            label="person",
            score=0.87,
            timestamp=datetime.datetime(2024, 1, 15, 14, 32, 15),
            attributes={"age": "adult", "gender": "male"},
        )

        assert "Attributes:" in caption
        assert "age:adult" in caption

    def test_camera_name_sanitization(self):
        """Test camera names are sanitized for hashtags."""
        caption = TelegramClient.format_caption(
            camera="front-door_cam",
            label="person",
            score=0.9,
            timestamp=datetime.datetime(2024, 1, 15, 14, 32, 15),
        )

        # Hashtags should use underscores
        assert "#front_door_cam" in caption


class TestTelegramResponse(unittest.TestCase):
    """Tests for TelegramResponse dataclass."""

    def test_success_response(self):
        """Test successful response."""
        response = TelegramResponse(
            success=True,
            message_id=12345,
            file_id="ABC123",
            file_size=5000,
        )
        assert response.success is True
        assert response.error is None

    def test_error_response(self):
        """Test error response."""
        response = TelegramResponse(
            success=False,
            error="Bad request",
        )
        assert response.success is False
        assert response.message_id is None


class TestTelegramError(unittest.TestCase):
    """Tests for TelegramError exception."""

    def test_error_with_status_code(self):
        """Test error with HTTP status code."""
        error = TelegramError("Not found", status_code=404)
        assert str(error) == "Not found"
        assert error.status_code == 404

    def test_error_without_status_code(self):
        """Test error without status code."""
        error = TelegramError("Connection failed")
        assert str(error) == "Connection failed"
        assert error.status_code is None


if __name__ == "__main__":
    unittest.main()

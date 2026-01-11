"""Telegram Bot API client for cloud storage integration."""

import datetime
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from requests.exceptions import RequestException

from frigate.config.telegram import TelegramConfig

logger = logging.getLogger(__name__)


@dataclass
class TelegramResponse:
    """Response from Telegram API."""

    success: bool
    message_id: Optional[int] = None
    file_id: Optional[str] = None
    file_size: Optional[int] = None
    error: Optional[str] = None


class TelegramClient:
    """Client for Telegram Bot API with support for local-bot-api server.

    Supports uploading photos, videos, and documents to Telegram for cloud storage.
    When using local-bot-api server, file size limits are removed (up to 2GB).
    """

    # Standard Telegram Bot API limits
    PHOTO_MAX_SIZE = 10 * 1024 * 1024  # 10 MB
    VIDEO_MAX_SIZE = 50 * 1024 * 1024  # 50 MB via standard API
    DOCUMENT_MAX_SIZE = 50 * 1024 * 1024  # 50 MB via standard API

    # Local Bot API limits (effectively unlimited up to 2GB)
    LOCAL_API_MAX_SIZE = 2000 * 1024 * 1024  # 2 GB

    def __init__(self, config: TelegramConfig) -> None:
        """Initialize Telegram client.

        Args:
            config: Telegram configuration
        """
        self.config = config
        self.bot_token = config.bot_token
        self.chat_id = config.chat_id
        self.api_server = config.api_server.rstrip("/")
        self.retry_attempts = config.retry_attempts

        # Detect if using local-bot-api (different URL format and limits)
        self.is_local_api = "api.telegram.org" not in self.api_server

        self._session: Optional[requests.Session] = None

    @property
    def session(self) -> requests.Session:
        """Lazy-initialize requests session."""
        if self._session is None:
            self._session = requests.Session()
            # Set reasonable timeouts for large file uploads
            self._session.timeout = (30, 300)  # connect, read
        return self._session

    @property
    def base_url(self) -> str:
        """Get base URL for API calls."""
        if self.is_local_api:
            # Local Bot API uses different path structure
            return f"{self.api_server}/bot{self.bot_token}"
        return f"{self.api_server}/bot{self.bot_token}"

    def _make_request(
        self,
        method: str,
        endpoint: str,
        data: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Any]] = None,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Make API request with retry logic.

        Args:
            method: HTTP method (GET, POST)
            endpoint: API endpoint
            data: Form data
            files: Files to upload
            timeout: Request timeout in seconds

        Returns:
            API response as dict

        Raises:
            TelegramError: If request fails after all retries
        """
        url = f"{self.base_url}/{endpoint}"

        for attempt in range(self.retry_attempts):
            try:
                if method == "GET":
                    response = self.session.get(url, params=data, timeout=timeout)
                else:
                    response = self.session.post(
                        url, data=data, files=files, timeout=timeout
                    )

                result = response.json()

                if result.get("ok"):
                    return result.get("result", {})

                error_msg = result.get("description", "Unknown error")
                logger.warning(
                    f"Telegram API error (attempt {attempt + 1}/{self.retry_attempts}): {error_msg}"
                )

                # Don't retry on client errors (4xx)
                if 400 <= response.status_code < 500:
                    raise TelegramError(error_msg, response.status_code)

            except RequestException as e:
                logger.warning(
                    f"Telegram request failed (attempt {attempt + 1}/{self.retry_attempts}): {e}"
                )
                if attempt == self.retry_attempts - 1:
                    raise TelegramError(f"Request failed: {e}")

            # Exponential backoff
            if attempt < self.retry_attempts - 1:
                time.sleep(2**attempt)

        raise TelegramError("Max retries exceeded")

    def send_photo(
        self,
        photo: bytes,
        caption: str,
        filename: str = "snapshot.jpg",
    ) -> TelegramResponse:
        """Upload a photo to Telegram.

        Args:
            photo: Photo bytes (JPEG, PNG, etc.)
            caption: Photo caption (supports Markdown)
            filename: Filename for the photo

        Returns:
            TelegramResponse with message_id and file_id
        """
        if not self.is_local_api and len(photo) > self.PHOTO_MAX_SIZE:
            logger.warning(
                f"Photo size ({len(photo)} bytes) exceeds limit. "
                "Consider using local-bot-api for larger files."
            )

        try:
            result = self._make_request(
                "POST",
                "sendPhoto",
                data={
                    "chat_id": self.chat_id,
                    "caption": caption,
                    "parse_mode": "Markdown",
                },
                files={"photo": (filename, photo, "image/jpeg")},
                timeout=60,
            )

            photo_data = result.get("photo", [{}])[-1]  # Get largest photo
            return TelegramResponse(
                success=True,
                message_id=result.get("message_id"),
                file_id=photo_data.get("file_id"),
                file_size=photo_data.get("file_size"),
            )

        except TelegramError as e:
            logger.error(f"Failed to send photo: {e}")
            return TelegramResponse(success=False, error=str(e))

    def send_video(
        self,
        video_path: str,
        caption: str,
        thumbnail: Optional[bytes] = None,
        duration: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> TelegramResponse:
        """Upload a video to Telegram.

        Args:
            video_path: Path to video file
            caption: Video caption (supports Markdown)
            thumbnail: Optional thumbnail bytes
            duration: Video duration in seconds
            width: Video width
            height: Video height

        Returns:
            TelegramResponse with message_id and file_id
        """
        video_path = Path(video_path)
        if not video_path.exists():
            return TelegramResponse(success=False, error=f"Video not found: {video_path}")

        file_size = video_path.stat().st_size
        max_size = self.LOCAL_API_MAX_SIZE if self.is_local_api else self.VIDEO_MAX_SIZE

        if file_size > max_size:
            logger.warning(
                f"Video size ({file_size} bytes) exceeds limit ({max_size} bytes). "
                "Uploading as document instead."
            )
            return self.send_document(str(video_path), caption)

        try:
            data = {
                "chat_id": self.chat_id,
                "caption": caption,
                "parse_mode": "Markdown",
            }

            if duration:
                data["duration"] = duration
            if width:
                data["width"] = width
            if height:
                data["height"] = height

            files: Dict[str, Any] = {
                "video": (video_path.name, open(video_path, "rb"), "video/mp4")
            }

            if thumbnail:
                files["thumbnail"] = ("thumb.jpg", thumbnail, "image/jpeg")

            # Longer timeout for video uploads
            timeout = max(120, file_size // (100 * 1024))  # ~100KB/s minimum

            result = self._make_request(
                "POST",
                "sendVideo",
                data=data,
                files=files,
                timeout=timeout,
            )

            video_data = result.get("video", {})
            return TelegramResponse(
                success=True,
                message_id=result.get("message_id"),
                file_id=video_data.get("file_id"),
                file_size=video_data.get("file_size"),
            )

        except TelegramError as e:
            logger.error(f"Failed to send video: {e}")
            return TelegramResponse(success=False, error=str(e))

    def send_document(
        self,
        file_path: str,
        caption: str,
        thumbnail: Optional[bytes] = None,
    ) -> TelegramResponse:
        """Upload a file as document to Telegram.

        Use this for files that exceed video limits or non-media files.

        Args:
            file_path: Path to file
            caption: Document caption (supports Markdown)
            thumbnail: Optional thumbnail bytes

        Returns:
            TelegramResponse with message_id and file_id
        """
        file_path = Path(file_path)
        if not file_path.exists():
            return TelegramResponse(success=False, error=f"File not found: {file_path}")

        file_size = file_path.stat().st_size
        max_size = self.LOCAL_API_MAX_SIZE if self.is_local_api else self.DOCUMENT_MAX_SIZE

        if file_size > max_size:
            return TelegramResponse(
                success=False,
                error=f"File too large ({file_size} bytes). Max: {max_size} bytes. "
                "Use local-bot-api for larger files.",
            )

        try:
            files: Dict[str, Any] = {
                "document": (file_path.name, open(file_path, "rb"), "application/octet-stream")
            }

            if thumbnail:
                files["thumbnail"] = ("thumb.jpg", thumbnail, "image/jpeg")

            # Longer timeout for large uploads
            timeout = max(120, file_size // (100 * 1024))

            result = self._make_request(
                "POST",
                "sendDocument",
                data={
                    "chat_id": self.chat_id,
                    "caption": caption,
                    "parse_mode": "Markdown",
                },
                files=files,
                timeout=timeout,
            )

            doc_data = result.get("document", {})
            return TelegramResponse(
                success=True,
                message_id=result.get("message_id"),
                file_id=doc_data.get("file_id"),
                file_size=doc_data.get("file_size"),
            )

        except TelegramError as e:
            logger.error(f"Failed to send document: {e}")
            return TelegramResponse(success=False, error=str(e))

    def get_file(self, file_id: str) -> Optional[bytes]:
        """Download a file from Telegram by file_id.

        Args:
            file_id: Telegram file identifier

        Returns:
            File bytes or None if download fails
        """
        try:
            # Get file path from Telegram
            result = self._make_request(
                "GET",
                "getFile",
                data={"file_id": file_id},
                timeout=30,
            )

            file_path = result.get("file_path")
            if not file_path:
                logger.error(f"No file_path in getFile response for {file_id}")
                return None

            # Download the file
            if self.is_local_api:
                # Local Bot API serves files directly
                download_url = f"{self.api_server}/file/bot{self.bot_token}/{file_path}"
            else:
                download_url = f"https://api.telegram.org/file/bot{self.bot_token}/{file_path}"

            response = self.session.get(download_url, timeout=300)
            response.raise_for_status()
            return response.content

        except (TelegramError, RequestException) as e:
            logger.error(f"Failed to download file {file_id}: {e}")
            return None

    def delete_message(self, message_id: int) -> bool:
        """Delete a message from Telegram.

        Args:
            message_id: Message ID to delete

        Returns:
            True if deleted successfully
        """
        try:
            self._make_request(
                "POST",
                "deleteMessage",
                data={
                    "chat_id": self.chat_id,
                    "message_id": message_id,
                },
                timeout=30,
            )
            return True
        except TelegramError as e:
            logger.error(f"Failed to delete message {message_id}: {e}")
            return False

    def get_me(self) -> Optional[Dict[str, Any]]:
        """Get bot information (useful for testing connectivity).

        Returns:
            Bot info dict or None if failed
        """
        try:
            return self._make_request("GET", "getMe", timeout=10)
        except TelegramError:
            return None

    @staticmethod
    def format_caption(
        camera: str,
        label: str,
        score: float,
        timestamp: datetime.datetime,
        zones: Optional[List[str]] = None,
        sub_label: Optional[str] = None,
        attributes: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Format event data as a searchable Telegram caption.

        Uses hashtags for easy searching in Telegram.

        Args:
            camera: Camera name
            label: Detection label (person, car, etc.)
            score: Detection confidence score
            timestamp: Event timestamp
            zones: List of zones entered
            sub_label: Sub-label (face name, license plate)
            attributes: Additional attributes

        Returns:
            Formatted caption string with hashtags
        """
        # Build hashtags (lowercase, underscores for spaces)
        hashtags = [
            f"#{label.lower().replace(' ', '_')}",
            f"#{camera.lower().replace(' ', '_').replace('-', '_')}",
        ]

        if zones:
            for zone in zones:
                hashtags.append(f"#{zone.lower().replace(' ', '_').replace('-', '_')}")

        # Format main info
        lines = [
            " ".join(hashtags),
            f"Score: {score:.0%} | {timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
        ]

        if zones:
            lines.append(f"Zones: {', '.join(zones)}")

        if sub_label:
            lines.append(f"Identified: {sub_label}")

        if attributes:
            attr_strs = [f"{k}:{v}" for k, v in attributes.items() if v]
            if attr_strs:
                lines.append(f"Attributes: {', '.join(attr_strs)}")

        return "\n".join(lines)

    def close(self) -> None:
        """Close the HTTP session."""
        if self._session:
            self._session.close()
            self._session = None


class TelegramError(Exception):
    """Exception raised for Telegram API errors."""

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code

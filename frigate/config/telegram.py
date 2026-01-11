"""Telegram cloud storage configuration."""

from typing import List, Optional

from pydantic import Field, field_validator

from .base import FrigateBaseModel
from .env import EnvString

__all__ = ["TelegramConfig"]


class TelegramConfig(FrigateBaseModel):
    """Configuration for Telegram cloud storage integration.

    This feature uploads clips and snapshots to a Telegram group for permanent
    cloud storage. It maintains a local cache for fast retrieval and supports
    prefetching for smooth playback.

    For large files (>50MB), use a local Telegram Bot API server by setting
    api_server to your local-bot-api URL (e.g., "http://telegram-bot-api:8081").
    """

    enabled: bool = Field(default=False, title="Enable Telegram cloud storage.")
    bot_token: Optional[EnvString] = Field(
        default=None,
        title="Telegram Bot API token.",
        description="Create a bot via @BotFather and get the token. Supports environment variables.",
    )
    chat_id: Optional[int] = Field(
        default=None,
        title="Telegram chat/group ID for uploads.",
        description="Add bot to a group and get the chat ID. Use negative numbers for groups.",
    )
    api_server: str = Field(
        default="https://api.telegram.org",
        title="Telegram Bot API server URL.",
        description="Use 'http://telegram-bot-api:8081' for local-bot-api (removes 50MB limit).",
    )

    # Upload settings
    upload_clips: bool = Field(
        default=True, title="Upload video clips for events."
    )
    upload_snapshots: bool = Field(
        default=True, title="Upload snapshot images for events."
    )
    upload_thumbnails: bool = Field(
        default=False, title="Upload thumbnail images for events."
    )

    # Filtering
    min_score: float = Field(
        default=0.0,
        title="Minimum detection score to upload.",
        ge=0.0,
        le=1.0,
    )
    labels: List[str] = Field(
        default_factory=list,
        title="Only upload events with these labels.",
        description="Empty list means all labels.",
    )
    cameras: List[str] = Field(
        default_factory=list,
        title="Only upload events from these cameras.",
        description="Empty list means all cameras.",
    )
    zones: List[str] = Field(
        default_factory=list,
        title="Only upload events that entered these zones.",
        description="Empty list means all zones.",
    )

    # Cache settings
    cache_days: int = Field(
        default=7,
        title="Days to keep media in local cache.",
        ge=1,
    )
    cache_size_gb: float = Field(
        default=10.0,
        title="Maximum local cache size in GB.",
        gt=0.0,
    )
    prefetch_enabled: bool = Field(
        default=True,
        title="Enable prefetching for timeline playback.",
        description="Preloads nearby media when viewing timeline for smoother playback.",
    )

    # Upload behavior
    retry_attempts: int = Field(
        default=3,
        title="Number of upload retry attempts on failure.",
        ge=1,
        le=10,
    )
    concurrent_uploads: int = Field(
        default=2,
        title="Maximum concurrent upload workers.",
        ge=1,
        le=5,
    )
    delete_local_after_upload: bool = Field(
        default=False,
        title="Delete local media after successful upload.",
        description="WARNING: Enables cloud-only storage. Requires reliable network.",
    )

    @field_validator("bot_token")
    @classmethod
    def validate_bot_token(cls, v: Optional[str]) -> Optional[str]:
        """Validate bot token format if provided."""
        if v is not None and v != "":
            # Bot tokens have format: 123456789:ABC-DEF1234ghIkl-zyx57W2v1u123ew11
            if ":" not in v:
                raise ValueError(
                    "Invalid bot token format. Expected format: 123456789:ABC..."
                )
        return v

    @field_validator("chat_id")
    @classmethod
    def validate_chat_id(cls, v: Optional[int]) -> Optional[int]:
        """Validate chat ID if provided."""
        if v is not None and v == 0:
            raise ValueError("Chat ID cannot be 0.")
        return v

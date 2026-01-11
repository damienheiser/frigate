"""HTTP/CGI PTZ camera control configuration."""

from enum import Enum
from typing import Optional

from pydantic import Field

from ..base import FrigateBaseModel
from ..env import EnvString

__all__ = ["HttpPtzConfig", "HttpPtzProtocolEnum"]


class HttpPtzProtocolEnum(str, Enum):
    """Supported HTTP PTZ protocols."""

    hikvision = "hikvision"  # ISAPI protocol
    dahua = "dahua"  # Dahua HTTP API
    reolink = "reolink"  # Reolink REST API
    generic = "generic"  # Generic CGI with custom URLs


class HttpPtzConfig(FrigateBaseModel):
    """Configuration for HTTP/CGI-based PTZ camera control.

    Use this when ONVIF is not available or not working properly.
    Supports common camera brands with their HTTP/CGI APIs.
    """

    enabled: bool = Field(
        default=False,
        title="Enable HTTP PTZ control.",
        description="Use HTTP/CGI commands instead of ONVIF for PTZ control.",
    )
    protocol: HttpPtzProtocolEnum = Field(
        default=HttpPtzProtocolEnum.generic,
        title="Camera protocol.",
        description="Select your camera brand's protocol for proper API formatting.",
    )
    host: str = Field(
        default="",
        title="Camera host.",
        description="IP address or hostname of the camera. If empty, uses the camera's detect URL host.",
    )
    port: int = Field(
        default=80,
        title="HTTP port.",
        description="Port for HTTP API access.",
    )
    user: Optional[EnvString] = Field(
        default=None,
        title="Username.",
        description="Username for camera authentication.",
    )
    password: Optional[EnvString] = Field(
        default=None,
        title="Password.",
        description="Password for camera authentication.",
    )
    channel: int = Field(
        default=1,
        title="Camera channel.",
        description="Channel number for multi-channel devices (1-based).",
        ge=1,
    )
    move_speed: float = Field(
        default=0.5,
        title="Movement speed.",
        description="Speed of pan/tilt movements (0.0-1.0).",
        ge=0.0,
        le=1.0,
    )
    zoom_speed: float = Field(
        default=0.5,
        title="Zoom speed.",
        description="Speed of zoom movements (0.0-1.0).",
        ge=0.0,
        le=1.0,
    )
    # Generic protocol custom URLs (only used when protocol=generic)
    move_relative_url: str = Field(
        default="",
        title="Relative move URL template.",
        description="URL for relative PTZ moves. Placeholders: {pan}, {tilt}, {zoom}, {speed}",
    )
    move_absolute_url: str = Field(
        default="",
        title="Absolute move URL template.",
        description="URL for absolute PTZ moves. Placeholders: {pan}, {tilt}, {zoom}, {speed}",
    )
    preset_url: str = Field(
        default="",
        title="Preset URL template.",
        description="URL for going to a preset. Placeholders: {preset}",
    )
    stop_url: str = Field(
        default="",
        title="Stop URL template.",
        description="URL to stop PTZ movement.",
    )
    status_url: str = Field(
        default="",
        title="Status URL template.",
        description="URL to get PTZ status.",
    )
    # TLS settings
    tls: bool = Field(
        default=False,
        title="Use HTTPS.",
        description="Use HTTPS instead of HTTP.",
    )
    verify_ssl: bool = Field(
        default=True,
        title="Verify SSL certificates.",
        description="Verify SSL certificates when using HTTPS.",
    )

"""Pydantic models for camera discovery configuration and candidate results.

Discovery produces *candidates* — not upstream CameraProfileConfig objects.
Upstream profiles are partial-config overrides layered onto an already
configured camera (see frigate/config/camera/profile.py); discovery produces
review-and-promote suggestions for cameras not yet in config, so a distinct
type is the honest representation. A user then promotes a candidate into a
real CameraConfig via the existing config edit UI.
"""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["DiscoveryConfig", "DiscoveredCameraCandidate"]


class _DiscoveryBaseModel(BaseModel):
    """Minimal base mirroring frigate.config.base.FrigateBaseModel.

    We intentionally do NOT subclass FrigateBaseModel here because importing
    it pulls in the full frigate.config package (and its ffmpeg/version
    transitive deps) via frigate/config/__init__.py's star re-exports. Keeping
    discovery importable standalone is useful for unit tests and keeps the
    discovery module's own import graph minimal.
    """

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class DiscoveryConfig(_DiscoveryBaseModel):
    """Configuration for the camera auto-discovery subsystem."""

    enabled: bool = Field(
        default=False,
        title="Enable camera discovery",
        description=(
            "Enable the camera discovery subsystem. When disabled, the "
            "discovery service is not initialized and the /discovery/* "
            "API endpoints return 503."
        ),
    )
    ws_discovery_timeout: float = Field(
        default=5.0,
        title="WS-Discovery timeout (seconds)",
        description="How long to wait for WS-Discovery ProbeMatch responses.",
    )
    port_scan_enabled: bool = Field(
        default=True,
        title="Enable port scan fallback",
        description=(
            "Scan common camera ports on the detected local subnet as a "
            "fallback for cameras that do not respond to WS-Discovery."
        ),
    )
    port_scan_timeout: float = Field(
        default=2.0,
        title="Port scan timeout per host (seconds)",
        description="Connection timeout for each port probe during subnet scan.",
    )
    subnet: Optional[str] = Field(
        default=None,
        title="Subnet to scan",
        description=(
            "Subnet in CIDR notation (e.g. 192.168.1.0/24). If unset, the "
            "local /24 is auto-detected at scan time."
        ),
    )


class DiscoveredCameraCandidate(_DiscoveryBaseModel):
    """A single camera discovered on the network, ready for user review.

    Candidates are NOT active cameras. They represent a proposal that the
    user can inspect (via the /discovery/results API) and then promote into
    a real CameraConfig via the standard config edit UI.
    """

    candidate_id: str = Field(
        title="Candidate ID",
        description=(
            "Stable identifier derived from discovery output, suitable as "
            "the machine name for a promoted camera (e.g. discovered-<brand>-<ip>)."
        ),
    )
    friendly_name: str = Field(
        title="Friendly name",
        description="Human-readable label for the discovered camera.",
    )
    ip: str = Field(title="IP address")
    manufacturer: Optional[str] = Field(default=None, title="Manufacturer")
    model: Optional[str] = Field(default=None, title="Model")
    hardware_id: Optional[str] = Field(default=None, title="Hardware ID")
    protocols: list[str] = Field(
        default_factory=list,
        title="Detected protocols",
        description="Subset of: onvif, rtsp, http.",
    )
    onvif_port: Optional[int] = Field(default=None, title="ONVIF port")
    rtsp_port: Optional[int] = Field(default=None, title="RTSP port")
    http_port: Optional[int] = Field(default=None, title="HTTP port")
    xaddrs: list[str] = Field(
        default_factory=list,
        title="ONVIF service endpoints",
    )
    suggested_rtsp_paths: list[str] = Field(
        default_factory=list,
        title="Suggested RTSP paths",
        description="Brand-specific RTSP paths to try when building the stream URL.",
    )
    requires_auth: bool = Field(
        default=True,
        title="Requires authentication",
        description="Whether the camera requires credentials to access streams.",
    )

    @classmethod
    def from_discovered_device(cls, device) -> "DiscoveredCameraCandidate":
        """Build a candidate from a NetworkCameraScanner DiscoveredDevice."""
        brand_slug = (device.manufacturer or "camera").lower().replace(" ", "-")
        candidate_id = f"discovered-{brand_slug}-{device.ip.replace('.', '-')}"
        friendly_bits = [device.manufacturer, device.model, device.ip]
        friendly_name = " ".join(b for b in friendly_bits if b)
        return cls(
            candidate_id=candidate_id,
            friendly_name=friendly_name or f"Camera at {device.ip}",
            ip=device.ip,
            manufacturer=device.manufacturer,
            model=device.model,
            hardware_id=device.hardware_id,
            protocols=list(device.protocols),
            onvif_port=device.onvif_port,
            rtsp_port=device.rtsp_port,
            http_port=device.http_port,
            xaddrs=list(device.xaddrs),
        )

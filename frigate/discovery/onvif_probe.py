"""Enhanced ONVIF probing for detailed camera information."""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Try to import onvif library
try:
    from onvif import ONVIFCamera
    from onvif.exceptions import ONVIFError
    from zeep.exceptions import Fault, TransportError

    ONVIF_AVAILABLE = True
except ImportError:
    ONVIF_AVAILABLE = False
    logger.debug("python-onvif-zeep not available, ONVIF probing disabled")


@dataclass
class StreamProfile:
    """Video stream profile information."""

    token: str
    name: str
    encoding: str = "H264"
    resolution_width: int = 1920
    resolution_height: int = 1080
    fps: float = 30.0
    bitrate: Optional[int] = None
    quality: Optional[float] = None
    stream_uri: Optional[str] = None
    audio_encoding: Optional[str] = None
    audio_sample_rate: Optional[int] = None

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "token": self.token,
            "name": self.name,
            "encoding": self.encoding,
            "resolution": f"{self.resolution_width}x{self.resolution_height}",
            "fps": self.fps,
            "bitrate": self.bitrate,
            "quality": self.quality,
            "stream_uri": self.stream_uri,
            "audio": {
                "encoding": self.audio_encoding,
                "sample_rate": self.audio_sample_rate,
            }
            if self.audio_encoding
            else None,
        }


@dataclass
class PTZCapability:
    """PTZ capability information."""

    supported: bool = False
    continuous_pan_tilt: bool = False
    continuous_zoom: bool = False
    relative_pan_tilt: bool = False
    relative_zoom: bool = False
    absolute_pan_tilt: bool = False
    absolute_zoom: bool = False
    presets: list[dict] = field(default_factory=list)
    home_supported: bool = False

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "supported": self.supported,
            "continuous_pan_tilt": self.continuous_pan_tilt,
            "continuous_zoom": self.continuous_zoom,
            "relative_pan_tilt": self.relative_pan_tilt,
            "relative_zoom": self.relative_zoom,
            "absolute_pan_tilt": self.absolute_pan_tilt,
            "absolute_zoom": self.absolute_zoom,
            "presets": self.presets,
            "home_supported": self.home_supported,
        }


@dataclass
class OnvifProbeResult:
    """Complete ONVIF probe result."""

    success: bool = False
    error: Optional[str] = None
    ip: str = ""
    port: int = 8000
    manufacturer: Optional[str] = None
    model: Optional[str] = None
    firmware_version: Optional[str] = None
    serial_number: Optional[str] = None
    hardware_id: Optional[str] = None
    profiles: list[StreamProfile] = field(default_factory=list)
    ptz: PTZCapability = field(default_factory=PTZCapability)
    capabilities: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "success": self.success,
            "error": self.error,
            "ip": self.ip,
            "port": self.port,
            "device": {
                "manufacturer": self.manufacturer,
                "model": self.model,
                "firmware_version": self.firmware_version,
                "serial_number": self.serial_number,
                "hardware_id": self.hardware_id,
            },
            "profiles": [p.to_dict() for p in self.profiles],
            "ptz": self.ptz.to_dict(),
            "capabilities": self.capabilities,
        }

    def get_main_stream(self) -> Optional[StreamProfile]:
        """Get the highest resolution stream profile."""
        if not self.profiles:
            return None
        return max(
            self.profiles,
            key=lambda p: p.resolution_width * p.resolution_height,
        )

    def get_sub_stream(self) -> Optional[StreamProfile]:
        """Get a lower resolution stream suitable for detection."""
        if len(self.profiles) < 2:
            return None
        # Sort by resolution and return the second highest
        sorted_profiles = sorted(
            self.profiles,
            key=lambda p: p.resolution_width * p.resolution_height,
            reverse=True,
        )
        return sorted_profiles[1] if len(sorted_profiles) > 1 else None


class EnhancedOnvifProbe:
    """Enhanced ONVIF probing with detailed stream and capability discovery.

    Performs comprehensive device interrogation including:
    - Device information (manufacturer, model, firmware)
    - All media profiles with stream URIs
    - Video encoder configurations
    - PTZ capabilities and presets
    - Audio capabilities
    """

    def __init__(self, timeout: int = 10) -> None:
        """Initialize the ONVIF probe.

        Args:
            timeout: Timeout for ONVIF operations in seconds
        """
        self.timeout = timeout

    async def probe(
        self,
        host: str,
        port: int = 8000,
        username: str = "",
        password: str = "",
    ) -> OnvifProbeResult:
        """Perform complete ONVIF device probe.

        Args:
            host: Camera IP address
            port: ONVIF service port
            username: Authentication username
            password: Authentication password

        Returns:
            OnvifProbeResult with all discovered information
        """
        result = OnvifProbeResult(ip=host, port=port)

        if not ONVIF_AVAILABLE:
            result.error = "python-onvif-zeep library not installed"
            return result

        try:
            # Run ONVIF operations in thread pool (onvif library is synchronous)
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None,
                self._probe_sync,
                host,
                port,
                username,
                password,
            )
        except Exception as e:
            result.error = str(e)
            logger.error(f"ONVIF probe failed for {host}:{port}: {e}")

        return result

    def _probe_sync(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
    ) -> OnvifProbeResult:
        """Synchronous ONVIF probe implementation.

        Args:
            host: Camera IP address
            port: ONVIF service port
            username: Authentication username
            password: Authentication password

        Returns:
            OnvifProbeResult with discovered information
        """
        result = OnvifProbeResult(ip=host, port=port)

        try:
            # Connect to camera
            camera = ONVIFCamera(
                host,
                port,
                username,
                password,
                no_cache=True,
            )

            # Get device information
            self._get_device_info(camera, result)

            # Get capabilities
            self._get_capabilities(camera, result)

            # Get media profiles and stream URIs
            self._get_media_profiles(camera, result, username, password)

            # Get PTZ capabilities if supported
            if result.capabilities.get("ptz", False):
                self._get_ptz_capabilities(camera, result)

            result.success = True
            logger.info(
                f"ONVIF probe successful: {host}:{port} - "
                f"{result.manufacturer} {result.model}"
            )

        except (Fault, ONVIFError, TransportError) as e:
            result.error = f"ONVIF error: {str(e)}"
            logger.warning(f"ONVIF probe failed for {host}:{port}: {e}")
        except Exception as e:
            result.error = f"Unexpected error: {str(e)}"
            logger.error(f"ONVIF probe error for {host}:{port}: {e}")

        return result

    def _get_device_info(
        self, camera: "ONVIFCamera", result: OnvifProbeResult
    ) -> None:
        """Extract device information.

        Args:
            camera: ONVIF camera instance
            result: Result object to populate
        """
        try:
            device_info = camera.devicemgmt.GetDeviceInformation()
            result.manufacturer = getattr(device_info, "Manufacturer", None)
            result.model = getattr(device_info, "Model", None)
            result.firmware_version = getattr(device_info, "FirmwareVersion", None)
            result.serial_number = getattr(device_info, "SerialNumber", None)
            result.hardware_id = getattr(device_info, "HardwareId", None)
        except Exception as e:
            logger.debug(f"Failed to get device info: {e}")

    def _get_capabilities(
        self, camera: "ONVIFCamera", result: OnvifProbeResult
    ) -> None:
        """Extract device capabilities.

        Args:
            camera: ONVIF camera instance
            result: Result object to populate
        """
        try:
            capabilities = camera.devicemgmt.GetCapabilities({"Category": "All"})

            result.capabilities = {
                "media": hasattr(capabilities, "Media") and capabilities.Media is not None,
                "ptz": hasattr(capabilities, "PTZ") and capabilities.PTZ is not None,
                "imaging": hasattr(capabilities, "Imaging")
                and capabilities.Imaging is not None,
                "analytics": hasattr(capabilities, "Analytics")
                and capabilities.Analytics is not None,
                "events": hasattr(capabilities, "Events")
                and capabilities.Events is not None,
            }
        except Exception as e:
            logger.debug(f"Failed to get capabilities: {e}")
            result.capabilities = {}

    def _get_media_profiles(
        self,
        camera: "ONVIFCamera",
        result: OnvifProbeResult,
        username: str,
        password: str,
    ) -> None:
        """Extract media profiles and stream URIs.

        Args:
            camera: ONVIF camera instance
            result: Result object to populate
            username: For stream URI authentication
            password: For stream URI authentication
        """
        try:
            media_service = camera.create_media_service()
            profiles = media_service.GetProfiles()

            for profile in profiles:
                stream_profile = StreamProfile(
                    token=profile.token,
                    name=getattr(profile, "Name", profile.token),
                )

                # Get video encoder configuration
                video_config = getattr(profile, "VideoEncoderConfiguration", None)
                if video_config:
                    stream_profile.encoding = getattr(video_config, "Encoding", "H264")

                    resolution = getattr(video_config, "Resolution", None)
                    if resolution:
                        stream_profile.resolution_width = getattr(
                            resolution, "Width", 1920
                        )
                        stream_profile.resolution_height = getattr(
                            resolution, "Height", 1080
                        )

                    rate_control = getattr(video_config, "RateControl", None)
                    if rate_control:
                        stream_profile.fps = getattr(rate_control, "FrameRateLimit", 30)
                        stream_profile.bitrate = getattr(
                            rate_control, "BitrateLimit", None
                        )

                    stream_profile.quality = getattr(video_config, "Quality", None)

                # Get audio encoder configuration
                audio_config = getattr(profile, "AudioEncoderConfiguration", None)
                if audio_config:
                    stream_profile.audio_encoding = getattr(
                        audio_config, "Encoding", None
                    )
                    stream_profile.audio_sample_rate = getattr(
                        audio_config, "SampleRate", None
                    )

                # Get stream URI
                try:
                    stream_setup = {
                        "Stream": "RTP-Unicast",
                        "Transport": {"Protocol": "RTSP"},
                    }
                    uri_response = media_service.GetStreamUri(
                        {"StreamSetup": stream_setup, "ProfileToken": profile.token}
                    )
                    stream_uri = getattr(uri_response, "Uri", None)

                    # Add credentials to URI if needed
                    if stream_uri and username:
                        stream_uri = self._add_credentials_to_uri(
                            stream_uri, username, password
                        )
                    stream_profile.stream_uri = stream_uri
                except Exception as e:
                    logger.debug(f"Failed to get stream URI for {profile.token}: {e}")

                result.profiles.append(stream_profile)

        except Exception as e:
            logger.debug(f"Failed to get media profiles: {e}")

    def _get_ptz_capabilities(
        self, camera: "ONVIFCamera", result: OnvifProbeResult
    ) -> None:
        """Extract PTZ capabilities and presets.

        Args:
            camera: ONVIF camera instance
            result: Result object to populate
        """
        try:
            ptz_service = camera.create_ptz_service()
            result.ptz.supported = True

            # Get PTZ nodes for capability info
            try:
                nodes = ptz_service.GetNodes()
                if nodes:
                    node = nodes[0]
                    supported_moves = getattr(node, "SupportedPTZSpaces", None)

                    if supported_moves:
                        # Check continuous move support
                        result.ptz.continuous_pan_tilt = bool(
                            getattr(supported_moves, "ContinuousPanTiltVelocitySpace", None)
                        )
                        result.ptz.continuous_zoom = bool(
                            getattr(supported_moves, "ContinuousZoomVelocitySpace", None)
                        )

                        # Check relative move support
                        result.ptz.relative_pan_tilt = bool(
                            getattr(
                                supported_moves, "RelativePanTiltTranslationSpace", None
                            )
                        )
                        result.ptz.relative_zoom = bool(
                            getattr(supported_moves, "RelativeZoomTranslationSpace", None)
                        )

                        # Check absolute move support
                        result.ptz.absolute_pan_tilt = bool(
                            getattr(supported_moves, "AbsolutePanTiltPositionSpace", None)
                        )
                        result.ptz.absolute_zoom = bool(
                            getattr(supported_moves, "AbsoluteZoomPositionSpace", None)
                        )

                    result.ptz.home_supported = getattr(node, "HomeSupported", False)
            except Exception as e:
                logger.debug(f"Failed to get PTZ nodes: {e}")

            # Get presets for each profile
            if result.profiles:
                try:
                    presets = ptz_service.GetPresets(
                        {"ProfileToken": result.profiles[0].token}
                    )
                    result.ptz.presets = [
                        {
                            "token": getattr(p, "token", ""),
                            "name": getattr(p, "Name", f"Preset {i}"),
                        }
                        for i, p in enumerate(presets or [])
                    ]
                except Exception as e:
                    logger.debug(f"Failed to get PTZ presets: {e}")

        except Exception as e:
            logger.debug(f"Failed to get PTZ capabilities: {e}")
            result.ptz.supported = False

    @staticmethod
    def _add_credentials_to_uri(uri: str, username: str, password: str) -> str:
        """Add authentication credentials to RTSP URI.

        Args:
            uri: Original RTSP URI
            username: Username
            password: Password

        Returns:
            URI with embedded credentials
        """
        from urllib.parse import quote, urlparse, urlunparse

        try:
            parsed = urlparse(uri)

            # URL-encode password to handle special characters
            encoded_user = quote(username, safe="")
            encoded_pass = quote(password, safe="")

            # Rebuild netloc with credentials
            if parsed.port:
                netloc = f"{encoded_user}:{encoded_pass}@{parsed.hostname}:{parsed.port}"
            else:
                netloc = f"{encoded_user}:{encoded_pass}@{parsed.hostname}"

            return urlunparse(
                (
                    parsed.scheme,
                    netloc,
                    parsed.path,
                    parsed.params,
                    parsed.query,
                    parsed.fragment,
                )
            )
        except Exception:
            return uri

"""Brand-specific camera detection via HTTP endpoints."""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Optional

import aiohttp

logger = logging.getLogger(__name__)


@dataclass
class BrandDetectionResult:
    """Result of brand detection."""

    detected: bool = False
    brand: Optional[str] = None
    model: Optional[str] = None
    firmware: Optional[str] = None
    serial: Optional[str] = None
    rtsp_port: int = 554
    onvif_port: int = 8000
    http_port: int = 80
    suggested_rtsp_paths: list[str] = field(default_factory=list)
    requires_auth: bool = True
    notes: Optional[str] = None

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "detected": self.detected,
            "brand": self.brand,
            "model": self.model,
            "firmware": self.firmware,
            "serial": self.serial,
            "ports": {
                "rtsp": self.rtsp_port,
                "onvif": self.onvif_port,
                "http": self.http_port,
            },
            "suggested_rtsp_paths": self.suggested_rtsp_paths,
            "requires_auth": self.requires_auth,
            "notes": self.notes,
        }


class BrandDetector:
    """Detects camera brand and model via HTTP endpoints.

    Supports common camera brands:
    - Hikvision
    - Dahua/Amcrest
    - Reolink
    - Tapo/TP-Link
    - Axis
    - Uniview
    """

    def __init__(self, timeout: int = 5) -> None:
        """Initialize brand detector.

        Args:
            timeout: HTTP request timeout in seconds
        """
        self.timeout = aiohttp.ClientTimeout(total=timeout)

    async def detect(
        self,
        ip: str,
        port: int = 80,
        username: str = "",
        password: str = "",
    ) -> BrandDetectionResult:
        """Detect camera brand via HTTP probing.

        Args:
            ip: Camera IP address
            port: HTTP port to probe
            username: Optional username for authenticated endpoints
            password: Optional password

        Returns:
            BrandDetectionResult with detected brand info
        """
        result = BrandDetectionResult(http_port=port)

        # Try detection methods in order of reliability
        detectors = [
            self._detect_hikvision,
            self._detect_dahua,
            self._detect_reolink,
            self._detect_tapo,
            self._detect_axis,
            self._detect_uniview,
            self._detect_generic,
        ]

        for detector in detectors:
            try:
                detected = await detector(ip, port, username, password, result)
                if detected:
                    result.detected = True
                    logger.info(f"Detected {result.brand} camera at {ip}:{port}")
                    return result
            except Exception as e:
                logger.debug(f"Detection method failed: {e}")
                continue

        return result

    async def detect_all_ports(
        self,
        ip: str,
        ports: list[int] = None,
        username: str = "",
        password: str = "",
    ) -> BrandDetectionResult:
        """Try detection on multiple HTTP ports.

        Args:
            ip: Camera IP address
            ports: List of ports to try (defaults to common ports)
            username: Optional username
            password: Optional password

        Returns:
            BrandDetectionResult from first successful detection
        """
        if ports is None:
            ports = [80, 8080, 443, 8081, 8888]

        for port in ports:
            result = await self.detect(ip, port, username, password)
            if result.detected:
                return result

        return BrandDetectionResult()

    async def _detect_hikvision(
        self,
        ip: str,
        port: int,
        username: str,
        password: str,
        result: BrandDetectionResult,
    ) -> bool:
        """Detect Hikvision cameras.

        Hikvision uses ISAPI (IP Surveillance API) and has distinctive
        endpoints for device information.
        """
        urls = [
            f"http://{ip}:{port}/ISAPI/System/deviceInfo",
            f"http://{ip}:{port}/System/deviceInfo",
        ]

        auth = None
        if username and password:
            auth = aiohttp.BasicAuth(username, password)

        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            for url in urls:
                try:
                    async with session.get(url, auth=auth, ssl=False) as resp:
                        if resp.status == 200:
                            text = await resp.text()
                            if "Hikvision" in text or "hikvision" in text.lower():
                                result.brand = "Hikvision"
                                result.onvif_port = 8000
                                result.rtsp_port = 554
                                result.suggested_rtsp_paths = [
                                    "/Streaming/Channels/101",
                                    "/Streaming/Channels/102",
                                    "/Streaming/Channels/1",
                                ]

                                # Parse model from XML
                                model_match = re.search(
                                    r"<model>([^<]+)</model>", text, re.IGNORECASE
                                )
                                if model_match:
                                    result.model = model_match.group(1)

                                firmware_match = re.search(
                                    r"<firmwareVersion>([^<]+)</firmwareVersion>",
                                    text,
                                    re.IGNORECASE,
                                )
                                if firmware_match:
                                    result.firmware = firmware_match.group(1)

                                serial_match = re.search(
                                    r"<serialNumber>([^<]+)</serialNumber>",
                                    text,
                                    re.IGNORECASE,
                                )
                                if serial_match:
                                    result.serial = serial_match.group(1)

                                return True
                        elif resp.status == 401:
                            # Likely Hikvision but needs auth
                            text = await resp.text()
                            if "Hikvision" in text or "ISAPI" in text:
                                result.brand = "Hikvision"
                                result.requires_auth = True
                                result.suggested_rtsp_paths = [
                                    "/Streaming/Channels/101",
                                    "/Streaming/Channels/102",
                                ]
                                result.notes = "Authentication required"
                                return True
                except Exception:
                    continue

        return False

    async def _detect_dahua(
        self,
        ip: str,
        port: int,
        username: str,
        password: str,
        result: BrandDetectionResult,
    ) -> bool:
        """Detect Dahua/Amcrest cameras.

        Dahua and Amcrest share similar firmware and API endpoints.
        """
        urls = [
            f"http://{ip}:{port}/cgi-bin/magicBox.cgi?action=getDeviceType",
            f"http://{ip}:{port}/cgi-bin/configManager.cgi?action=getConfig&name=General",
        ]

        auth = None
        if username and password:
            auth = aiohttp.BasicAuth(username, password)

        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            for url in urls:
                try:
                    async with session.get(url, auth=auth, ssl=False) as resp:
                        text = await resp.text()

                        # Check for Dahua-specific responses
                        if "type=" in text or "table.General" in text:
                            # Determine if Dahua or Amcrest
                            if "Amcrest" in text:
                                result.brand = "Amcrest"
                            else:
                                result.brand = "Dahua"

                            result.onvif_port = 8000
                            result.rtsp_port = 554
                            result.suggested_rtsp_paths = [
                                "/cam/realmonitor?channel=1&subtype=0",
                                "/cam/realmonitor?channel=1&subtype=1",
                            ]

                            # Parse device type
                            type_match = re.search(r"type=([^\r\n]+)", text)
                            if type_match:
                                result.model = type_match.group(1).strip()

                            return True

                        elif resp.status == 401:
                            # Check response headers for Dahua signature
                            if "Dahua" in str(resp.headers) or "realm" in str(
                                resp.headers
                            ).lower():
                                result.brand = "Dahua"
                                result.requires_auth = True
                                result.suggested_rtsp_paths = [
                                    "/cam/realmonitor?channel=1&subtype=0",
                                ]
                                return True
                except Exception:
                    continue

        return False

    async def _detect_reolink(
        self,
        ip: str,
        port: int,
        username: str,
        password: str,
        result: BrandDetectionResult,
    ) -> bool:
        """Detect Reolink cameras.

        Reolink has a JSON API at /api.cgi and distinctive web interface.
        """
        # Try the API endpoint
        api_url = f"http://{ip}:{port}/api.cgi?cmd=GetDevInfo"

        payload = [{"cmd": "GetDevInfo", "action": 0, "param": {}}]

        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            try:
                # Reolink uses POST with JSON
                if username and password:
                    api_url = (
                        f"http://{ip}:{port}/api.cgi?"
                        f"cmd=GetDevInfo&user={username}&password={password}"
                    )

                async with session.post(
                    api_url, json=payload, ssl=False
                ) as resp:
                    if resp.status == 200:
                        try:
                            data = await resp.json()
                            if isinstance(data, list) and len(data) > 0:
                                dev_info = data[0].get("value", {}).get("DevInfo", {})
                                if dev_info:
                                    result.brand = "Reolink"
                                    result.model = dev_info.get("model")
                                    result.firmware = dev_info.get("firmVer")
                                    result.serial = dev_info.get("serial")
                                    result.rtsp_port = 554
                                    result.onvif_port = 8000
                                    result.suggested_rtsp_paths = [
                                        "/h264Preview_01_main",
                                        "/h264Preview_01_sub",
                                    ]
                                    return True
                        except Exception:
                            pass

            except Exception:
                pass

            # Try web interface detection
            try:
                async with session.get(
                    f"http://{ip}:{port}/", ssl=False
                ) as resp:
                    text = await resp.text()
                    if "reolink" in text.lower():
                        result.brand = "Reolink"
                        result.rtsp_port = 554
                        result.suggested_rtsp_paths = [
                            "/h264Preview_01_main",
                            "/h264Preview_01_sub",
                        ]
                        return True
            except Exception:
                pass

        return False

    async def _detect_tapo(
        self,
        ip: str,
        port: int,
        username: str,
        password: str,
        result: BrandDetectionResult,
    ) -> bool:
        """Detect TP-Link Tapo cameras.

        Tapo cameras use a token-based authentication and have
        distinctive endpoints.
        """
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            try:
                # Check for Tapo web interface
                async with session.get(
                    f"http://{ip}:{port}/", ssl=False
                ) as resp:
                    text = await resp.text()
                    if "tapo" in text.lower() or "tp-link" in text.lower():
                        result.brand = "Tapo"
                        result.rtsp_port = 554
                        result.onvif_port = 2020  # Tapo uses non-standard port
                        result.suggested_rtsp_paths = [
                            "/stream1",
                            "/stream2",
                        ]
                        result.notes = (
                            "Tapo cameras require enabling RTSP in the app settings"
                        )
                        return True

                # Check for Tapo-specific headers
                if "TP-LINK" in str(resp.headers):
                    result.brand = "Tapo"
                    result.suggested_rtsp_paths = ["/stream1", "/stream2"]
                    return True

            except Exception:
                pass

        return False

    async def _detect_axis(
        self,
        ip: str,
        port: int,
        username: str,
        password: str,
        result: BrandDetectionResult,
    ) -> bool:
        """Detect Axis cameras.

        Axis cameras have well-documented VAPIX API.
        """
        url = f"http://{ip}:{port}/axis-cgi/basicdeviceinfo.cgi"

        auth = None
        if username and password:
            auth = aiohttp.BasicAuth(username, password)

        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            try:
                async with session.get(url, auth=auth, ssl=False) as resp:
                    if resp.status == 200:
                        text = await resp.text()
                        if "AXIS" in text or "axis" in text.lower():
                            result.brand = "Axis"
                            result.onvif_port = 80
                            result.rtsp_port = 554
                            result.suggested_rtsp_paths = [
                                "/axis-media/media.amp",
                                "/axis-media/media.amp?resolution=1920x1080",
                            ]

                            # Parse properties
                            for line in text.split("\n"):
                                if "=" in line:
                                    key, value = line.split("=", 1)
                                    key = key.strip().lower()
                                    value = value.strip()
                                    if "prodshortname" in key:
                                        result.model = value
                                    elif "version" in key:
                                        result.firmware = value
                                    elif "serialnumber" in key:
                                        result.serial = value

                            return True
            except Exception:
                pass

        return False

    async def _detect_uniview(
        self,
        ip: str,
        port: int,
        username: str,
        password: str,
        result: BrandDetectionResult,
    ) -> bool:
        """Detect Uniview cameras."""
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            try:
                async with session.get(
                    f"http://{ip}:{port}/", ssl=False
                ) as resp:
                    text = await resp.text()
                    if "uniview" in text.lower() or "unv" in text.lower():
                        result.brand = "Uniview"
                        result.rtsp_port = 554
                        result.onvif_port = 80
                        result.suggested_rtsp_paths = [
                            "/media/video1",
                            "/media/video2",
                        ]
                        return True
            except Exception:
                pass

        return False

    async def _detect_generic(
        self,
        ip: str,
        port: int,
        username: str,
        password: str,
        result: BrandDetectionResult,
    ) -> bool:
        """Generic camera detection from web interface.

        Last resort detection that looks for common camera keywords.
        """
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            try:
                async with session.get(
                    f"http://{ip}:{port}/", ssl=False
                ) as resp:
                    text = await resp.text()
                    text_lower = text.lower()

                    # Check for camera-related keywords
                    camera_keywords = [
                        "camera",
                        "ipcam",
                        "webcam",
                        "nvr",
                        "dvr",
                        "surveillance",
                        "rtsp",
                        "streaming",
                    ]

                    if any(kw in text_lower for kw in camera_keywords):
                        result.brand = "Generic"
                        result.rtsp_port = 554
                        result.onvif_port = 8000
                        result.suggested_rtsp_paths = [
                            "/",
                            "/stream",
                            "/stream1",
                            "/live",
                            "/video",
                        ]
                        result.notes = "Unknown brand - try generic RTSP paths"
                        return True

                    # Check server header
                    server = resp.headers.get("Server", "")
                    if any(
                        kw in server.lower()
                        for kw in ["camera", "rtsp", "streaming"]
                    ):
                        result.brand = "Generic"
                        result.suggested_rtsp_paths = ["/", "/stream", "/live"]
                        return True

            except Exception:
                pass

        return False

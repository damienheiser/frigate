"""HTTP/CGI PTZ camera controller.

Provides PTZ control via HTTP/CGI APIs for cameras that don't support ONVIF
or when ONVIF is unreliable. Supports Hikvision ISAPI, Dahua, Reolink, and
generic CGI protocols.
"""

import asyncio
import logging
import threading
import time
from enum import Enum
from typing import Any, Optional
from urllib.parse import urljoin

import aiohttp
from aiohttp import BasicAuth

from frigate.camera import PTZMetrics
from frigate.config import FrigateConfig
from frigate.config.camera.http_ptz import HttpPtzConfig, HttpPtzProtocolEnum

logger = logging.getLogger(__name__)


class HttpPtzCommandEnum(str, Enum):
    """HTTP PTZ command types."""

    init = "init"
    move_up = "move_up"
    move_down = "move_down"
    move_left = "move_left"
    move_right = "move_right"
    move_relative = "move_relative"
    preset = "preset"
    stop = "stop"
    zoom_in = "zoom_in"
    zoom_out = "zoom_out"


class HttpPtzController:
    """HTTP/CGI-based PTZ controller.

    Supports multiple camera protocols:
    - Hikvision ISAPI
    - Dahua HTTP API
    - Reolink REST API
    - Generic CGI with custom URLs
    """

    def __init__(
        self, config: FrigateConfig, ptz_metrics: dict[str, PTZMetrics]
    ) -> None:
        self.config = config
        self.ptz_metrics = ptz_metrics
        self.cams: dict[str, dict] = {}
        self.sessions: dict[str, aiohttp.ClientSession] = {}

        # Create event loop for async operations
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(target=self._run_event_loop, daemon=True)
        self.loop_thread.start()

        # Initialize cameras with HTTP PTZ config
        self.camera_configs: dict[str, HttpPtzConfig] = {}
        for cam_name, cam in config.cameras.items():
            if not cam.enabled:
                continue
            # Check if http_ptz is configured
            http_ptz = getattr(cam, "http_ptz", None)
            if http_ptz and http_ptz.enabled:
                self.camera_configs[cam_name] = http_ptz
                self.cams[cam_name] = {
                    "init": False,
                    "active": False,
                    "features": [],
                    "presets": {},
                }

        asyncio.run_coroutine_threadsafe(self._init_sessions(), self.loop)

    def _run_event_loop(self) -> None:
        """Run the event loop in a separate thread."""
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_forever()
        except Exception as e:
            logger.error(f"HTTP PTZ event loop terminated unexpectedly: {e}")

    async def _init_sessions(self) -> None:
        """Initialize HTTP sessions for all configured cameras."""
        for cam_name, ptz_config in self.camera_configs.items():
            await self._init_session(cam_name, ptz_config)

    async def _init_session(self, cam_name: str, ptz_config: HttpPtzConfig) -> None:
        """Initialize HTTP session for a camera."""
        try:
            auth = None
            if ptz_config.user and ptz_config.password:
                user = ptz_config.user
                password = ptz_config.password
                if isinstance(user, bytes):
                    user = user.decode("utf-8")
                if isinstance(password, bytes):
                    password = password.decode("utf-8")
                auth = BasicAuth(user, password)

            connector = aiohttp.TCPConnector(ssl=ptz_config.verify_ssl)
            self.sessions[cam_name] = aiohttp.ClientSession(
                auth=auth,
                connector=connector,
                timeout=aiohttp.ClientTimeout(total=10),
            )
            self.cams[cam_name]["init"] = True
            logger.info(f"HTTP PTZ session initialized for {cam_name}")
        except Exception as e:
            logger.error(f"Failed to initialize HTTP PTZ session for {cam_name}: {e}")

    def _get_base_url(self, cam_name: str) -> str:
        """Get the base URL for a camera."""
        ptz_config = self.camera_configs.get(cam_name)
        if not ptz_config:
            return ""

        host = ptz_config.host
        if not host:
            # Try to extract from camera detect URL
            cam_config = self.config.cameras.get(cam_name)
            if cam_config and cam_config.detect.enabled:
                # Extract host from detect path
                detect_path = cam_config.detect.path or ""
                if "://" in detect_path:
                    # Parse RTSP or HTTP URL
                    from urllib.parse import urlparse

                    parsed = urlparse(detect_path)
                    host = parsed.hostname or ""

        scheme = "https" if ptz_config.tls else "http"
        return f"{scheme}://{host}:{ptz_config.port}"

    async def _send_request(
        self,
        cam_name: str,
        method: str,
        url: str,
        data: Optional[dict] = None,
        xml_data: Optional[str] = None,
    ) -> Optional[dict]:
        """Send an HTTP request to the camera."""
        session = self.sessions.get(cam_name)
        if not session:
            logger.error(f"No HTTP session for {cam_name}")
            return None

        try:
            headers = {}
            if xml_data:
                headers["Content-Type"] = "application/xml"

            async with session.request(
                method,
                url,
                json=data if data and not xml_data else None,
                data=xml_data,
                headers=headers,
            ) as response:
                if response.status == 200:
                    content_type = response.headers.get("Content-Type", "")
                    if "json" in content_type:
                        return await response.json()
                    else:
                        return {"success": True, "text": await response.text()}
                else:
                    logger.warning(
                        f"HTTP PTZ request failed for {cam_name}: {response.status}"
                    )
                    return None
        except Exception as e:
            logger.error(f"HTTP PTZ request error for {cam_name}: {e}")
            return None

    # Protocol-specific implementations

    async def _hikvision_move_relative(
        self, cam_name: str, pan: float, tilt: float, zoom: float
    ) -> None:
        """Hikvision ISAPI relative move."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel
        base_url = self._get_base_url(cam_name)

        # Scale pan/tilt to Hikvision range (-100 to 100)
        pan_scaled = int(pan * 100)
        tilt_scaled = int(tilt * 100)
        zoom_scaled = int(zoom * 100)

        xml_data = f"""<?xml version="1.0" encoding="UTF-8"?>
<PTZData>
<pan>{pan_scaled}</pan>
<tilt>{tilt_scaled}</tilt>
<zoom>{zoom_scaled}</zoom>
</PTZData>"""

        url = f"{base_url}/ISAPI/PTZCtrl/channels/{channel}/relative"
        await self._send_request(cam_name, "PUT", url, xml_data=xml_data)

    async def _hikvision_move_continuous(
        self, cam_name: str, pan: int, tilt: int, zoom: int = 0
    ) -> None:
        """Hikvision ISAPI continuous move."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel
        base_url = self._get_base_url(cam_name)
        speed = int(ptz_config.move_speed * 100)

        xml_data = f"""<?xml version="1.0" encoding="UTF-8"?>
<PTZData>
<pan>{pan * speed}</pan>
<tilt>{tilt * speed}</tilt>
<zoom>{zoom * int(ptz_config.zoom_speed * 100)}</zoom>
</PTZData>"""

        url = f"{base_url}/ISAPI/PTZCtrl/channels/{channel}/continuous"
        await self._send_request(cam_name, "PUT", url, xml_data=xml_data)

    async def _hikvision_stop(self, cam_name: str) -> None:
        """Hikvision ISAPI stop."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel
        base_url = self._get_base_url(cam_name)

        xml_data = """<?xml version="1.0" encoding="UTF-8"?>
<PTZData>
<pan>0</pan>
<tilt>0</tilt>
<zoom>0</zoom>
</PTZData>"""

        url = f"{base_url}/ISAPI/PTZCtrl/channels/{channel}/continuous"
        await self._send_request(cam_name, "PUT", url, xml_data=xml_data)

    async def _hikvision_preset(self, cam_name: str, preset: str) -> None:
        """Hikvision ISAPI goto preset."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel
        base_url = self._get_base_url(cam_name)

        # Try to parse preset as number, or use as name
        try:
            preset_id = int(preset)
        except ValueError:
            preset_id = 1  # Default to preset 1

        url = f"{base_url}/ISAPI/PTZCtrl/channels/{channel}/presets/{preset_id}/goto"
        await self._send_request(cam_name, "PUT", url)

    async def _dahua_move_continuous(
        self, cam_name: str, pan: int, tilt: int, zoom: int = 0
    ) -> None:
        """Dahua HTTP continuous move."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel
        base_url = self._get_base_url(cam_name)
        speed = int(ptz_config.move_speed * 8)  # Dahua uses 1-8 range

        # Dahua uses action codes: 1=up, 2=down, 3=left, 4=right, etc.
        action = 1  # Start
        code = ""
        arg1 = 0
        arg2 = speed

        if pan > 0:
            code = "Right"
        elif pan < 0:
            code = "Left"
        elif tilt > 0:
            code = "Up"
        elif tilt < 0:
            code = "Down"
        elif zoom > 0:
            code = "ZoomTele"
            arg2 = int(ptz_config.zoom_speed * 8)
        elif zoom < 0:
            code = "ZoomWide"
            arg2 = int(ptz_config.zoom_speed * 8)
        else:
            return

        url = f"{base_url}/cgi-bin/ptz.cgi?action=start&channel={channel}&code={code}&arg1={arg1}&arg2={arg2}&arg3=0"
        await self._send_request(cam_name, "GET", url)

    async def _dahua_stop(self, cam_name: str) -> None:
        """Dahua HTTP stop."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel
        base_url = self._get_base_url(cam_name)

        url = f"{base_url}/cgi-bin/ptz.cgi?action=stop&channel={channel}&code=Up&arg1=0&arg2=0&arg3=0"
        await self._send_request(cam_name, "GET", url)

    async def _dahua_preset(self, cam_name: str, preset: str) -> None:
        """Dahua HTTP goto preset."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel
        base_url = self._get_base_url(cam_name)

        try:
            preset_id = int(preset)
        except ValueError:
            preset_id = 1

        url = f"{base_url}/cgi-bin/ptz.cgi?action=start&channel={channel}&code=GotoPreset&arg1=0&arg2={preset_id}&arg3=0"
        await self._send_request(cam_name, "GET", url)

    async def _reolink_move(
        self, cam_name: str, operation: str, speed: Optional[int] = None
    ) -> None:
        """Reolink REST API PTZ move."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel - 1  # Reolink uses 0-based channels
        base_url = self._get_base_url(cam_name)

        if speed is None:
            speed = int(ptz_config.move_speed * 64)  # Reolink uses 1-64

        # Reolink API uses POST with JSON
        data = [
            {
                "cmd": "PtzCtrl",
                "action": 0,
                "param": {
                    "channel": channel,
                    "op": operation,
                    "speed": speed,
                },
            }
        ]

        url = f"{base_url}/api.cgi?cmd=PtzCtrl"
        await self._send_request(cam_name, "POST", url, data=data)

    async def _reolink_preset(self, cam_name: str, preset: str) -> None:
        """Reolink REST API goto preset."""
        ptz_config = self.camera_configs[cam_name]
        channel = ptz_config.channel - 1
        base_url = self._get_base_url(cam_name)

        try:
            preset_id = int(preset)
        except ValueError:
            preset_id = 0

        data = [
            {
                "cmd": "PtzCtrl",
                "action": 0,
                "param": {
                    "channel": channel,
                    "op": "ToPos",
                    "id": preset_id,
                    "speed": 32,
                },
            }
        ]

        url = f"{base_url}/api.cgi?cmd=PtzCtrl"
        await self._send_request(cam_name, "POST", url, data=data)

    async def _generic_request(self, cam_name: str, url_template: str, **kwargs) -> None:
        """Send a generic CGI request using a URL template."""
        if not url_template:
            logger.warning(f"No URL template configured for {cam_name}")
            return

        base_url = self._get_base_url(cam_name)
        url = url_template.format(**kwargs)

        if not url.startswith("http"):
            url = urljoin(base_url, url)

        await self._send_request(cam_name, "GET", url)

    # Unified command interface

    async def handle_command_async(
        self, camera_name: str, command: HttpPtzCommandEnum, param: str = ""
    ) -> None:
        """Handle PTZ commands asynchronously."""
        if camera_name not in self.cams:
            logger.error(f"HTTP PTZ is not configured for {camera_name}")
            return

        if not self.cams[camera_name]["init"]:
            ptz_config = self.camera_configs.get(camera_name)
            if ptz_config:
                await self._init_session(camera_name, ptz_config)

        ptz_config = self.camera_configs[camera_name]
        protocol = ptz_config.protocol

        try:
            if command == HttpPtzCommandEnum.init:
                return
            elif command == HttpPtzCommandEnum.stop:
                await self._handle_stop(camera_name, protocol)
            elif command == HttpPtzCommandEnum.preset:
                await self._handle_preset(camera_name, protocol, param)
            elif command == HttpPtzCommandEnum.move_relative:
                _, pan, tilt = param.split("_")
                await self._handle_move_relative(
                    camera_name, protocol, float(pan), float(tilt), 0
                )
            elif command in (HttpPtzCommandEnum.zoom_in, HttpPtzCommandEnum.zoom_out):
                await self._handle_zoom(camera_name, protocol, command)
            else:
                await self._handle_move(camera_name, protocol, command)
        except Exception as e:
            logger.error(f"HTTP PTZ command error for {camera_name}: {e}")

    async def _handle_stop(self, camera_name: str, protocol: HttpPtzProtocolEnum) -> None:
        """Handle stop command."""
        if protocol == HttpPtzProtocolEnum.hikvision:
            await self._hikvision_stop(camera_name)
        elif protocol == HttpPtzProtocolEnum.dahua:
            await self._dahua_stop(camera_name)
        elif protocol == HttpPtzProtocolEnum.reolink:
            await self._reolink_move(camera_name, "Stop")
        elif protocol == HttpPtzProtocolEnum.generic:
            ptz_config = self.camera_configs[camera_name]
            await self._generic_request(camera_name, ptz_config.stop_url)

    async def _handle_preset(
        self, camera_name: str, protocol: HttpPtzProtocolEnum, preset: str
    ) -> None:
        """Handle preset command."""
        if protocol == HttpPtzProtocolEnum.hikvision:
            await self._hikvision_preset(camera_name, preset)
        elif protocol == HttpPtzProtocolEnum.dahua:
            await self._dahua_preset(camera_name, preset)
        elif protocol == HttpPtzProtocolEnum.reolink:
            await self._reolink_preset(camera_name, preset)
        elif protocol == HttpPtzProtocolEnum.generic:
            ptz_config = self.camera_configs[camera_name]
            await self._generic_request(camera_name, ptz_config.preset_url, preset=preset)

    async def _handle_move_relative(
        self,
        camera_name: str,
        protocol: HttpPtzProtocolEnum,
        pan: float,
        tilt: float,
        zoom: float,
    ) -> None:
        """Handle relative move command."""
        if protocol == HttpPtzProtocolEnum.hikvision:
            await self._hikvision_move_relative(camera_name, pan, tilt, zoom)
        elif protocol == HttpPtzProtocolEnum.dahua:
            # Dahua doesn't have true relative move, simulate with continuous
            if pan != 0:
                await self._dahua_move_continuous(camera_name, int(pan > 0) * 2 - 1, 0)
                await asyncio.sleep(abs(pan) * 0.5)
                await self._dahua_stop(camera_name)
            if tilt != 0:
                await self._dahua_move_continuous(camera_name, 0, int(tilt > 0) * 2 - 1)
                await asyncio.sleep(abs(tilt) * 0.5)
                await self._dahua_stop(camera_name)
        elif protocol == HttpPtzProtocolEnum.reolink:
            # Simulate relative move
            if pan > 0:
                await self._reolink_move(camera_name, "Right")
            elif pan < 0:
                await self._reolink_move(camera_name, "Left")
            if tilt > 0:
                await self._reolink_move(camera_name, "Up")
            elif tilt < 0:
                await self._reolink_move(camera_name, "Down")
            await asyncio.sleep(max(abs(pan), abs(tilt)) * 0.5)
            await self._reolink_move(camera_name, "Stop")
        elif protocol == HttpPtzProtocolEnum.generic:
            ptz_config = self.camera_configs[camera_name]
            await self._generic_request(
                camera_name,
                ptz_config.move_relative_url,
                pan=pan,
                tilt=tilt,
                zoom=zoom,
                speed=ptz_config.move_speed,
            )

    async def _handle_move(
        self, camera_name: str, protocol: HttpPtzProtocolEnum, command: HttpPtzCommandEnum
    ) -> None:
        """Handle directional move command."""
        pan, tilt = 0, 0
        if command == HttpPtzCommandEnum.move_up:
            tilt = 1
        elif command == HttpPtzCommandEnum.move_down:
            tilt = -1
        elif command == HttpPtzCommandEnum.move_left:
            pan = -1
        elif command == HttpPtzCommandEnum.move_right:
            pan = 1

        if protocol == HttpPtzProtocolEnum.hikvision:
            await self._hikvision_move_continuous(camera_name, pan, tilt)
        elif protocol == HttpPtzProtocolEnum.dahua:
            await self._dahua_move_continuous(camera_name, pan, tilt)
        elif protocol == HttpPtzProtocolEnum.reolink:
            op = command.value.replace("move_", "").capitalize()
            await self._reolink_move(camera_name, op)
        elif protocol == HttpPtzProtocolEnum.generic:
            await self._handle_move_relative(camera_name, protocol, pan * 0.1, tilt * 0.1, 0)

    async def _handle_zoom(
        self, camera_name: str, protocol: HttpPtzProtocolEnum, command: HttpPtzCommandEnum
    ) -> None:
        """Handle zoom command."""
        zoom = 1 if command == HttpPtzCommandEnum.zoom_in else -1

        if protocol == HttpPtzProtocolEnum.hikvision:
            await self._hikvision_move_continuous(camera_name, 0, 0, zoom)
        elif protocol == HttpPtzProtocolEnum.dahua:
            await self._dahua_move_continuous(camera_name, 0, 0, zoom)
        elif protocol == HttpPtzProtocolEnum.reolink:
            op = "ZoomInc" if zoom > 0 else "ZoomDec"
            await self._reolink_move(camera_name, op)
        elif protocol == HttpPtzProtocolEnum.generic:
            ptz_config = self.camera_configs[camera_name]
            await self._generic_request(
                camera_name,
                ptz_config.move_relative_url,
                pan=0,
                tilt=0,
                zoom=zoom * 0.1,
                speed=ptz_config.zoom_speed,
            )

    def handle_command(
        self, camera_name: str, command: str | HttpPtzCommandEnum, param: str = ""
    ) -> None:
        """Handle PTZ commands by scheduling them in the event loop.

        Args:
            camera_name: Name of the camera
            command: Command as string or HttpPtzCommandEnum
            param: Optional parameter for the command
        """
        # Convert string command to enum if needed
        if isinstance(command, str):
            try:
                command = HttpPtzCommandEnum(command)
            except ValueError:
                # Try to map common command names
                command_map = {
                    "move_up": HttpPtzCommandEnum.move_up,
                    "move_down": HttpPtzCommandEnum.move_down,
                    "move_left": HttpPtzCommandEnum.move_left,
                    "move_right": HttpPtzCommandEnum.move_right,
                    "stop": HttpPtzCommandEnum.stop,
                    "preset": HttpPtzCommandEnum.preset,
                    "zoom_in": HttpPtzCommandEnum.zoom_in,
                    "zoom_out": HttpPtzCommandEnum.zoom_out,
                    "move_relative": HttpPtzCommandEnum.move_relative,
                }
                command = command_map.get(command)
                if not command:
                    logger.error(f"Unknown HTTP PTZ command: {command}")
                    return

        future = asyncio.run_coroutine_threadsafe(
            self.handle_command_async(camera_name, command, param), self.loop
        )

        try:
            future.result(timeout=10)
        except asyncio.TimeoutError:
            logger.error(f"HTTP PTZ command {command} timed out for {camera_name}")
        except Exception as e:
            logger.error(f"HTTP PTZ command error for {camera_name}: {e}")

    async def get_camera_info(self, camera_name: str) -> dict[str, Any]:
        """Get camera PTZ information."""
        if camera_name not in self.cams:
            return {}

        return {
            "name": camera_name,
            "features": ["pt", "zoom"],  # HTTP PTZ typically supports these
            "presets": [],  # Could be populated by querying camera
            "protocol": self.camera_configs[camera_name].protocol.value,
        }

    async def _close_async(self) -> None:
        """Close all HTTP sessions asynchronously."""
        for session in self.sessions.values():
            await session.close()
        self.sessions.clear()

    def close(self) -> None:
        """Close all HTTP sessions and stop the event loop."""
        if self.loop.is_running():
            future = asyncio.run_coroutine_threadsafe(self._close_async(), self.loop)
            try:
                future.result(timeout=5)
            except Exception as e:
                logger.error(f"Error closing HTTP PTZ sessions: {e}")
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.loop_thread.join(timeout=5)
        logger.info("HTTP PTZ controller closed")

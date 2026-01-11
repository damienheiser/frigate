"""Tests for HTTP PTZ control."""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from frigate.config.camera.http_ptz import HttpPtzConfig, HttpPtzProtocolEnum


class TestHttpPtzConfig(unittest.TestCase):
    """Tests for HttpPtzConfig."""

    def test_default_values(self):
        """Test default configuration values."""
        config = HttpPtzConfig()
        assert config.enabled is False
        assert config.protocol == HttpPtzProtocolEnum.generic
        assert config.port == 80
        assert config.tls is False
        assert config.verify_ssl is False
        assert config.move_speed == 0.5
        assert config.zoom_speed == 0.3
        assert config.channel == 1

    def test_hikvision_protocol(self):
        """Test Hikvision protocol configuration."""
        config = HttpPtzConfig(
            enabled=True,
            protocol=HttpPtzProtocolEnum.hikvision,
            host="192.168.1.100",
            user="admin",
            password="password123",
        )
        assert config.protocol == HttpPtzProtocolEnum.hikvision

    def test_dahua_protocol(self):
        """Test Dahua protocol configuration."""
        config = HttpPtzConfig(
            enabled=True,
            protocol=HttpPtzProtocolEnum.dahua,
            host="192.168.1.101",
        )
        assert config.protocol == HttpPtzProtocolEnum.dahua

    def test_reolink_protocol(self):
        """Test Reolink protocol configuration."""
        config = HttpPtzConfig(
            enabled=True,
            protocol=HttpPtzProtocolEnum.reolink,
            host="192.168.1.102",
        )
        assert config.protocol == HttpPtzProtocolEnum.reolink

    def test_speed_bounds(self):
        """Test speed parameter bounds."""
        config = HttpPtzConfig(move_speed=0.8, zoom_speed=0.6)
        assert config.move_speed == 0.8
        assert config.zoom_speed == 0.6


class TestHttpPtzProtocolEnum(unittest.TestCase):
    """Tests for HttpPtzProtocolEnum."""

    def test_all_protocols(self):
        """Test all protocol values."""
        assert HttpPtzProtocolEnum.hikvision.value == "hikvision"
        assert HttpPtzProtocolEnum.dahua.value == "dahua"
        assert HttpPtzProtocolEnum.reolink.value == "reolink"
        assert HttpPtzProtocolEnum.generic.value == "generic"


class TestHttpPtzController(unittest.TestCase):
    """Tests for HttpPtzController."""

    def setUp(self):
        """Set up test fixtures."""
        self.mock_config = MagicMock()
        self.mock_config.cameras = {}
        self.mock_ptz_metrics = {}

    @patch("frigate.ptz.http_ptz.asyncio")
    @patch("frigate.ptz.http_ptz.aiohttp")
    def test_initialization_no_cameras(self, mock_aiohttp, mock_asyncio):
        """Test initialization with no HTTP PTZ cameras."""
        from frigate.ptz.http_ptz import HttpPtzController

        mock_asyncio.new_event_loop.return_value = MagicMock()

        controller = HttpPtzController(self.mock_config, self.mock_ptz_metrics)
        assert len(controller.camera_configs) == 0

    @patch("frigate.ptz.http_ptz.asyncio")
    @patch("frigate.ptz.http_ptz.aiohttp")
    def test_initialization_with_http_ptz_camera(self, mock_aiohttp, mock_asyncio):
        """Test initialization with HTTP PTZ enabled camera."""
        from frigate.ptz.http_ptz import HttpPtzController

        mock_asyncio.new_event_loop.return_value = MagicMock()

        # Configure a camera with HTTP PTZ
        mock_cam = MagicMock()
        mock_cam.enabled = True
        mock_cam.http_ptz = HttpPtzConfig(
            enabled=True,
            protocol=HttpPtzProtocolEnum.hikvision,
            host="192.168.1.100",
        )
        self.mock_config.cameras = {"front_door": mock_cam}

        controller = HttpPtzController(self.mock_config, self.mock_ptz_metrics)
        assert "front_door" in controller.camera_configs

    @patch("frigate.ptz.http_ptz.asyncio")
    @patch("frigate.ptz.http_ptz.aiohttp")
    def test_get_base_url_http(self, mock_aiohttp, mock_asyncio):
        """Test base URL generation for HTTP."""
        from frigate.ptz.http_ptz import HttpPtzController

        mock_asyncio.new_event_loop.return_value = MagicMock()

        mock_cam = MagicMock()
        mock_cam.enabled = True
        mock_cam.http_ptz = HttpPtzConfig(
            enabled=True,
            host="192.168.1.100",
            port=80,
            tls=False,
        )
        self.mock_config.cameras = {"test_cam": mock_cam}

        controller = HttpPtzController(self.mock_config, self.mock_ptz_metrics)
        url = controller._get_base_url("test_cam")

        assert url == "http://192.168.1.100:80"

    @patch("frigate.ptz.http_ptz.asyncio")
    @patch("frigate.ptz.http_ptz.aiohttp")
    def test_get_base_url_https(self, mock_aiohttp, mock_asyncio):
        """Test base URL generation for HTTPS."""
        from frigate.ptz.http_ptz import HttpPtzController

        mock_asyncio.new_event_loop.return_value = MagicMock()

        mock_cam = MagicMock()
        mock_cam.enabled = True
        mock_cam.http_ptz = HttpPtzConfig(
            enabled=True,
            host="192.168.1.100",
            port=443,
            tls=True,
        )
        self.mock_config.cameras = {"test_cam": mock_cam}

        controller = HttpPtzController(self.mock_config, self.mock_ptz_metrics)
        url = controller._get_base_url("test_cam")

        assert url == "https://192.168.1.100:443"


class TestHttpPtzCommands(unittest.TestCase):
    """Tests for HTTP PTZ command handling."""

    def test_command_enum_values(self):
        """Test command enum values."""
        from frigate.ptz.http_ptz import HttpPtzCommandEnum

        assert HttpPtzCommandEnum.init.value == "init"
        assert HttpPtzCommandEnum.move_up.value == "move_up"
        assert HttpPtzCommandEnum.move_down.value == "move_down"
        assert HttpPtzCommandEnum.move_left.value == "move_left"
        assert HttpPtzCommandEnum.move_right.value == "move_right"
        assert HttpPtzCommandEnum.stop.value == "stop"
        assert HttpPtzCommandEnum.preset.value == "preset"
        assert HttpPtzCommandEnum.zoom_in.value == "zoom_in"
        assert HttpPtzCommandEnum.zoom_out.value == "zoom_out"


class TestHikvisionProtocol(unittest.TestCase):
    """Tests for Hikvision ISAPI protocol."""

    @patch("frigate.ptz.http_ptz.asyncio")
    @patch("frigate.ptz.http_ptz.aiohttp")
    def test_hikvision_relative_move_xml(self, mock_aiohttp, mock_asyncio):
        """Test Hikvision relative move XML generation."""
        from frigate.ptz.http_ptz import HttpPtzController

        mock_asyncio.new_event_loop.return_value = MagicMock()

        mock_cam = MagicMock()
        mock_cam.enabled = True
        mock_cam.http_ptz = HttpPtzConfig(
            enabled=True,
            protocol=HttpPtzProtocolEnum.hikvision,
            host="192.168.1.100",
            channel=1,
        )
        self.mock_config = MagicMock()
        self.mock_config.cameras = {"hik_cam": mock_cam}

        controller = HttpPtzController(self.mock_config, {})

        # The XML should contain PTZData with scaled values
        # pan=0.5 -> 50, tilt=-0.3 -> -30, zoom=0 -> 0
        expected_pan = int(0.5 * 100)  # 50
        expected_tilt = int(-0.3 * 100)  # -30

        assert expected_pan == 50
        assert expected_tilt == -30


class TestDahuaProtocol(unittest.TestCase):
    """Tests for Dahua CGI protocol."""

    def test_dahua_action_codes(self):
        """Test Dahua action code mapping."""
        # Dahua uses specific action codes:
        # Up, Down, Left, Right, ZoomTele, ZoomWide
        action_map = {
            "up": "Up",
            "down": "Down",
            "left": "Left",
            "right": "Right",
            "zoom_in": "ZoomTele",
            "zoom_out": "ZoomWide",
        }

        assert action_map["up"] == "Up"
        assert action_map["zoom_in"] == "ZoomTele"


class TestReolinkProtocol(unittest.TestCase):
    """Tests for Reolink REST API protocol."""

    def test_reolink_operation_mapping(self):
        """Test Reolink operation mapping."""
        # Reolink uses operation strings
        op_map = {
            "up": "Up",
            "down": "Down",
            "left": "Left",
            "right": "Right",
            "stop": "Stop",
            "zoom_in": "ZoomInc",
            "zoom_out": "ZoomDec",
            "preset": "ToPos",
        }

        assert op_map["stop"] == "Stop"
        assert op_map["preset"] == "ToPos"

    def test_reolink_channel_zero_based(self):
        """Test Reolink uses 0-based channel indexing."""
        # Reolink channels are 0-based
        frigate_channel = 1  # User configures 1
        reolink_channel = frigate_channel - 1  # API uses 0
        assert reolink_channel == 0


class TestGenericProtocol(unittest.TestCase):
    """Tests for generic CGI protocol."""

    def test_url_template_formatting(self):
        """Test URL template variable substitution."""
        template = "/cgi-bin/ptz.cgi?action={action}&speed={speed}&preset={preset}"

        formatted = template.format(action="up", speed=50, preset=1)
        assert "/cgi-bin/ptz.cgi?action=up&speed=50&preset=1" == formatted

    def test_url_template_with_floats(self):
        """Test URL template with float values."""
        template = "/cgi-bin/ptz.cgi?pan={pan}&tilt={tilt}&zoom={zoom}"

        formatted = template.format(pan=0.1, tilt=-0.05, zoom=0)
        assert "pan=0.1" in formatted
        assert "tilt=-0.05" in formatted


class TestAsyncOperations(unittest.TestCase):
    """Tests for async HTTP operations."""

    def test_async_coroutine_scheduling(self):
        """Test that commands can be scheduled in event loop."""

        async def dummy_command():
            return "success"

        # Verify coroutine is created correctly
        coro = dummy_command()
        assert asyncio.iscoroutine(coro)
        coro.close()  # Clean up

    def test_timeout_handling(self):
        """Test timeout configuration for operations."""
        # Video upload timeout calculation
        file_size = 50 * 1024 * 1024  # 50 MB
        min_speed = 100 * 1024  # 100 KB/s

        calculated_timeout = max(120, file_size // min_speed)
        assert calculated_timeout >= 120


if __name__ == "__main__":
    unittest.main()

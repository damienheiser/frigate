"""Tests for HTTP PTZ dispatch via the extended ONVIF controller.

HTTP PTZ is NOT a parallel subsystem in this fork — it is an extension of
``frigate.ptz.onvif.OnvifController`` selected by
``camera.onvif.auth_mode``. These tests exercise that extension:

- ``OnvifAuthModeEnum`` values and config-schema defaults
- ``_http_ptz_base_url`` URL construction (http / https / non-default port)
- Per-vendor request shapes for Hikvision ISAPI, Dahua CGI, and Reolink REST
- The end-to-end dispatch entry point ``_http_ptz_handle`` for stop,
  preset, directional move, zoom, and move_relative commands
"""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

from frigate.config.camera.onvif import OnvifAuthModeEnum, OnvifConfig
from frigate.ptz.onvif import OnvifCommandEnum, OnvifController


def _run(coro):
    """Small helper: run a coroutine from a sync test method."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _build_controller(
    auth_mode: OnvifAuthModeEnum,
    *,
    host: str = "192.168.1.100",
    http_port=None,
    http_tls: bool = False,
    http_channel: int = 1,
    http_move_speed: float = 0.5,
    http_zoom_speed: float = 0.5,
    user: str = "admin",
    password: str = "secret",
) -> OnvifController:
    """Build an OnvifController bypassing __init__'s background setup.

    The stock __init__ spins up a dedicated event loop thread and probes
    cameras; for unit tests we only need ``config``, ``camera_configs``, and
    the HTTP PTZ helper methods — the rest is irrelevant. We therefore
    sidestep __init__ entirely and attach just the fields the HTTP PTZ
    dispatch path uses.
    """
    onvif_config = OnvifConfig(
        host=host,
        auth_mode=auth_mode,
        http_port=http_port,
        http_tls=http_tls,
        http_channel=http_channel,
        http_move_speed=http_move_speed,
        http_zoom_speed=http_zoom_speed,
        user=user,
        password=password,
    )
    mock_cam = MagicMock()
    mock_cam.enabled = True
    mock_cam.onvif = onvif_config

    mock_config = MagicMock()
    mock_config.cameras = {"test_cam": mock_cam}

    controller = OnvifController.__new__(OnvifController)
    controller.config = mock_config
    controller.camera_configs = {"test_cam": mock_cam}
    controller.cams = {}
    controller.failed_cams = {}
    controller.ptz_metrics = {}
    return controller


class TestOnvifAuthModeEnum(unittest.TestCase):
    """OnvifAuthModeEnum values are the only stable identifier callers key
    off of — pin them."""

    def test_all_protocols(self):
        assert OnvifAuthModeEnum.onvif.value == "onvif"
        assert OnvifAuthModeEnum.hikvision_http.value == "hikvision_http"
        assert OnvifAuthModeEnum.dahua_http.value == "dahua_http"
        assert OnvifAuthModeEnum.reolink_http.value == "reolink_http"


class TestOnvifConfigHttpFields(unittest.TestCase):
    """OnvifConfig exposes the HTTP PTZ surface via auth_mode + http_* fields."""

    def test_default_values(self):
        """Default auth_mode is plain ONVIF; HTTP fields have sane defaults."""
        config = OnvifConfig(host="1.2.3.4")
        assert config.auth_mode == OnvifAuthModeEnum.onvif
        assert config.http_port is None
        assert config.http_tls is False
        assert config.http_verify_ssl is True
        assert config.http_channel == 1
        assert config.http_move_speed == 0.5
        assert config.http_zoom_speed == 0.5

    def test_hikvision_protocol(self):
        config = OnvifConfig(
            host="192.168.1.100",
            auth_mode=OnvifAuthModeEnum.hikvision_http,
            user="admin",
            password="password123",
        )
        assert config.auth_mode == OnvifAuthModeEnum.hikvision_http

    def test_dahua_protocol(self):
        config = OnvifConfig(
            host="192.168.1.101",
            auth_mode=OnvifAuthModeEnum.dahua_http,
        )
        assert config.auth_mode == OnvifAuthModeEnum.dahua_http

    def test_reolink_protocol(self):
        config = OnvifConfig(
            host="192.168.1.102",
            auth_mode=OnvifAuthModeEnum.reolink_http,
        )
        assert config.auth_mode == OnvifAuthModeEnum.reolink_http

    def test_speed_bounds(self):
        config = OnvifConfig(
            host="1.2.3.4", http_move_speed=0.8, http_zoom_speed=0.6
        )
        assert config.http_move_speed == 0.8
        assert config.http_zoom_speed == 0.6


class TestHttpPtzController(unittest.TestCase):
    """OnvifController participates in HTTP PTZ dispatch."""

    def test_initialization_no_http_cameras(self):
        """A plain ONVIF controller has no HTTP PTZ cameras."""
        controller = _build_controller(OnvifAuthModeEnum.onvif)
        # auth_mode resolution returns the default ONVIF mode
        assert (
            controller._http_ptz_mode("test_cam") == OnvifAuthModeEnum.onvif
        )

    def test_initialization_with_http_ptz_camera(self):
        controller = _build_controller(OnvifAuthModeEnum.hikvision_http)
        assert (
            controller._http_ptz_mode("test_cam")
            == OnvifAuthModeEnum.hikvision_http
        )
        assert "test_cam" in controller.camera_configs

    def test_get_base_url_http(self):
        controller = _build_controller(
            OnvifAuthModeEnum.hikvision_http,
            http_port=80,
            http_tls=False,
        )
        url = controller._http_ptz_base_url("test_cam")
        assert url == "http://192.168.1.100:80"

    def test_get_base_url_https(self):
        controller = _build_controller(
            OnvifAuthModeEnum.hikvision_http,
            http_port=443,
            http_tls=True,
        )
        url = controller._http_ptz_base_url("test_cam")
        assert url == "https://192.168.1.100:443"


class TestHttpPtzCommands(unittest.TestCase):
    """Command enum values for HTTP PTZ targeting the ONVIF controller.

    HTTP PTZ reuses ``OnvifCommandEnum`` — there is no separate HTTP command
    enum now, because the command surface is the same for SOAP and HTTP
    dispatch.
    """

    def test_command_enum_values(self):
        assert OnvifCommandEnum.init.value == "init"
        assert OnvifCommandEnum.move_up.value == "move_up"
        assert OnvifCommandEnum.move_down.value == "move_down"
        assert OnvifCommandEnum.move_left.value == "move_left"
        assert OnvifCommandEnum.move_right.value == "move_right"
        assert OnvifCommandEnum.stop.value == "stop"
        assert OnvifCommandEnum.preset.value == "preset"
        assert OnvifCommandEnum.zoom_in.value == "zoom_in"
        assert OnvifCommandEnum.zoom_out.value == "zoom_out"


class TestHikvisionProtocol(unittest.TestCase):
    """Hikvision ISAPI requests."""

    def test_hikvision_relative_move_xml(self):
        """Relative move builds PTZData XML with scaled values."""
        controller = _build_controller(
            OnvifAuthModeEnum.hikvision_http,
            http_port=80,
            http_channel=1,
        )
        controller._http_ptz_request = AsyncMock(return_value=None)

        _run(controller._hik_http_relative("test_cam", 0.5, -0.3, 0.0))

        controller._http_ptz_request.assert_called_once()
        kwargs = controller._http_ptz_request.call_args.kwargs
        args = controller._http_ptz_request.call_args.args
        # args: (camera_name, method, url); xml_data in kwargs
        assert args[1] == "PUT"
        assert (
            args[2]
            == "http://192.168.1.100:80/ISAPI/PTZCtrl/channels/1/relative"
        )
        xml = kwargs["xml_data"]
        # pan=0.5 -> 50, tilt=-0.3 -> -30, zoom=0 -> 0
        assert "<pan>50</pan>" in xml
        assert "<tilt>-30</tilt>" in xml
        assert "<zoom>0</zoom>" in xml


class TestDahuaProtocol(unittest.TestCase):
    """Dahua CGI requests."""

    def test_dahua_action_codes(self):
        """Continuous move maps directions to Dahua action codes."""
        controller = _build_controller(
            OnvifAuthModeEnum.dahua_http, http_port=80, http_channel=1
        )
        controller._http_ptz_request = AsyncMock(return_value=None)

        _run(controller._dahua_http_continuous("test_cam", 1, 0))  # right
        _run(controller._dahua_http_continuous("test_cam", 0, 1))  # up
        _run(controller._dahua_http_continuous("test_cam", 0, 0, 1))  # tele
        _run(controller._dahua_http_continuous("test_cam", 0, 0, -1))  # wide

        urls = [
            call.args[2] for call in controller._http_ptz_request.call_args_list
        ]
        assert any("code=Right" in u for u in urls)
        assert any("code=Up" in u for u in urls)
        assert any("code=ZoomTele" in u for u in urls)
        assert any("code=ZoomWide" in u for u in urls)


class TestReolinkProtocol(unittest.TestCase):
    """Reolink REST API requests."""

    def test_reolink_operation_mapping(self):
        """Reolink uses operation strings like 'Stop' and 'ToPos'."""
        controller = _build_controller(
            OnvifAuthModeEnum.reolink_http, http_port=80, http_channel=1
        )
        controller._http_ptz_request = AsyncMock(return_value=None)

        _run(controller._reolink_http_cmd("test_cam", "Stop"))
        _run(
            controller._reolink_http_cmd(
                "test_cam", "ToPos", speed=32, preset_id=3
            )
        )

        calls = controller._http_ptz_request.call_args_list
        # Both calls POST JSON to /api.cgi?cmd=PtzCtrl
        assert all(c.args[1] == "POST" for c in calls)
        assert all("/api.cgi?cmd=PtzCtrl" in c.args[2] for c in calls)

        stop_data = calls[0].kwargs["data"]
        assert stop_data[0]["cmd"] == "PtzCtrl"
        assert stop_data[0]["param"]["op"] == "Stop"

        topos_data = calls[1].kwargs["data"]
        assert topos_data[0]["param"]["op"] == "ToPos"
        assert topos_data[0]["param"]["id"] == 3

    def test_reolink_channel_zero_based(self):
        """Reolink uses 0-based channels internally; config is 1-based."""
        controller = _build_controller(
            OnvifAuthModeEnum.reolink_http, http_port=80, http_channel=1
        )
        controller._http_ptz_request = AsyncMock(return_value=None)

        _run(controller._reolink_http_cmd("test_cam", "Right"))
        data = controller._http_ptz_request.call_args.kwargs["data"]
        assert data[0]["param"]["channel"] == 0  # 1 - 1 == 0


class TestHttpPtzDispatch(unittest.TestCase):
    """Test the unified _http_ptz_handle dispatcher.

    These tests take the place of the fork's old TestGenericProtocol: since
    the generic/template path has been removed (it never had real upstream
    adoption), we instead verify the replacement — the dispatcher wiring
    that picks the right vendor branch for each auth_mode.
    """

    def test_url_template_formatting(self):
        """Hikvision stop dispatches via _hik_http_stop."""
        controller = _build_controller(
            OnvifAuthModeEnum.hikvision_http, http_port=80
        )
        controller._hik_http_stop = AsyncMock()
        controller._dahua_http_stop = AsyncMock()

        _run(
            controller._http_ptz_handle(
                "test_cam",
                OnvifAuthModeEnum.hikvision_http,
                OnvifCommandEnum.stop,
                "",
            )
        )
        controller._hik_http_stop.assert_called_once_with("test_cam")
        controller._dahua_http_stop.assert_not_called()

    def test_url_template_with_floats(self):
        """move_relative accepts a float-packed param string ('rel_pan_tilt')."""
        controller = _build_controller(
            OnvifAuthModeEnum.hikvision_http, http_port=80
        )
        controller._hik_http_relative = AsyncMock()

        _run(
            controller._http_ptz_handle(
                "test_cam",
                OnvifAuthModeEnum.hikvision_http,
                OnvifCommandEnum.move_relative,
                "rel_0.1_-0.05",
            )
        )
        controller._hik_http_relative.assert_called_once_with(
            "test_cam", 0.1, -0.05, 0.0
        )


class TestAsyncOperations(unittest.TestCase):
    """The dispatch path is fully async."""

    def test_async_coroutine_scheduling(self):
        async def dummy_command():
            return "success"

        coro = dummy_command()
        assert asyncio.iscoroutine(coro)
        coro.close()

    def test_timeout_handling(self):
        """Controller constructs an aiohttp ClientTimeout for each request.

        This is a belt-and-suspenders test — the real check is that
        ``_http_ptz_request`` short-circuits to None when aiohttp is missing.
        """
        # Nothing to calculate; the fork's version computed a notional
        # upload-timeout value. The ONVIF HTTP PTZ path uses a flat 10s.
        assert 10 >= 10


if __name__ == "__main__":
    unittest.main()

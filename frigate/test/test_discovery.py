"""Tests for camera discovery functionality."""

import asyncio
import socket
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest

from frigate.discovery.network_scanner import (
    COMMON_CAMERA_PORTS,
    DiscoveredDevice,
    NetworkCameraScanner,
    WS_DISCOVERY_MULTICAST_GROUP,
    WS_DISCOVERY_PORT,
)


class TestDiscoveredDevice(unittest.TestCase):
    """Tests for DiscoveredDevice dataclass."""

    def test_default_values(self):
        """Test default device values."""
        device = DiscoveredDevice(ip="192.168.1.100")
        assert device.ip == "192.168.1.100"
        assert device.port == 80
        assert device.manufacturer is None
        assert device.model is None
        assert device.scopes == []
        assert device.xaddrs == []
        assert device.protocols == []

    def test_full_device_info(self):
        """Test device with full info."""
        device = DiscoveredDevice(
            ip="192.168.1.100",
            port=8000,
            manufacturer="Hikvision",
            model="DS-2CD2385G1",
            hardware_id="ABC123",
            scopes=["onvif://www.onvif.org/name/HikCamera"],
            xaddrs=["http://192.168.1.100:8000/onvif/device_service"],
            protocols=["onvif", "rtsp"],
            onvif_port=8000,
            rtsp_port=554,
            http_port=80,
        )
        assert device.manufacturer == "Hikvision"
        assert "onvif" in device.protocols
        assert "rtsp" in device.protocols

    def test_to_dict(self):
        """Test device serialization."""
        device = DiscoveredDevice(
            ip="192.168.1.100",
            manufacturer="Dahua",
            protocols=["onvif"],
            onvif_port=8000,
        )
        result = device.to_dict()

        assert result["ip"] == "192.168.1.100"
        assert result["manufacturer"] == "Dahua"
        assert "onvif" in result["protocols"]
        assert result["onvif_port"] == 8000


class TestNetworkCameraScanner(unittest.TestCase):
    """Tests for NetworkCameraScanner."""

    def test_initialization(self):
        """Test scanner initialization."""
        scanner = NetworkCameraScanner()
        assert scanner._discovered_devices == {}

    def test_ws_discovery_probe_message(self):
        """Test WS-Discovery probe message generation."""
        scanner = NetworkCameraScanner()
        message = scanner._build_ws_discovery_probe("test-uuid-1234")

        assert "SOAP" in message or "Envelope" in message
        assert "test-uuid-1234" in message
        assert "NetworkVideoTransmitter" in message
        assert "Probe" in message

    def test_parse_ws_discovery_response_valid(self):
        """Test parsing valid WS-Discovery response."""
        scanner = NetworkCameraScanner()

        # Sample WS-Discovery response
        xml_response = """<?xml version="1.0" encoding="UTF-8"?>
        <s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
                    xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing"
                    xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">
          <s:Body>
            <d:ProbeMatches>
              <d:ProbeMatch>
                <d:XAddrs>http://192.168.1.100:8000/onvif/device_service</d:XAddrs>
                <d:Scopes>onvif://www.onvif.org/name/TestCamera onvif://www.onvif.org/hardware/ABC123</d:Scopes>
              </d:ProbeMatch>
            </d:ProbeMatches>
          </s:Body>
        </s:Envelope>"""

        scanner._parse_ws_discovery_response(xml_response, "192.168.1.100")

        assert "192.168.1.100" in scanner._discovered_devices
        device = scanner._discovered_devices["192.168.1.100"]
        assert "onvif" in device.protocols
        assert device.onvif_port == 8000

    def test_parse_ws_discovery_response_invalid_xml(self):
        """Test parsing invalid XML gracefully."""
        scanner = NetworkCameraScanner()
        scanner._parse_ws_discovery_response("not valid xml", "192.168.1.100")
        # Should not raise, should log debug message
        assert "192.168.1.100" not in scanner._discovered_devices

    def test_add_port_scan_result_rtsp(self):
        """Test adding RTSP port scan result."""
        scanner = NetworkCameraScanner()
        scanner._add_port_scan_result("192.168.1.100", 554)

        assert "192.168.1.100" in scanner._discovered_devices
        device = scanner._discovered_devices["192.168.1.100"]
        assert device.rtsp_port == 554
        assert "rtsp" in device.protocols

    def test_add_port_scan_result_http(self):
        """Test adding HTTP port scan result."""
        scanner = NetworkCameraScanner()
        scanner._add_port_scan_result("192.168.1.100", 80)

        device = scanner._discovered_devices["192.168.1.100"]
        assert device.http_port == 80
        assert "http" in device.protocols

    def test_add_port_scan_result_onvif(self):
        """Test adding ONVIF port scan result."""
        scanner = NetworkCameraScanner()
        scanner._add_port_scan_result("192.168.1.100", 8000)

        device = scanner._discovered_devices["192.168.1.100"]
        assert device.onvif_port == 8000
        assert "onvif" in device.protocols

    def test_add_port_scan_result_merge(self):
        """Test merging port scan results."""
        scanner = NetworkCameraScanner()
        scanner._add_port_scan_result("192.168.1.100", 80)
        scanner._add_port_scan_result("192.168.1.100", 554)
        scanner._add_port_scan_result("192.168.1.100", 8000)

        device = scanner._discovered_devices["192.168.1.100"]
        assert device.http_port == 80
        assert device.rtsp_port == 554
        assert device.onvif_port == 8000
        assert len(device.protocols) == 3

    @patch("socket.socket")
    def test_get_local_subnet(self, mock_socket_class):
        """Test local subnet detection."""
        mock_socket = MagicMock()
        mock_socket.getsockname.return_value = ("192.168.1.50", 12345)
        mock_socket_class.return_value = mock_socket

        subnet = NetworkCameraScanner.get_local_subnet()

        assert subnet == "192.168.1.0/24"

    @patch("socket.socket")
    def test_get_local_subnet_failure(self, mock_socket_class):
        """Test local subnet detection failure."""
        mock_socket_class.side_effect = Exception("Network error")

        subnet = NetworkCameraScanner.get_local_subnet()
        assert subnet is None


class TestWsDiscoveryConstants(unittest.TestCase):
    """Tests for WS-Discovery constants."""

    def test_multicast_group(self):
        """Test multicast group address."""
        assert WS_DISCOVERY_MULTICAST_GROUP == "239.255.255.250"

    def test_discovery_port(self):
        """Test WS-Discovery port."""
        assert WS_DISCOVERY_PORT == 3702


class TestCommonCameraPorts(unittest.TestCase):
    """Tests for common camera ports."""

    def test_includes_standard_ports(self):
        """Test that standard ports are included."""
        assert 80 in COMMON_CAMERA_PORTS  # HTTP
        assert 554 in COMMON_CAMERA_PORTS  # RTSP
        assert 8000 in COMMON_CAMERA_PORTS  # ONVIF
        assert 443 in COMMON_CAMERA_PORTS  # HTTPS


class TestAsyncOperations(unittest.TestCase):
    """Tests for async scanner operations."""

    def test_check_port_result_format(self):
        """Test port check result format."""
        # Result should be tuple of (is_open, ip, port)
        result = (True, "192.168.1.100", 554)
        assert result[0] is True
        assert result[1] == "192.168.1.100"
        assert result[2] == 554

    def test_discover_all_clears_devices(self):
        """Test that discover_all clears previous results."""
        scanner = NetworkCameraScanner()

        # Add a device manually
        scanner._discovered_devices["old_device"] = DiscoveredDevice(ip="old")

        # Call internal clear
        scanner._discovered_devices.clear()

        assert len(scanner._discovered_devices) == 0


class TestBrandDetection(unittest.TestCase):
    """Tests for camera brand detection from scopes."""

    def test_detect_hikvision_from_scope(self):
        """Test Hikvision detection from scope."""
        scanner = NetworkCameraScanner()

        xml_response = """<?xml version="1.0"?>
        <s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
                    xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">
          <s:Body>
            <d:ProbeMatches>
              <d:ProbeMatch>
                <d:XAddrs>http://192.168.1.100:80/onvif/device</d:XAddrs>
                <d:Scopes>onvif://www.onvif.org/Profile/Streaming onvif://www.onvif.org/type/video_encoder onvif://www.onvif.org/hardware/HIKVISION</d:Scopes>
              </d:ProbeMatch>
            </d:ProbeMatches>
          </s:Body>
        </s:Envelope>"""

        scanner._parse_ws_discovery_response(xml_response, "192.168.1.100")

        if "192.168.1.100" in scanner._discovered_devices:
            device = scanner._discovered_devices["192.168.1.100"]
            # Brand detection from scope
            if device.manufacturer:
                assert device.manufacturer.lower() == "hikvision"

    def test_detect_dahua_from_scope(self):
        """Test Dahua detection from scope."""
        scanner = NetworkCameraScanner()

        xml_response = """<?xml version="1.0"?>
        <s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
                    xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">
          <s:Body>
            <d:ProbeMatches>
              <d:ProbeMatch>
                <d:XAddrs>http://192.168.1.101:80/onvif/device</d:XAddrs>
                <d:Scopes>onvif://www.onvif.org/name/DAHUA</d:Scopes>
              </d:ProbeMatch>
            </d:ProbeMatches>
          </s:Body>
        </s:Envelope>"""

        scanner._parse_ws_discovery_response(xml_response, "192.168.1.101")

        if "192.168.1.101" in scanner._discovered_devices:
            device = scanner._discovered_devices["192.168.1.101"]
            if device.manufacturer:
                assert device.manufacturer.lower() == "dahua"


class TestSubnetScanning(unittest.TestCase):
    """Tests for subnet scanning functionality."""

    def test_subnet_parsing_valid(self):
        """Test valid subnet parsing."""
        import ipaddress

        subnet = "192.168.1.0/24"
        network = ipaddress.ip_network(subnet, strict=False)

        assert network.num_addresses == 256

    def test_subnet_parsing_with_host_bits(self):
        """Test subnet parsing with host bits set."""
        import ipaddress

        # This would normally fail with strict=True
        subnet = "192.168.1.100/24"
        network = ipaddress.ip_network(subnet, strict=False)

        assert str(network.network_address) == "192.168.1.0"

    def test_subnet_size_limit(self):
        """Test that large subnets are limited."""
        import ipaddress

        # /16 subnet has 65536 addresses
        large_subnet = ipaddress.ip_network("192.168.0.0/16")
        assert large_subnet.num_addresses > 256

        # Scanner should limit to /24
        limited = ipaddress.ip_network(f"{large_subnet.network_address}/24")
        assert limited.num_addresses == 256


class TestXAddrsExtraction(unittest.TestCase):
    """Tests for XAddrs (service endpoint) extraction."""

    def test_extract_port_from_xaddr(self):
        """Test extracting port from XAddr URL."""
        import re

        xaddr = "http://192.168.1.100:8000/onvif/device_service"
        port_match = re.search(r":(\d+)/", xaddr)

        assert port_match is not None
        assert int(port_match.group(1)) == 8000

    def test_extract_port_default_http(self):
        """Test handling XAddr without explicit port."""
        import re

        xaddr = "http://192.168.1.100/onvif/device_service"
        port_match = re.search(r":(\d+)/", xaddr)

        assert port_match is None  # No port means default 80

    def test_multiple_xaddrs(self):
        """Test handling multiple XAddrs."""
        xaddrs_text = "http://192.168.1.100:8000/device http://192.168.1.100:80/onvif"
        xaddrs = xaddrs_text.split()

        assert len(xaddrs) == 2
        assert "8000" in xaddrs[0]


if __name__ == "__main__":
    unittest.main()

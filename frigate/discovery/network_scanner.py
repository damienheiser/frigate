"""Network camera discovery via WS-Discovery and port scanning."""

import asyncio
import ipaddress
import logging
import re
import socket
import struct
import uuid
from dataclasses import dataclass, field
from typing import Optional
from xml.etree import ElementTree

logger = logging.getLogger(__name__)

# WS-Discovery constants
WS_DISCOVERY_MULTICAST_GROUP = "239.255.255.250"
WS_DISCOVERY_PORT = 3702
WS_DISCOVERY_NAMESPACE = {
    "s": "http://www.w3.org/2003/05/soap-envelope",
    "a": "http://schemas.xmlsoap.org/ws/2004/08/addressing",
    "d": "http://schemas.xmlsoap.org/ws/2005/04/discovery",
    "dn": "http://www.onvif.org/ver10/network/wsdl",
}

# Common camera ports to scan
COMMON_CAMERA_PORTS = [80, 554, 8000, 8080, 8081, 8554, 8888, 443]


@dataclass
class DiscoveredDevice:
    """Represents a discovered network device."""

    ip: str
    port: int = 80
    manufacturer: Optional[str] = None
    model: Optional[str] = None
    hardware_id: Optional[str] = None
    scopes: list[str] = field(default_factory=list)
    xaddrs: list[str] = field(default_factory=list)
    protocols: list[str] = field(default_factory=list)
    onvif_port: Optional[int] = None
    rtsp_port: Optional[int] = None
    http_port: Optional[int] = None

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "ip": self.ip,
            "port": self.port,
            "manufacturer": self.manufacturer,
            "model": self.model,
            "hardware_id": self.hardware_id,
            "scopes": self.scopes,
            "xaddrs": self.xaddrs,
            "protocols": self.protocols,
            "onvif_port": self.onvif_port,
            "rtsp_port": self.rtsp_port,
            "http_port": self.http_port,
        }


class NetworkCameraScanner:
    """Discovers cameras on local network using WS-Discovery and port scanning.

    WS-Discovery is the primary method for finding ONVIF-compliant cameras.
    Port scanning serves as a fallback for cameras that don't respond to WS-Discovery.
    """

    def __init__(self) -> None:
        """Initialize the network scanner."""
        self._discovered_devices: dict[str, DiscoveredDevice] = {}

    async def discover_all(
        self,
        timeout: float = 5.0,
        scan_ports: bool = True,
        subnet: Optional[str] = None,
    ) -> list[DiscoveredDevice]:
        """Run full discovery: WS-Discovery + optional port scan.

        Args:
            timeout: Timeout in seconds for each discovery method
            scan_ports: Whether to also scan common camera ports
            subnet: Optional subnet to scan (e.g., "192.168.1.0/24")

        Returns:
            List of discovered devices
        """
        self._discovered_devices.clear()

        # Run WS-Discovery
        logger.info("Starting WS-Discovery probe...")
        await self.ws_discovery(timeout=timeout)
        logger.info(f"WS-Discovery found {len(self._discovered_devices)} devices")

        # Optionally scan ports
        if scan_ports and subnet:
            logger.info(f"Starting port scan on {subnet}...")
            await self.scan_subnet(subnet, timeout=timeout / 2)
            logger.info(f"Total devices after port scan: {len(self._discovered_devices)}")

        return list(self._discovered_devices.values())

    async def ws_discovery(self, timeout: float = 5.0) -> list[DiscoveredDevice]:
        """Perform WS-Discovery multicast probe for ONVIF devices.

        Sends a SOAP probe message to the WS-Discovery multicast group
        and collects ProbeMatch responses from ONVIF devices.

        Args:
            timeout: Time to wait for responses in seconds

        Returns:
            List of discovered devices
        """
        message_id = uuid.uuid4()
        probe_message = self._build_ws_discovery_probe(str(message_id))

        # Create UDP socket for multicast
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.setblocking(False)

        try:
            # Send probe to multicast group
            sock.sendto(
                probe_message.encode("utf-8"),
                (WS_DISCOVERY_MULTICAST_GROUP, WS_DISCOVERY_PORT),
            )
            logger.debug(f"Sent WS-Discovery probe (message_id: {message_id})")

            # Collect responses
            loop = asyncio.get_event_loop()
            end_time = loop.time() + timeout

            while loop.time() < end_time:
                try:
                    data, addr = await asyncio.wait_for(
                        loop.sock_recvfrom(sock, 65535),
                        timeout=end_time - loop.time(),
                    )
                    self._parse_ws_discovery_response(data.decode("utf-8"), addr[0])
                except asyncio.TimeoutError:
                    break
                except Exception as e:
                    logger.debug(f"Error receiving WS-Discovery response: {e}")

        finally:
            sock.close()

        return list(self._discovered_devices.values())

    async def scan_subnet(
        self,
        subnet: str,
        ports: Optional[list[int]] = None,
        timeout: float = 2.0,
    ) -> list[DiscoveredDevice]:
        """Scan subnet for common camera ports.

        Args:
            subnet: Subnet in CIDR notation (e.g., "192.168.1.0/24")
            ports: List of ports to scan (defaults to common camera ports)
            timeout: Timeout per connection attempt

        Returns:
            List of discovered devices with open ports
        """
        if ports is None:
            ports = COMMON_CAMERA_PORTS

        try:
            network = ipaddress.ip_network(subnet, strict=False)
        except ValueError as e:
            logger.error(f"Invalid subnet: {subnet} - {e}")
            return []

        # Limit to /24 or smaller to avoid scanning too many hosts
        if network.num_addresses > 256:
            logger.warning(f"Subnet {subnet} too large, limiting to first 256 hosts")
            network = ipaddress.ip_network(f"{network.network_address}/24", strict=False)

        # Create scan tasks for all IP/port combinations
        tasks = []
        for ip in network.hosts():
            ip_str = str(ip)
            # Skip already discovered devices
            if ip_str not in self._discovered_devices:
                for port in ports:
                    tasks.append(self._check_port(ip_str, port, timeout))

        # Run scans with concurrency limit
        semaphore = asyncio.Semaphore(100)

        async def limited_scan(task):
            async with semaphore:
                return await task

        results = await asyncio.gather(
            *[limited_scan(t) for t in tasks], return_exceptions=True
        )

        # Process results
        for result in results:
            if isinstance(result, tuple) and result[0]:
                ip, port = result[1], result[2]
                self._add_port_scan_result(ip, port)

        return list(self._discovered_devices.values())

    async def _check_port(
        self, ip: str, port: int, timeout: float
    ) -> tuple[bool, str, int]:
        """Check if a port is open on the given IP.

        Args:
            ip: IP address to check
            port: Port number
            timeout: Connection timeout

        Returns:
            Tuple of (is_open, ip, port)
        """
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(ip, port),
                timeout=timeout,
            )
            writer.close()
            await writer.wait_closed()
            return (True, ip, port)
        except (asyncio.TimeoutError, OSError, ConnectionRefusedError):
            return (False, ip, port)

    def _add_port_scan_result(self, ip: str, port: int) -> None:
        """Add port scan result to discovered devices.

        Args:
            ip: IP address
            port: Open port number
        """
        if ip not in self._discovered_devices:
            self._discovered_devices[ip] = DiscoveredDevice(ip=ip)

        device = self._discovered_devices[ip]

        # Categorize port
        if port == 554 or port == 8554:
            device.rtsp_port = port
            if "rtsp" not in device.protocols:
                device.protocols.append("rtsp")
        elif port in [80, 8080, 8081, 8888, 443]:
            device.http_port = port
            if "http" not in device.protocols:
                device.protocols.append("http")
        elif port == 8000:
            # Common ONVIF port
            device.onvif_port = port
            if "onvif" not in device.protocols:
                device.protocols.append("onvif")

    def _build_ws_discovery_probe(self, message_id: str) -> str:
        """Build WS-Discovery SOAP probe message.

        Args:
            message_id: Unique message identifier

        Returns:
            XML SOAP message string
        """
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
            xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing"
            xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"
            xmlns:dn="http://www.onvif.org/ver10/network/wsdl">
  <s:Header>
    <a:Action s:mustUnderstand="1">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action>
    <a:MessageID>urn:uuid:{message_id}</a:MessageID>
    <a:To s:mustUnderstand="1">urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To>
  </s:Header>
  <s:Body>
    <d:Probe>
      <d:Types>dn:NetworkVideoTransmitter</d:Types>
    </d:Probe>
  </s:Body>
</s:Envelope>"""

    def _parse_ws_discovery_response(self, xml_data: str, source_ip: str) -> None:
        """Parse WS-Discovery ProbeMatch response.

        Args:
            xml_data: XML response string
            source_ip: IP address of responding device
        """
        try:
            root = ElementTree.fromstring(xml_data)

            # Find ProbeMatch elements
            for match in root.findall(".//d:ProbeMatch", WS_DISCOVERY_NAMESPACE):
                device = DiscoveredDevice(ip=source_ip)
                device.protocols.append("onvif")

                # Extract XAddrs (service endpoints)
                xaddrs_elem = match.find("d:XAddrs", WS_DISCOVERY_NAMESPACE)
                if xaddrs_elem is not None and xaddrs_elem.text:
                    device.xaddrs = xaddrs_elem.text.split()
                    # Extract ONVIF port from first XAddr
                    for xaddr in device.xaddrs:
                        port_match = re.search(r":(\d+)/", xaddr)
                        if port_match:
                            device.onvif_port = int(port_match.group(1))
                            break

                # Extract scopes
                scopes_elem = match.find("d:Scopes", WS_DISCOVERY_NAMESPACE)
                if scopes_elem is not None and scopes_elem.text:
                    device.scopes = scopes_elem.text.split()

                    # Parse scope data for device info
                    for scope in device.scopes:
                        scope_lower = scope.lower()
                        if "hardware" in scope_lower:
                            device.hardware_id = scope.split("/")[-1]
                        elif "name" in scope_lower:
                            # Often contains model info
                            name_part = scope.split("/")[-1]
                            if not device.model:
                                device.model = name_part
                        elif any(brand in scope_lower for brand in [
                            "hikvision", "dahua", "reolink", "amcrest",
                            "axis", "hanwha", "vivotek", "uniview"
                        ]):
                            # Extract manufacturer from scope
                            for brand in ["hikvision", "dahua", "reolink", "amcrest",
                                          "axis", "hanwha", "vivotek", "uniview"]:
                                if brand in scope_lower:
                                    device.manufacturer = brand.capitalize()
                                    break

                # Update or add device
                if source_ip in self._discovered_devices:
                    # Merge with existing
                    existing = self._discovered_devices[source_ip]
                    existing.scopes = device.scopes or existing.scopes
                    existing.xaddrs = device.xaddrs or existing.xaddrs
                    existing.onvif_port = device.onvif_port or existing.onvif_port
                    existing.manufacturer = device.manufacturer or existing.manufacturer
                    existing.model = device.model or existing.model
                    existing.hardware_id = device.hardware_id or existing.hardware_id
                    if "onvif" not in existing.protocols:
                        existing.protocols.append("onvif")
                else:
                    self._discovered_devices[source_ip] = device

                logger.debug(
                    f"WS-Discovery found: {source_ip} "
                    f"(manufacturer={device.manufacturer}, model={device.model})"
                )

        except ElementTree.ParseError as e:
            logger.debug(f"Failed to parse WS-Discovery response: {e}")
        except Exception as e:
            logger.debug(f"Error processing WS-Discovery response: {e}")

    @staticmethod
    def get_local_subnet() -> Optional[str]:
        """Detect the local subnet for scanning.

        Returns:
            Subnet in CIDR notation or None if detection fails
        """
        try:
            # Create a socket to determine local IP
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()

            # Assume /24 subnet (most common for home/office networks)
            ip_parts = local_ip.rsplit(".", 1)
            return f"{ip_parts[0]}.0/24"
        except Exception as e:
            logger.warning(f"Failed to detect local subnet: {e}")
            return None

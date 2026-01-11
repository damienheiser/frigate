"""Camera discovery and configuration builder API endpoints."""

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from frigate.api.auth import require_role
from frigate.api.defs.tags import Tags
from frigate.discovery import (
    BrandDetector,
    EnhancedOnvifProbe,
    NetworkCameraScanner,
    StreamTester,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=[Tags.camera])

# Store for background discovery results
_discovery_results: dict = {}
_discovery_tasks: dict = {}


class DiscoverRequest(BaseModel):
    """Request body for network discovery."""

    subnet: Optional[str] = Field(
        default=None,
        description="Subnet to scan in CIDR notation (e.g., 192.168.1.0/24)",
    )
    timeout: float = Field(
        default=5.0,
        ge=1.0,
        le=30.0,
        description="Discovery timeout in seconds",
    )
    scan_ports: bool = Field(
        default=True,
        description="Also scan common camera ports",
    )


class ProbeRequest(BaseModel):
    """Request body for ONVIF probing."""

    ip: str = Field(..., description="Camera IP address")
    port: int = Field(default=8000, description="ONVIF port")
    username: str = Field(default="", description="Authentication username")
    password: str = Field(default="", description="Authentication password")


class StreamTestRequest(BaseModel):
    """Request body for stream testing."""

    url: str = Field(..., description="Stream URL to test")
    capture_thumbnail: bool = Field(
        default=True, description="Capture a test frame"
    )


class StreamDiscoverRequest(BaseModel):
    """Request body for discovering streams on a camera."""

    ip: str = Field(..., description="Camera IP address")
    rtsp_port: int = Field(default=554, description="RTSP port")
    username: str = Field(default="", description="Authentication username")
    password: str = Field(default="", description="Authentication password")
    manufacturer: Optional[str] = Field(
        default=None, description="Manufacturer hint for path prioritization"
    )


class BrandDetectRequest(BaseModel):
    """Request body for brand detection."""

    ip: str = Field(..., description="Camera IP address")
    http_port: int = Field(default=80, description="HTTP port")
    username: str = Field(default="", description="Authentication username")
    password: str = Field(default="", description="Authentication password")


class GenerateConfigRequest(BaseModel):
    """Request body for generating camera configuration."""

    name: str = Field(..., description="Camera name (alphanumeric, underscores)")
    ip: str = Field(..., description="Camera IP address")
    main_stream_path: str = Field(..., description="Main stream RTSP path")
    sub_stream_path: Optional[str] = Field(
        default=None, description="Sub stream RTSP path for detection"
    )
    rtsp_port: int = Field(default=554, description="RTSP port")
    username: str = Field(default="", description="Stream authentication username")
    password: str = Field(default="", description="Stream authentication password")
    onvif_enabled: bool = Field(default=False, description="Enable ONVIF")
    onvif_port: int = Field(default=8000, description="ONVIF port")
    onvif_username: str = Field(default="", description="ONVIF username")
    onvif_password: str = Field(default="", description="ONVIF password")
    detect_width: int = Field(default=1280, description="Detection width")
    detect_height: int = Field(default=720, description="Detection height")
    detect_fps: int = Field(default=5, description="Detection FPS")
    record_enabled: bool = Field(default=True, description="Enable recording")
    snapshots_enabled: bool = Field(default=True, description="Enable snapshots")


@router.post(
    "/config/discover",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Discover cameras on network",
    description="""Starts network camera discovery using WS-Discovery and optional port scanning.
    Returns a task ID that can be polled for results.""",
)
async def discover_cameras(
    request: Request,
    body: DiscoverRequest,
    background_tasks: BackgroundTasks,
):
    """Start camera discovery scan."""
    import uuid

    task_id = str(uuid.uuid4())

    # Initialize result
    _discovery_results[task_id] = {
        "status": "running",
        "devices": [],
        "error": None,
    }

    # Start background discovery
    background_tasks.add_task(
        _run_discovery,
        task_id,
        body.subnet,
        body.timeout,
        body.scan_ports,
    )

    return JSONResponse(
        content={
            "success": True,
            "task_id": task_id,
            "message": "Discovery started",
        }
    )


@router.get(
    "/config/discover/{task_id}",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Get discovery results",
    description="Poll for discovery task results.",
)
async def get_discovery_results(task_id: str):
    """Get results of a discovery task."""
    if task_id not in _discovery_results:
        return JSONResponse(
            status_code=404,
            content={"success": False, "message": "Task not found"},
        )

    result = _discovery_results[task_id]

    # Clean up completed tasks after retrieval
    if result["status"] in ["completed", "error"]:
        # Keep for 5 minutes then cleanup would happen
        pass

    return JSONResponse(content={"success": True, **result})


async def _run_discovery(
    task_id: str,
    subnet: Optional[str],
    timeout: float,
    scan_ports: bool,
):
    """Background task for network discovery."""
    try:
        scanner = NetworkCameraScanner()

        # Auto-detect subnet if not provided
        if not subnet and scan_ports:
            subnet = scanner.get_local_subnet()

        devices = await scanner.discover_all(
            timeout=timeout,
            scan_ports=scan_ports,
            subnet=subnet,
        )

        _discovery_results[task_id] = {
            "status": "completed",
            "devices": [d.to_dict() for d in devices],
            "error": None,
        }

    except Exception as e:
        logger.error(f"Discovery failed: {e}")
        _discovery_results[task_id] = {
            "status": "error",
            "devices": [],
            "error": str(e),
        }


@router.post(
    "/config/probe",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Probe camera via ONVIF",
    description="""Performs detailed ONVIF probing to extract device information,
    stream profiles, and PTZ capabilities.""",
)
async def probe_camera(body: ProbeRequest):
    """Probe a camera using ONVIF."""
    probe = EnhancedOnvifProbe(timeout=15)

    result = await probe.probe(
        host=body.ip,
        port=body.port,
        username=body.username,
        password=body.password,
    )

    return JSONResponse(content={"success": result.success, **result.to_dict()})


@router.post(
    "/config/stream/test",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Test a stream URL",
    description="""Tests stream connectivity and extracts codec, resolution,
    and other properties using ffprobe.""",
)
async def test_stream(request: Request, body: StreamTestRequest):
    """Test a stream URL."""
    ffmpeg_config = request.app.frigate_config.ffmpeg

    tester = StreamTester(
        ffprobe_path=ffmpeg_config.ffprobe_path,
        ffmpeg_path=ffmpeg_config.ffmpeg_path,
        timeout=10,
    )

    result = await tester.test_stream(
        url=body.url,
        capture_thumbnail=body.capture_thumbnail,
    )

    return JSONResponse(content={"success": result.success, **result.to_dict()})


@router.post(
    "/config/stream/discover",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Discover streams on a camera",
    description="""Tries common RTSP paths to find working streams on a camera.
    Returns all successful stream configurations sorted by resolution.""",
)
async def discover_streams(request: Request, body: StreamDiscoverRequest):
    """Discover available streams on a camera."""
    ffmpeg_config = request.app.frigate_config.ffmpeg

    tester = StreamTester(
        ffprobe_path=ffmpeg_config.ffprobe_path,
        ffmpeg_path=ffmpeg_config.ffmpeg_path,
        timeout=10,
    )

    results = await tester.test_rtsp_variants(
        ip=body.ip,
        port=body.rtsp_port,
        username=body.username,
        password=body.password,
        manufacturer=body.manufacturer,
    )

    return JSONResponse(
        content={
            "success": len(results) > 0,
            "streams": [r.to_dict() for r in results],
            "message": f"Found {len(results)} working stream(s)"
            if results
            else "No working streams found",
        }
    )


@router.post(
    "/config/brand/detect",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Detect camera brand",
    description="""Attempts to identify camera manufacturer via HTTP endpoints.
    Returns brand-specific information and suggested RTSP paths.""",
)
async def detect_brand(body: BrandDetectRequest):
    """Detect camera brand via HTTP probing."""
    detector = BrandDetector(timeout=5)

    result = await detector.detect(
        ip=body.ip,
        port=body.http_port,
        username=body.username,
        password=body.password,
    )

    return JSONResponse(content={"success": result.detected, **result.to_dict()})


@router.post(
    "/config/cameras/generate",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Generate camera configuration",
    description="""Generates YAML configuration for a camera based on discovered
    or provided parameters. Returns the configuration as YAML text.""",
)
async def generate_camera_config(body: GenerateConfigRequest):
    """Generate camera YAML configuration."""
    import re
    from urllib.parse import quote

    # Validate camera name
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9_]*$", body.name):
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Camera name must start with a letter and contain only alphanumeric characters and underscores",
            },
        )

    # Build RTSP URLs
    def build_rtsp_url(path: str) -> str:
        if body.username and body.password:
            user = quote(body.username, safe="")
            passwd = quote(body.password, safe="")
            return f"rtsp://{user}:{passwd}@{body.ip}:{body.rtsp_port}{path}"
        return f"rtsp://{body.ip}:{body.rtsp_port}{path}"

    main_stream_url = build_rtsp_url(body.main_stream_path)

    # Build configuration dictionary
    config = {
        "cameras": {
            body.name: {
                "enabled": True,
                "ffmpeg": {
                    "inputs": [],
                },
                "detect": {
                    "enabled": True,
                    "width": body.detect_width,
                    "height": body.detect_height,
                    "fps": body.detect_fps,
                },
                "record": {
                    "enabled": body.record_enabled,
                },
                "snapshots": {
                    "enabled": body.snapshots_enabled,
                },
            }
        }
    }

    cam_config = config["cameras"][body.name]

    # Configure streams
    if body.sub_stream_path:
        # Use sub stream for detection, main for recording
        sub_stream_url = build_rtsp_url(body.sub_stream_path)
        cam_config["ffmpeg"]["inputs"] = [
            {"path": sub_stream_url, "roles": ["detect"]},
            {"path": main_stream_url, "roles": ["record"]},
        ]
    else:
        # Single stream for all roles
        cam_config["ffmpeg"]["inputs"] = [
            {"path": main_stream_url, "roles": ["detect", "record"]},
        ]

    # Add ONVIF if enabled
    if body.onvif_enabled:
        cam_config["onvif"] = {
            "host": body.ip,
            "port": body.onvif_port,
        }
        if body.onvif_username:
            cam_config["onvif"]["user"] = body.onvif_username
        if body.onvif_password:
            cam_config["onvif"]["password"] = body.onvif_password

    # Convert to YAML
    try:
        import yaml

        yaml_output = yaml.dump(config, default_flow_style=False, sort_keys=False)
    except ImportError:
        # Fallback to basic formatting
        yaml_output = _dict_to_yaml(config)

    return JSONResponse(
        content={
            "success": True,
            "config": config,
            "yaml": yaml_output,
        }
    )


@router.get(
    "/config/templates",
    summary="Get configuration templates",
    description="Get FFmpeg and configuration templates for common scenarios.",
)
async def get_config_templates():
    """Get configuration templates."""
    return JSONResponse(
        content={
            "success": True,
            "templates": {
                "ffmpeg_presets": {
                    "input": [
                        {
                            "name": "preset-rtsp-generic",
                            "description": "Generic RTSP with TCP transport",
                        },
                        {
                            "name": "preset-rtsp-udp",
                            "description": "RTSP with UDP transport",
                        },
                        {
                            "name": "preset-http-generic",
                            "description": "HTTP/MJPEG streams",
                        },
                    ],
                    "hwaccel": [
                        {"name": "auto", "description": "Auto-detect hardware acceleration"},
                        {"name": "vaapi", "description": "Intel/AMD VAAPI"},
                        {"name": "cuda", "description": "NVIDIA CUDA"},
                        {"name": "qsv", "description": "Intel QuickSync"},
                    ],
                    "record": [
                        {
                            "name": "preset-record-generic",
                            "description": "Copy video stream directly",
                        },
                        {
                            "name": "preset-record-generic-audio-aac",
                            "description": "Copy video, re-encode audio to AAC",
                        },
                    ],
                },
                "detect_resolutions": [
                    {"width": 1920, "height": 1080, "name": "1080p"},
                    {"width": 1280, "height": 720, "name": "720p (Recommended)"},
                    {"width": 640, "height": 480, "name": "480p"},
                    {"width": 640, "height": 360, "name": "360p"},
                ],
                "detect_fps": [
                    {"fps": 5, "name": "5 FPS (Recommended)"},
                    {"fps": 10, "name": "10 FPS"},
                    {"fps": 15, "name": "15 FPS"},
                ],
            },
        }
    )


@router.post(
    "/config/cameras/full-setup",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Full camera setup wizard",
    description="""Performs complete camera setup: brand detection, ONVIF probe,
    stream discovery, and configuration generation.""",
)
async def full_camera_setup(
    request: Request,
    ip: str = Query(..., description="Camera IP address"),
    username: str = Query(default="", description="Camera username"),
    password: str = Query(default="", description="Camera password"),
    camera_name: Optional[str] = Query(default=None, description="Camera name"),
):
    """Perform full camera setup wizard."""
    ffmpeg_config = request.app.frigate_config.ffmpeg
    results = {
        "ip": ip,
        "brand": None,
        "onvif": None,
        "streams": [],
        "suggested_config": None,
    }

    # Step 1: Brand detection
    logger.info(f"Full setup: Detecting brand for {ip}")
    detector = BrandDetector(timeout=5)
    brand_result = await detector.detect_all_ports(ip, username=username, password=password)
    if brand_result.detected:
        results["brand"] = brand_result.to_dict()

    # Step 2: ONVIF probe
    logger.info(f"Full setup: ONVIF probe for {ip}")
    onvif_port = brand_result.onvif_port if brand_result.detected else 8000
    probe = EnhancedOnvifProbe(timeout=15)
    onvif_result = await probe.probe(
        host=ip,
        port=onvif_port,
        username=username,
        password=password,
    )
    if onvif_result.success:
        results["onvif"] = onvif_result.to_dict()

    # Step 3: Stream discovery
    logger.info(f"Full setup: Stream discovery for {ip}")
    rtsp_port = brand_result.rtsp_port if brand_result.detected else 554
    tester = StreamTester(
        ffprobe_path=ffmpeg_config.ffprobe_path,
        ffmpeg_path=ffmpeg_config.ffmpeg_path,
        timeout=10,
    )

    # Try ONVIF streams first if available
    streams = []
    if onvif_result.success and onvif_result.profiles:
        for profile in onvif_result.profiles:
            if profile.stream_uri:
                stream_result = await tester.test_stream(
                    profile.stream_uri, capture_thumbnail=True
                )
                if stream_result.success:
                    streams.append(stream_result)

    # Fall back to brand-specific paths
    if not streams:
        manufacturer = (
            brand_result.brand if brand_result.detected else onvif_result.manufacturer
        )
        streams = await tester.test_rtsp_variants(
            ip=ip,
            port=rtsp_port,
            username=username,
            password=password,
            manufacturer=manufacturer,
        )

    results["streams"] = [s.to_dict() for s in streams]

    # Step 4: Generate suggested configuration
    if streams:
        main_stream = streams[0]
        sub_stream = streams[1] if len(streams) > 1 else None

        # Extract path from URL
        from urllib.parse import urlparse

        main_path = urlparse(main_stream.url).path
        sub_path = urlparse(sub_stream.url).path if sub_stream else None

        # Generate camera name if not provided
        if not camera_name:
            brand_prefix = (brand_result.brand or "camera").lower().replace(" ", "_")
            ip_suffix = ip.replace(".", "_").split("_")[-1]
            camera_name = f"{brand_prefix}_{ip_suffix}"

        # Build config
        config = {
            "name": camera_name,
            "ip": ip,
            "main_stream_path": main_path,
            "sub_stream_path": sub_path,
            "rtsp_port": rtsp_port,
            "username": username,
            "password": "***" if password else "",
            "detect_width": main_stream.resolution_width or 1280,
            "detect_height": main_stream.resolution_height or 720,
            "detect_fps": min(int(main_stream.fps or 5), 10),
            "onvif_enabled": onvif_result.success,
            "onvif_port": onvif_port,
            "ptz_capable": onvif_result.ptz.supported if onvif_result.success else False,
        }

        results["suggested_config"] = config

    return JSONResponse(
        content={
            "success": len(results["streams"]) > 0,
            **results,
        }
    )


def _dict_to_yaml(d: dict, indent: int = 0) -> str:
    """Simple dict to YAML converter (fallback when PyYAML not available)."""
    lines = []
    prefix = "  " * indent

    for key, value in d.items():
        if isinstance(value, dict):
            lines.append(f"{prefix}{key}:")
            lines.append(_dict_to_yaml(value, indent + 1))
        elif isinstance(value, list):
            lines.append(f"{prefix}{key}:")
            for item in value:
                if isinstance(item, dict):
                    lines.append(f"{prefix}  -")
                    for k, v in item.items():
                        lines.append(f"{prefix}    {k}: {_format_yaml_value(v)}")
                else:
                    lines.append(f"{prefix}  - {_format_yaml_value(item)}")
        else:
            lines.append(f"{prefix}{key}: {_format_yaml_value(value)}")

    return "\n".join(lines)


def _format_yaml_value(value) -> str:
    """Format a value for YAML output."""
    if value is None:
        return "null"
    elif isinstance(value, bool):
        return "true" if value else "false"
    elif isinstance(value, str):
        if " " in value or ":" in value or value.startswith("{"):
            return f'"{value}"'
        return value
    else:
        return str(value)

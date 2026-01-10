"""Stream validation and testing using ffprobe."""

import asyncio
import base64
import json
import logging
import os
import tempfile
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote, urlparse, urlunparse

logger = logging.getLogger(__name__)

# Common RTSP paths by manufacturer
RTSP_PATH_TEMPLATES = {
    "hikvision": [
        "/Streaming/Channels/101",  # Main stream
        "/Streaming/Channels/102",  # Sub stream
        "/Streaming/Channels/1",
        "/ISAPI/Streaming/channels/101",
    ],
    "dahua": [
        "/cam/realmonitor?channel=1&subtype=0",  # Main stream
        "/cam/realmonitor?channel=1&subtype=1",  # Sub stream
        "/cam/realmonitor?channel=1&subtype=2",  # Mobile stream
    ],
    "reolink": [
        "/h264Preview_01_main",  # Main stream
        "/h264Preview_01_sub",  # Sub stream
        "/Preview_01_main",
        "/Preview_01_sub",
    ],
    "amcrest": [
        "/cam/realmonitor?channel=0&subtype=0",
        "/cam/realmonitor?channel=0&subtype=1",
    ],
    "tapo": [
        "/stream1",  # Main stream
        "/stream2",  # Sub stream
    ],
    "generic": [
        "/",
        "/stream",
        "/stream1",
        "/live",
        "/live/ch00_0",
        "/ch0_0.h264",
        "/cam/realmonitor",
        "/video1",
        "/video",
        "/media/video1",
    ],
}


@dataclass
class StreamTestResult:
    """Result of stream validation test."""

    success: bool = False
    url: str = ""
    error: Optional[str] = None
    latency_ms: Optional[int] = None
    video_codec: Optional[str] = None
    video_profile: Optional[str] = None
    resolution_width: Optional[int] = None
    resolution_height: Optional[int] = None
    fps: Optional[float] = None
    bitrate: Optional[int] = None
    has_audio: bool = False
    audio_codec: Optional[str] = None
    audio_channels: Optional[int] = None
    audio_sample_rate: Optional[int] = None
    thumbnail_b64: Optional[str] = None

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "success": self.success,
            "url": self._sanitize_url(self.url),
            "error": self.error,
            "latency_ms": self.latency_ms,
            "video": {
                "codec": self.video_codec,
                "profile": self.video_profile,
                "resolution": f"{self.resolution_width}x{self.resolution_height}"
                if self.resolution_width
                else None,
                "fps": self.fps,
                "bitrate": self.bitrate,
            },
            "audio": {
                "codec": self.audio_codec,
                "channels": self.audio_channels,
                "sample_rate": self.audio_sample_rate,
            }
            if self.has_audio
            else None,
            "thumbnail_b64": self.thumbnail_b64,
        }

    @staticmethod
    def _sanitize_url(url: str) -> str:
        """Remove credentials from URL for safe display."""
        try:
            parsed = urlparse(url)
            if parsed.username:
                # Replace credentials with asterisks
                safe_netloc = f"***:***@{parsed.hostname}"
                if parsed.port:
                    safe_netloc += f":{parsed.port}"
                return urlunparse(
                    (
                        parsed.scheme,
                        safe_netloc,
                        parsed.path,
                        parsed.params,
                        parsed.query,
                        parsed.fragment,
                    )
                )
        except Exception:
            pass
        return url


class StreamTester:
    """Validates and tests camera streams using ffprobe.

    Uses asyncio.create_subprocess_exec which avoids shell injection
    by passing arguments as a list rather than through a shell.
    """

    def __init__(
        self,
        ffprobe_path: str = "ffprobe",
        ffmpeg_path: str = "ffmpeg",
        timeout: int = 10,
    ) -> None:
        """Initialize the stream tester.

        Args:
            ffprobe_path: Path to ffprobe binary
            ffmpeg_path: Path to ffmpeg binary
            timeout: Timeout for stream operations in seconds
        """
        self.ffprobe_path = ffprobe_path
        self.ffmpeg_path = ffmpeg_path
        self.timeout = timeout

    async def test_stream(
        self,
        url: str,
        capture_thumbnail: bool = True,
    ) -> StreamTestResult:
        """Test stream connectivity and get properties.

        Args:
            url: Stream URL (RTSP, HTTP, etc.)
            capture_thumbnail: Whether to capture a test frame

        Returns:
            StreamTestResult with stream properties
        """
        result = StreamTestResult(url=url)

        try:
            # Measure connection latency
            import time

            start_time = time.monotonic()

            # Run ffprobe to analyze stream
            probe_result = await self._run_ffprobe(url)

            if probe_result:
                result.latency_ms = int((time.monotonic() - start_time) * 1000)
                self._parse_ffprobe_result(probe_result, result)
                result.success = True

                # Optionally capture thumbnail
                if capture_thumbnail:
                    result.thumbnail_b64 = await self._capture_thumbnail(url)
            else:
                result.error = "Failed to probe stream"

        except asyncio.TimeoutError:
            result.error = f"Stream timeout after {self.timeout}s"
        except Exception as e:
            result.error = str(e)
            logger.debug(f"Stream test failed for {url}: {e}")

        return result

    async def test_rtsp_variants(
        self,
        ip: str,
        port: int = 554,
        username: str = "",
        password: str = "",
        manufacturer: Optional[str] = None,
    ) -> list[StreamTestResult]:
        """Try common RTSP path variants for a camera.

        Args:
            ip: Camera IP address
            port: RTSP port (usually 554)
            username: Optional username
            password: Optional password
            manufacturer: Optional manufacturer hint for path prioritization

        Returns:
            List of successful stream test results
        """
        results = []

        # Build base URL with optional credentials
        if username and password:
            encoded_user = quote(username, safe="")
            encoded_pass = quote(password, safe="")
            base_url = f"rtsp://{encoded_user}:{encoded_pass}@{ip}:{port}"
        else:
            base_url = f"rtsp://{ip}:{port}"

        # Determine which paths to try
        paths_to_try = []

        # Prioritize manufacturer-specific paths
        if manufacturer:
            mfr_lower = manufacturer.lower()
            if mfr_lower in RTSP_PATH_TEMPLATES:
                paths_to_try.extend(RTSP_PATH_TEMPLATES[mfr_lower])

        # Add generic paths
        paths_to_try.extend(RTSP_PATH_TEMPLATES["generic"])

        # Remove duplicates while preserving order
        seen = set()
        unique_paths = []
        for path in paths_to_try:
            if path not in seen:
                seen.add(path)
                unique_paths.append(path)

        # Test paths with concurrency limit
        semaphore = asyncio.Semaphore(3)

        async def test_with_limit(path: str) -> Optional[StreamTestResult]:
            async with semaphore:
                url = f"{base_url}{path}"
                result = await self.test_stream(url, capture_thumbnail=False)
                if result.success:
                    return result
                return None

        # Test all paths concurrently
        tasks = [test_with_limit(path) for path in unique_paths]
        test_results = await asyncio.gather(*tasks, return_exceptions=True)

        # Collect successful results
        for res in test_results:
            if isinstance(res, StreamTestResult) and res.success:
                results.append(res)

        # Sort by resolution (highest first)
        results.sort(
            key=lambda r: (r.resolution_width or 0) * (r.resolution_height or 0),
            reverse=True,
        )

        return results

    async def quick_test(self, url: str) -> bool:
        """Quick connectivity test without full analysis.

        Args:
            url: Stream URL

        Returns:
            True if stream is accessible
        """
        try:
            # Use create_subprocess_exec (no shell) for security
            cmd = [
                self.ffprobe_path,
                "-v", "quiet",
                "-timeout", str(3_000_000),  # 3 seconds in microseconds
                "-i", url,
            ]

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
                return proc.returncode == 0
            except asyncio.TimeoutError:
                proc.kill()
                return False

        except Exception:
            return False

    async def _run_ffprobe(self, url: str) -> Optional[dict]:
        """Run ffprobe and return parsed JSON output.

        Uses create_subprocess_exec to avoid shell injection.

        Args:
            url: Stream URL

        Returns:
            Parsed ffprobe JSON output or None on failure
        """
        # Build command as list (avoids shell injection)
        cmd = [
            self.ffprobe_path,
            "-v", "quiet",
            "-timeout", str(self.timeout * 1_000_000),  # Convert to microseconds
            "-print_format", "json",
            "-show_streams",
            "-show_format",
            "-i", url,
        ]

        try:
            # Use create_subprocess_exec (not shell=True)
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(),
                timeout=self.timeout + 5,
            )

            if proc.returncode == 0 and stdout:
                return json.loads(stdout.decode("utf-8"))
            else:
                logger.debug(f"ffprobe failed: {stderr.decode('utf-8')}")
                return None

        except asyncio.TimeoutError:
            logger.debug(f"ffprobe timeout for URL")
            return None
        except json.JSONDecodeError as e:
            logger.debug(f"ffprobe JSON parse error: {e}")
            return None

    def _parse_ffprobe_result(
        self, probe_data: dict, result: StreamTestResult
    ) -> None:
        """Parse ffprobe JSON output into StreamTestResult.

        Args:
            probe_data: Parsed ffprobe JSON
            result: Result object to populate
        """
        streams = probe_data.get("streams", [])
        format_info = probe_data.get("format", {})

        # Parse video stream
        for stream in streams:
            if stream.get("codec_type") == "video":
                result.video_codec = stream.get("codec_name")
                result.video_profile = stream.get("profile")
                result.resolution_width = stream.get("width")
                result.resolution_height = stream.get("height")

                # Parse frame rate
                fps_str = stream.get("r_frame_rate") or stream.get("avg_frame_rate")
                if fps_str:
                    result.fps = self._parse_frame_rate(fps_str)

                # Bitrate from stream or format
                result.bitrate = (
                    int(stream.get("bit_rate") or 0)
                    or int(format_info.get("bit_rate") or 0)
                    or None
                )
                break

        # Parse audio stream
        for stream in streams:
            if stream.get("codec_type") == "audio":
                result.has_audio = True
                result.audio_codec = stream.get("codec_name")
                result.audio_channels = stream.get("channels")
                result.audio_sample_rate = int(stream.get("sample_rate") or 0) or None
                break

    @staticmethod
    def _parse_frame_rate(fps_str: str) -> Optional[float]:
        """Parse frame rate string (e.g., "30/1" or "29.97").

        Args:
            fps_str: Frame rate string

        Returns:
            Frame rate as float or None
        """
        try:
            if "/" in fps_str:
                num, den = fps_str.split("/")
                return float(num) / float(den)
            else:
                return float(fps_str)
        except (ValueError, ZeroDivisionError):
            return None

    async def _capture_thumbnail(self, url: str) -> Optional[str]:
        """Capture a single frame thumbnail from stream.

        Uses create_subprocess_exec to avoid shell injection.

        Args:
            url: Stream URL

        Returns:
            Base64-encoded JPEG image or None
        """
        try:
            # Create temp file for thumbnail
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                tmp_path = tmp.name

            # Build command as list (avoids shell injection)
            cmd = [
                self.ffmpeg_path,
                "-y",  # Overwrite output
                "-timeout", str(5_000_000),
                "-i", url,
                "-vframes", "1",
                "-q:v", "2",  # High quality JPEG
                "-f", "image2",
                tmp_path,
            ]

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )

            await asyncio.wait_for(proc.wait(), timeout=10)

            if proc.returncode == 0 and os.path.exists(tmp_path):
                with open(tmp_path, "rb") as f:
                    img_data = f.read()
                os.unlink(tmp_path)
                return base64.b64encode(img_data).decode("utf-8")
            else:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
                return None

        except Exception as e:
            logger.debug(f"Thumbnail capture failed: {e}")
            return None

    @staticmethod
    def build_rtsp_url(
        ip: str,
        port: int = 554,
        path: str = "/",
        username: str = "",
        password: str = "",
    ) -> str:
        """Build RTSP URL with optional credentials.

        Args:
            ip: Camera IP address
            port: RTSP port
            path: Stream path
            username: Optional username
            password: Optional password

        Returns:
            Complete RTSP URL
        """
        if username and password:
            encoded_user = quote(username, safe="")
            encoded_pass = quote(password, safe="")
            return f"rtsp://{encoded_user}:{encoded_pass}@{ip}:{port}{path}"
        else:
            return f"rtsp://{ip}:{port}{path}"

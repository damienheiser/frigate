"""System tests for frigate-hedon.

These tests bring up a real frigate-hedon:dev container via docker-compose
(session fixture) and verify that all six integrated custom features plus
the embedded go2rtc-hksv binary are present and wired correctly.

Assumptions:
    * ``frigate-hedon:dev`` image exists locally (built in Phase 10).
    * Docker and ``docker compose`` (plugin form) are installed.
    * No other process is bound to host port 5000 or 1984.

Run from the repository root::

    pytest tests/system/ -v

The fixture uses ``pull_policy: never`` in the compose file, so the test
will fail fast with a clear error if the image hasn't been built yet —
rather than hanging on a registry fetch.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
COMPOSE_FILE = str(HERE / "docker-compose.system-test.yml")
FRIGATE_URL = "http://localhost:5000"
HEALTH_TIMEOUT = 120  # seconds — first boot pulls models, so give it room

# `docker compose exec -T` avoids allocating a TTY, which matters when pytest
# runs under CI with no stdin attached.
_EXEC_PREFIX = ["docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", "frigate"]


def _http_get(path: str, timeout: int = 10) -> tuple[int, str]:
    """GET ``path`` from the Frigate API and return ``(status, body)``.

    HTTP errors (4xx/5xx) are returned rather than raised so tests can
    distinguish "endpoint not registered" (404) from "endpoint registered
    but auth/runtime rejected" (401/403/503).
    """
    req = urllib.request.Request(f"{FRIGATE_URL}{path}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode() if exc.fp else ""


def _exec_python(snippet: str) -> str:
    """Run ``python3 -c snippet`` inside the frigate container and return stdout."""
    result = subprocess.run(
        _EXEC_PREFIX + ["python3", "-c", snippet],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


@pytest.fixture(scope="session", autouse=True)
def compose_stack():
    """Bring the compose stack up for the duration of the test session."""
    env = os.environ.copy()
    subprocess.run(
        ["docker", "compose", "-f", COMPOSE_FILE, "up", "-d"],
        check=True,
        env=env,
    )

    deadline = time.time() + HEALTH_TIMEOUT
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            status, _ = _http_get("/api/version", timeout=5)
            if status == 200:
                break
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            last_error = exc
        time.sleep(2)
    else:
        # Dump logs so the failure is debuggable from CI output.
        subprocess.run(
            ["docker", "compose", "-f", COMPOSE_FILE, "logs", "--no-color"],
            check=False,
        )
        pytest.fail(
            f"Frigate did not become healthy within {HEALTH_TIMEOUT}s "
            f"(last error: {last_error!r})"
        )

    yield

    subprocess.run(
        ["docker", "compose", "-f", COMPOSE_FILE, "down", "-v"],
        check=False,
    )


# ---------------------------------------------------------------------------
# Test 1 — go2rtc embedded binary is the HKSV fork
# ---------------------------------------------------------------------------
def test_go2rtc_binary_reports_hksv_build():
    """The embedded go2rtc binary should contain the ``hksv`` version string.

    The Dockerfile comment (docker/main/Dockerfile:70) says the binary
    self-reports ``go2rtc version 1.9.14-hksv.1+dev.<sha>``. That string is
    baked into the binary by the go-build ldflags, so a case-insensitive
    byte grep is sufficient and doesn't depend on any CLI flag.
    """
    result = subprocess.run(
        _EXEC_PREFIX + [
            "sh", "-c",
            "grep -ia hksv /usr/local/go2rtc/bin/go2rtc | head -c 256",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"grep on go2rtc binary failed: rc={result.returncode} "
        f"stderr={result.stderr!r}"
    )
    assert "hksv" in result.stdout.lower(), (
        f"go2rtc binary does not contain 'hksv' build string: "
        f"{result.stdout[:200]!r}"
    )


# ---------------------------------------------------------------------------
# Test 2 — RF-DETR model type registered
# ---------------------------------------------------------------------------
def test_rfdetr_model_type_registered():
    """``ModelTypeEnum.rfdetr`` should exist (inherited from upstream dev)."""
    out = _exec_python(
        "from frigate.detectors.detector_config import ModelTypeEnum; "
        "print(ModelTypeEnum.rfdetr.value)"
    )
    assert "rfdetr" in out.lower(), f"unexpected output: {out!r}"


# ---------------------------------------------------------------------------
# Test 3 — discovery API responds
# ---------------------------------------------------------------------------
def test_discovery_api_responds():
    """``GET /api/discovery/status`` should return a JSON body (200)."""
    status, body = _http_get("/api/discovery/status")
    assert status == 200, f"expected 200, got {status}: {body[:200]!r}"
    parsed = json.loads(body)
    assert isinstance(parsed, dict), f"body is not a JSON object: {body[:200]!r}"
    assert "enabled" in parsed, (
        f"discovery status missing 'enabled' key: {parsed!r}"
    )


# ---------------------------------------------------------------------------
# Test 4 — Telegram config section present on FrigateConfig
# ---------------------------------------------------------------------------
def test_telegram_config_section_present():
    """``FrigateConfig`` should declare a ``telegram`` field."""
    out = _exec_python(
        "from frigate.config.config import FrigateConfig; "
        "print('telegram' in FrigateConfig.model_fields)"
    )
    assert out.strip() == "True", f"unexpected output: {out!r}"


# ---------------------------------------------------------------------------
# Test 5 — Persistent identity API endpoint registered
# ---------------------------------------------------------------------------
def test_persistent_identity_api_registered():
    """``GET /api/identities`` should exist (not 404).

    The endpoint returns ``[]`` when the tracker isn't running, 200 when
    it is, or 503 if a dependency is missing. Any of those is fine — the
    only thing this test cares about is that the route is registered
    (i.e. NOT 404).
    """
    status, body = _http_get("/api/identities")
    assert status != 404, (
        f"identity API endpoint not registered: "
        f"GET /api/identities returned 404 ({body[:200]!r})"
    )


# ---------------------------------------------------------------------------
# Test 6 — Cross-camera Re-ID config section present
# ---------------------------------------------------------------------------
def test_cross_camera_reid_config_section_present():
    """``FrigateConfig`` should declare a ``cross_camera_reid`` field."""
    out = _exec_python(
        "from frigate.config.config import FrigateConfig; "
        "print('cross_camera_reid' in FrigateConfig.model_fields)"
    )
    assert out.strip() == "True", f"unexpected output: {out!r}"


# ---------------------------------------------------------------------------
# Test 7 — HTTP PTZ auth_mode enum has vendor values
# ---------------------------------------------------------------------------
def test_http_ptz_auth_mode_enum_has_vendor_values():
    """``OnvifAuthModeEnum`` should include the three vendor HTTP protocols."""
    out = _exec_python(
        "from frigate.config.camera.onvif import OnvifAuthModeEnum; "
        "values = {e.value for e in OnvifAuthModeEnum}; "
        "print('hikvision_http' in values, "
        "'dahua_http' in values, "
        "'reolink_http' in values)"
    )
    assert out.strip() == "True True True", f"unexpected output: {out!r}"


# ---------------------------------------------------------------------------
# Test 8 — PTZ patrol config loadable
# ---------------------------------------------------------------------------
def test_ptz_patrol_config_loadable():
    """``PtzPatrolConfig`` should import cleanly with an ``enabled`` field."""
    out = _exec_python(
        "from frigate.config.camera.onvif import PtzPatrolConfig; "
        "print('enabled' in PtzPatrolConfig.model_fields)"
    )
    assert out.strip() == "True", f"unexpected output: {out!r}"

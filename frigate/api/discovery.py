"""API endpoints for camera auto-discovery.

These endpoints close the gap from the old fork: discovery code previously
existed with unit tests but nothing ever let users actually trigger a scan.

Admin-only protection is inherited automatically from the FastAPI app's
global require_admin_by_default() dependency — none of /discovery/* is in
EXEMPT_PATHS in frigate/api/auth.py, so every route here requires admin.
"""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Discovery"])


class DiscoveryScanRequest(BaseModel):
    """Body for kicking off a discovery scan."""

    subnet: Optional[str] = None


@router.post("/discovery/scan")
async def start_discovery_scan(
    request: Request,
    body: Optional[DiscoveryScanRequest] = None,
) -> dict:
    """Kick off a background discovery scan. Returns the job ID."""
    service = getattr(request.app, "discovery_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="Discovery not enabled")

    subnet = body.subnet if body else None
    job_id = service.start_scan(subnet=subnet)
    return {"job_id": job_id, "status": "pending"}


@router.get("/discovery/results")
async def get_latest_discovery_results(request: Request) -> dict:
    """Fetch the most recent discovery job's results."""
    service = getattr(request.app, "discovery_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="Discovery not enabled")

    job = service.get_latest_job()
    if job is None:
        return {"job": None}
    return {"job": job.to_dict()}


@router.get("/discovery/results/{job_id}")
async def get_discovery_results(request: Request, job_id: str) -> dict:
    """Fetch results for a specific discovery job."""
    service = getattr(request.app, "discovery_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="Discovery not enabled")

    job = service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Discovery job not found")
    return {"job": job.to_dict()}


@router.get("/discovery/status")
async def get_discovery_status(request: Request) -> dict:
    """Return whether discovery is enabled and current config."""
    service = getattr(request.app, "discovery_service", None)
    if service is None:
        return {"enabled": False}

    cfg = service.config
    return {
        "enabled": cfg.enabled,
        "config": {
            "ws_discovery_timeout": cfg.ws_discovery_timeout,
            "port_scan_enabled": cfg.port_scan_enabled,
            "port_scan_timeout": cfg.port_scan_timeout,
            "subnet": cfg.subnet,
        },
    }

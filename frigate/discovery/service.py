"""Discovery service: orchestrates scans and manages job state.

This is the component that was MISSING in the old fork. Discovery code
existed with unit tests but nothing ever instantiated or drove it. This
service is what frigate/app.py's init_discovery() creates and what the
/discovery API routes call into.
"""

import asyncio
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

from .config import DiscoveredCameraCandidate, DiscoveryConfig
from .network_scanner import NetworkCameraScanner

logger = logging.getLogger(__name__)


@dataclass
class DiscoveryJob:
    """State for a single discovery scan job."""

    job_id: str
    status: str = "pending"  # pending | running | complete | error
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    error: Optional[str] = None
    candidates: list[DiscoveredCameraCandidate] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "candidates": [c.model_dump() for c in self.candidates],
        }


class DiscoveryService:
    """Drives discovery scans and caches results as review-and-promote candidates."""

    MAX_JOBS_RETAINED = 16

    def __init__(self, config: DiscoveryConfig) -> None:
        self.config = config
        self._jobs: dict[str, DiscoveryJob] = {}
        self._last_job_id: Optional[str] = None
        self._lock = threading.Lock()

    def start_scan(self, subnet: Optional[str] = None) -> str:
        """Kick off a background discovery scan. Returns the job ID."""
        job_id = uuid.uuid4().hex[:12]
        job = DiscoveryJob(job_id=job_id, status="pending")
        with self._lock:
            self._jobs[job_id] = job
            self._last_job_id = job_id
            self._prune_old_jobs()

        thread = threading.Thread(
            target=self._run_scan,
            args=(job_id, subnet),
            name=f"discovery-{job_id}",
            daemon=True,
        )
        thread.start()
        return job_id

    def get_job(self, job_id: str) -> Optional[DiscoveryJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def get_latest_job(self) -> Optional[DiscoveryJob]:
        with self._lock:
            if self._last_job_id is None:
                return None
            return self._jobs.get(self._last_job_id)

    def _prune_old_jobs(self) -> None:
        if len(self._jobs) <= self.MAX_JOBS_RETAINED:
            return
        # Drop oldest finished jobs first.
        ordered = sorted(
            self._jobs.items(),
            key=lambda kv: (kv[1].finished_at or kv[1].started_at),
        )
        for jid, _ in ordered[: len(self._jobs) - self.MAX_JOBS_RETAINED]:
            self._jobs.pop(jid, None)

    def _run_scan(self, job_id: str, subnet: Optional[str]) -> None:
        job = self._jobs[job_id]
        job.status = "running"
        try:
            candidates = asyncio.run(self._scan_async(subnet))
            with self._lock:
                job.candidates = candidates
                job.status = "complete"
                job.finished_at = time.time()
            logger.info(
                f"Discovery job {job_id} complete: {len(candidates)} candidate(s)"
            )
        except Exception as e:
            logger.exception(f"Discovery job {job_id} failed")
            with self._lock:
                job.status = "error"
                job.error = str(e)
                job.finished_at = time.time()

    async def _scan_async(
        self, subnet: Optional[str]
    ) -> list[DiscoveredCameraCandidate]:
        scanner = NetworkCameraScanner()
        effective_subnet = subnet or self.config.subnet
        if self.config.port_scan_enabled and effective_subnet is None:
            effective_subnet = NetworkCameraScanner.get_local_subnet()

        devices = await scanner.discover_all(
            timeout=self.config.ws_discovery_timeout,
            scan_ports=self.config.port_scan_enabled,
            subnet=effective_subnet,
        )
        return [DiscoveredCameraCandidate.from_discovered_device(d) for d in devices]

"""API endpoints for persistent identity management."""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Identity"])


class IdentityUpdateRequest(BaseModel):
    """Request body for updating an identity."""

    display_name: Optional[str] = None
    is_known: Optional[bool] = None


class IdentityMergeRequest(BaseModel):
    """Request body for merging identities."""

    source_id: str
    target_id: str


@router.get("/identities")
async def list_identities(
    request: Request,
    label: Optional[str] = None,
    is_known: Optional[bool] = None,
    limit: int = 100,
) -> list[dict]:
    """
    List all persistent identities.

    Query parameters:
    - label: Filter by object label (e.g., "person")
    - is_known: Filter by known status (true = user-confirmed identities)
    - limit: Maximum number of results (default 100)
    """
    tracker = request.app.persistent_identity_tracker
    if not tracker:
        return []

    return tracker.list_identities(label=label, is_known=is_known, limit=limit)


@router.get("/identities/{identity_id}")
async def get_identity(request: Request, identity_id: str) -> dict:
    """Get details of a specific identity."""
    tracker = request.app.persistent_identity_tracker
    if not tracker:
        raise HTTPException(status_code=503, detail="Identity tracking not enabled")

    identity = tracker.get_identity(identity_id)
    if not identity:
        raise HTTPException(status_code=404, detail="Identity not found")

    return identity


@router.get("/identities/{identity_id}/sightings")
async def get_identity_sightings(
    request: Request,
    identity_id: str,
    limit: int = 50,
) -> list[dict]:
    """Get sighting history for an identity."""
    tracker = request.app.persistent_identity_tracker
    if not tracker:
        raise HTTPException(status_code=503, detail="Identity tracking not enabled")

    return tracker.get_identity_sightings(identity_id, limit=limit)


@router.put("/identities/{identity_id}")
async def update_identity(
    request: Request,
    identity_id: str,
    body: IdentityUpdateRequest,
) -> dict:
    """Update an identity's display name or known status."""
    tracker = request.app.persistent_identity_tracker
    if not tracker:
        raise HTTPException(status_code=503, detail="Identity tracking not enabled")

    identity = tracker.get_identity(identity_id)
    if not identity:
        raise HTTPException(status_code=404, detail="Identity not found")

    if body.display_name is not None:
        success = tracker.set_display_name(identity_id, body.display_name)
        if not success:
            raise HTTPException(status_code=500, detail="Failed to update display name")

    # Refresh and return updated identity
    return tracker.get_identity(identity_id)


@router.post("/identities/merge")
async def merge_identities(request: Request, body: IdentityMergeRequest) -> dict:
    """
    Merge two identities into one.

    All sightings from source_id will be moved to target_id.
    The source identity will be marked as merged and hidden from listings.
    """
    tracker = request.app.persistent_identity_tracker
    if not tracker:
        raise HTTPException(status_code=503, detail="Identity tracking not enabled")

    success = tracker.merge_identities(body.source_id, body.target_id)
    if not success:
        raise HTTPException(status_code=400, detail="Failed to merge identities")

    return {
        "success": True,
        "merged_identity": tracker.get_identity(body.target_id),
    }


@router.delete("/identities/{identity_id}")
async def delete_identity(request: Request, identity_id: str) -> dict:
    """Delete an identity and all its sightings."""
    tracker = request.app.persistent_identity_tracker
    if not tracker:
        raise HTTPException(status_code=503, detail="Identity tracking not enabled")

    success = tracker.delete_identity(identity_id)
    if not success:
        raise HTTPException(status_code=404, detail="Identity not found")

    return {"success": True}


@router.get("/identities/status")
async def get_identity_status(request: Request) -> dict:
    """Get status of the persistent identity tracking system."""
    config = request.app.frigate_config.persistent_identity
    tracker = request.app.persistent_identity_tracker

    from frigate.models import PersistentIdentity, IdentitySighting

    # Get counts
    try:
        total_identities = (
            PersistentIdentity.select()
            .where(PersistentIdentity.merged_into.is_null())
            .count()
        )
        known_identities = (
            PersistentIdentity.select()
            .where(
                PersistentIdentity.merged_into.is_null(),
                PersistentIdentity.is_known == True,
            )
            .count()
        )
        total_sightings = IdentitySighting.select().count()
    except Exception:
        total_identities = 0
        known_identities = 0
        total_sightings = 0

    return {
        "enabled": config.enabled,
        "config": {
            "similarity_threshold": config.similarity_threshold,
            "min_sightings_to_confirm": config.min_sightings_to_confirm,
            "labels": config.labels,
            "merge_threshold": config.merge_threshold,
            "retention_days": config.retention_days,
            "max_identities": config.max_identities,
        },
        "stats": {
            "total_identities": total_identities,
            "known_identities": known_identities,
            "unknown_identities": total_identities - known_identities,
            "total_sightings": total_sightings,
        },
    }


@router.get("/events/{event_id}/identity")
async def get_event_identity(request: Request, event_id: str) -> dict:
    """Get the persistent identity associated with an event."""
    from frigate.models import Event

    try:
        event = Event.get(Event.id == event_id)
    except Exception:
        raise HTTPException(status_code=404, detail="Event not found")

    data = event.data or {}
    identity_id = data.get("persistent_identity_id")

    if not identity_id:
        return {"identity": None}

    tracker = request.app.persistent_identity_tracker
    if tracker:
        identity = tracker.get_identity(identity_id)
        return {"identity": identity}

    return {"identity": {"id": identity_id}}

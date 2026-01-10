"""Telegram cloud storage APIs."""

import datetime
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from frigate.api.auth import require_role
from frigate.api.defs.tags import Tags
from frigate.models import Event, TelegramCache, TelegramSync

logger = logging.getLogger(__name__)

router = APIRouter(tags=[Tags.telegram])


class BackfillRequest(BaseModel):
    """Request body for backfill endpoint."""

    start_date: str  # ISO format: YYYY-MM-DD
    end_date: str  # ISO format: YYYY-MM-DD
    cameras: Optional[list[str]] = None
    labels: Optional[list[str]] = None


class TriggerSyncRequest(BaseModel):
    """Request body for manual sync trigger."""

    event_ids: list[str]


@router.get(
    "/telegram/status",
    summary="Get Telegram sync status",
    description="""Returns the current status of Telegram integration including:
    - Whether it's enabled
    - Upload queue depth
    - Upload statistics (completed, failed)
    - Cache statistics (size, hit rate)""",
)
def telegram_status(request: Request):
    """Get Telegram integration status and statistics."""
    config = request.app.frigate_config.telegram

    if not config.enabled:
        return JSONResponse(
            content={
                "enabled": False,
                "message": "Telegram integration is not enabled",
            }
        )

    # Get uploader stats if available
    uploader_stats = {}
    if hasattr(request.app, "telegram_uploader") and request.app.telegram_uploader:
        uploader_stats = request.app.telegram_uploader.get_stats()

    # Get cache stats if available
    cache_stats = {}
    if hasattr(request.app, "telegram_cache") and request.app.telegram_cache:
        cache_stats = request.app.telegram_cache.get_stats()

    # Count synced items
    total_synced = TelegramSync.select().count()
    synced_by_type = {}
    for media_type in ["clip", "snapshot", "thumbnail"]:
        synced_by_type[media_type] = (
            TelegramSync.select().where(TelegramSync.media_type == media_type).count()
        )

    return JSONResponse(
        content={
            "enabled": True,
            "config": {
                "api_server": config.api_server,
                "upload_clips": config.upload_clips,
                "upload_snapshots": config.upload_snapshots,
                "upload_thumbnails": config.upload_thumbnails,
                "delete_local_after_upload": config.delete_local_after_upload,
            },
            "uploader": uploader_stats,
            "cache": cache_stats,
            "sync": {
                "total": total_synced,
                "by_type": synced_by_type,
            },
        }
    )


@router.post(
    "/telegram/sync/{event_id}",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Trigger sync for specific event",
    description="""Manually trigger upload for a specific event to Telegram.
    Bypasses normal filters (cameras, labels, min_score).""",
)
def trigger_sync(request: Request, event_id: str):
    """Manually trigger upload for a specific event."""
    config = request.app.frigate_config.telegram

    if not config.enabled:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Telegram integration is not enabled"},
        )

    # Check if event exists
    event = Event.get_or_none(Event.id == event_id)
    if not event:
        return JSONResponse(
            status_code=404,
            content={"success": False, "message": f"Event {event_id} not found"},
        )

    # Trigger upload
    if hasattr(request.app, "telegram_uploader") and request.app.telegram_uploader:
        success = request.app.telegram_uploader.trigger_upload(event_id)
        if success:
            return JSONResponse(
                content={"success": True, "message": f"Event {event_id} queued for upload"}
            )
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": "Failed to queue event for upload"},
        )

    return JSONResponse(
        status_code=503,
        content={"success": False, "message": "Telegram uploader not available"},
    )


@router.post(
    "/telegram/sync/batch",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Trigger sync for multiple events",
    description="Manually trigger upload for multiple events to Telegram.",
)
def trigger_sync_batch(request: Request, body: TriggerSyncRequest):
    """Manually trigger upload for multiple events."""
    config = request.app.frigate_config.telegram

    if not config.enabled:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Telegram integration is not enabled"},
        )

    if not hasattr(request.app, "telegram_uploader") or not request.app.telegram_uploader:
        return JSONResponse(
            status_code=503,
            content={"success": False, "message": "Telegram uploader not available"},
        )

    results = {"queued": [], "not_found": [], "failed": []}

    for event_id in body.event_ids:
        event = Event.get_or_none(Event.id == event_id)
        if not event:
            results["not_found"].append(event_id)
            continue

        success = request.app.telegram_uploader.trigger_upload(event_id)
        if success:
            results["queued"].append(event_id)
        else:
            results["failed"].append(event_id)

    return JSONResponse(content={"success": True, "results": results})


@router.get(
    "/telegram/sync/{event_id}",
    summary="Get sync status for specific event",
    description="Returns Telegram sync information for a specific event.",
)
def get_sync_status(request: Request, event_id: str):
    """Get Telegram sync status for a specific event."""
    synced = TelegramSync.select().where(TelegramSync.id == event_id)

    if not synced:
        return JSONResponse(
            content={
                "event_id": event_id,
                "synced": False,
                "media": [],
            }
        )

    media = []
    for s in synced:
        media.append(
            {
                "type": s.media_type,
                "message_id": s.telegram_message_id,
                "file_id": s.telegram_file_id,
                "uploaded_at": s.uploaded_at.isoformat(),
                "file_size": s.file_size,
            }
        )

    return JSONResponse(
        content={
            "event_id": event_id,
            "synced": True,
            "media": media,
        }
    )


@router.delete(
    "/telegram/sync/{event_id}",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Delete sync record and Telegram message",
    description="""Deletes the sync record and optionally the message from Telegram.
    Does not delete the local media file.""",
)
def delete_sync(
    request: Request,
    event_id: str,
    delete_from_telegram: bool = Query(default=True),
):
    """Delete sync record and optionally the Telegram message."""
    config = request.app.frigate_config.telegram

    if not config.enabled:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Telegram integration is not enabled"},
        )

    synced = TelegramSync.select().where(TelegramSync.id == event_id)

    if not synced:
        return JSONResponse(
            status_code=404,
            content={"success": False, "message": f"No sync record for event {event_id}"},
        )

    deleted_count = 0
    telegram_errors = []

    for s in synced:
        # Optionally delete from Telegram
        if delete_from_telegram:
            if hasattr(request.app, "telegram_client") and request.app.telegram_client:
                success = request.app.telegram_client.delete_message(s.telegram_message_id)
                if not success:
                    telegram_errors.append(s.telegram_message_id)

        # Invalidate cache
        if hasattr(request.app, "telegram_cache") and request.app.telegram_cache:
            request.app.telegram_cache.invalidate(s.telegram_file_id)

        # Delete sync record
        s.delete_instance()
        deleted_count += 1

    return JSONResponse(
        content={
            "success": True,
            "deleted_count": deleted_count,
            "telegram_errors": telegram_errors,
        }
    )


@router.get(
    "/telegram/media/{event_id}/{media_type}",
    summary="Get media from Telegram",
    description="""Retrieves media for an event from Telegram (via local cache).
    Returns the cached file or downloads from Telegram if not cached.""",
)
def get_telegram_media(request: Request, event_id: str, media_type: str):
    """Stream media from Telegram via local cache."""
    config = request.app.frigate_config.telegram

    if not config.enabled:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Telegram integration is not enabled"},
        )

    # Validate media type
    if media_type not in ["clip", "snapshot", "thumbnail"]:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": f"Invalid media type: {media_type}"},
        )

    # Get sync record
    sync = TelegramSync.get_or_none(
        (TelegramSync.id == event_id) & (TelegramSync.media_type == media_type)
    )

    if not sync:
        return JSONResponse(
            status_code=404,
            content={"success": False, "message": f"No {media_type} synced for event {event_id}"},
        )

    # Get from cache
    if not hasattr(request.app, "telegram_cache") or not request.app.telegram_cache:
        return JSONResponse(
            status_code=503,
            content={"success": False, "message": "Telegram cache not available"},
        )

    local_path = request.app.telegram_cache.get_media(
        sync.telegram_file_id, event_id, media_type
    )

    if not local_path:
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": "Failed to retrieve media from Telegram"},
        )

    # Determine content type
    content_types = {
        "clip": "video/mp4",
        "snapshot": "image/jpeg",
        "thumbnail": "image/webp",
    }

    def file_iterator():
        with open(local_path, "rb") as f:
            while chunk := f.read(8192):
                yield chunk

    return StreamingResponse(
        file_iterator(),
        media_type=content_types.get(media_type, "application/octet-stream"),
    )


@router.post(
    "/telegram/backfill",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Backfill historical events to Telegram",
    description="""Upload historical events to Telegram that weren't previously synced.
    Useful for syncing existing events after enabling Telegram integration.""",
)
def backfill_uploads(request: Request, body: BackfillRequest):
    """Backfill historical events to Telegram."""
    config = request.app.frigate_config.telegram

    if not config.enabled:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Telegram integration is not enabled"},
        )

    if not hasattr(request.app, "telegram_uploader") or not request.app.telegram_uploader:
        return JSONResponse(
            status_code=503,
            content={"success": False, "message": "Telegram uploader not available"},
        )

    try:
        start_date = datetime.datetime.strptime(body.start_date, "%Y-%m-%d")
        end_date = datetime.datetime.strptime(body.end_date, "%Y-%m-%d") + datetime.timedelta(
            days=1
        )
    except ValueError:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Invalid date format. Use YYYY-MM-DD"},
        )

    # Build query for events in date range
    query = Event.select().where(
        (Event.start_time >= start_date) & (Event.start_time < end_date)
    )

    if body.cameras:
        query = query.where(Event.camera.in_(body.cameras))

    if body.labels:
        query = query.where(Event.label.in_(body.labels))

    # Get events not already synced
    synced_ids = set(
        s.id for s in TelegramSync.select(TelegramSync.id).distinct()
    )

    queued = 0
    for event in query:
        if event.id in synced_ids:
            continue

        if request.app.telegram_uploader.trigger_upload(event.id):
            queued += 1

    return JSONResponse(
        content={
            "success": True,
            "message": f"Queued {queued} events for upload",
            "queued": queued,
        }
    )


@router.post(
    "/telegram/cache/cleanup",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Clean up Telegram cache",
    description="Manually trigger cache cleanup based on age and size limits.",
)
def cleanup_cache(request: Request):
    """Manually trigger cache cleanup."""
    if not hasattr(request.app, "telegram_cache") or not request.app.telegram_cache:
        return JSONResponse(
            status_code=503,
            content={"success": False, "message": "Telegram cache not available"},
        )

    stats = request.app.telegram_cache.cleanup_cache()

    return JSONResponse(content={"success": True, "cleanup": stats})


@router.delete(
    "/telegram/cache",
    dependencies=[Depends(require_role(["admin"]))],
    summary="Clear entire Telegram cache",
    description="Delete all cached Telegram files. Does not affect synced files on Telegram.",
)
def clear_cache(request: Request):
    """Clear the entire Telegram cache."""
    if not hasattr(request.app, "telegram_cache") or not request.app.telegram_cache:
        return JSONResponse(
            status_code=503,
            content={"success": False, "message": "Telegram cache not available"},
        )

    count = request.app.telegram_cache.clear_cache()

    return JSONResponse(
        content={"success": True, "message": f"Cleared {count} cached files"}
    )


@router.post(
    "/telegram/prefetch",
    summary="Prefetch media for timeline playback",
    description="""Prefetch Telegram media around a timestamp for smooth timeline playback.
    Downloads nearby media to local cache before it's needed.""",
)
def prefetch_media(
    request: Request,
    camera: str,
    timestamp: float,
    duration: float = Query(default=300, description="Seconds before/after to prefetch"),
):
    """Prefetch media for timeline playback."""
    config = request.app.frigate_config.telegram

    if not config.enabled:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Telegram integration is not enabled"},
        )

    if not hasattr(request.app, "telegram_cache") or not request.app.telegram_cache:
        return JSONResponse(
            status_code=503,
            content={"success": False, "message": "Telegram cache not available"},
        )

    count = request.app.telegram_cache.prefetch_for_playback(camera, timestamp, duration)

    return JSONResponse(
        content={
            "success": True,
            "message": f"Prefetched {count} files",
            "prefetched": count,
        }
    )

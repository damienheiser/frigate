"""Background worker for uploading media to Telegram."""

import datetime
import logging
import os
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from multiprocessing.synchronize import Event as MpEvent
from pathlib import Path
from typing import Optional

from frigate.comms.events_updater import EventEndSubscriber
from frigate.config import FrigateConfig
from frigate.const import CLIPS_DIR
from frigate.events.types import EventStateEnum, EventTypeEnum
from frigate.models import Event, TelegramSync

from .telegram import TelegramClient

logger = logging.getLogger(__name__)


@dataclass
class UploadTask:
    """Task for uploading media to Telegram."""

    event_id: str
    camera: str
    label: str
    score: float
    timestamp: datetime.datetime
    zones: list[str]
    sub_label: Optional[str]
    media_type: str  # "clip", "snapshot", "thumbnail"
    file_path: str
    attributes: Optional[dict] = None


class TelegramUploadWorker(threading.Thread):
    """Background worker that uploads event media to Telegram.

    Subscribes to event completion notifications and uploads clips/snapshots
    based on configured filters. Uses a thread pool for concurrent uploads.
    """

    def __init__(
        self,
        config: FrigateConfig,
        stop_event: MpEvent,
    ) -> None:
        """Initialize the upload worker.

        Args:
            config: Frigate configuration
            stop_event: Event to signal shutdown
        """
        super().__init__(name="telegram_uploader")
        self.config = config
        self.telegram_config = config.telegram
        self.stop_event = stop_event

        # Initialize Telegram client
        self.client = TelegramClient(self.telegram_config)

        # Event subscriber for completed events
        self.event_subscriber = EventEndSubscriber()

        # Upload queue and thread pool
        self.upload_queue: queue.Queue[UploadTask] = queue.Queue()
        self.executor: Optional[ThreadPoolExecutor] = None

        # Statistics
        self.uploads_completed = 0
        self.uploads_failed = 0

    def run(self) -> None:
        """Main worker loop."""
        if not self.telegram_config.enabled:
            logger.info("Telegram integration disabled")
            return

        if not self.telegram_config.bot_token or not self.telegram_config.chat_id:
            logger.error("Telegram bot_token and chat_id are required")
            return

        # Test connectivity
        bot_info = self.client.get_me()
        if not bot_info:
            logger.error("Failed to connect to Telegram. Check bot_token and api_server.")
            return

        logger.info(f"Telegram uploader started. Bot: @{bot_info.get('username', 'unknown')}")

        # Start upload workers
        self.executor = ThreadPoolExecutor(
            max_workers=self.telegram_config.concurrent_uploads,
            thread_name_prefix="telegram_upload",
        )

        # Start queue processor thread
        queue_thread = threading.Thread(target=self._process_upload_queue, daemon=True)
        queue_thread.start()

        # Main event loop
        while not self.stop_event.is_set():
            update = self.event_subscriber.check_for_update(timeout=1)

            if update is None:
                continue

            try:
                source_type, event_state, camera, event_data = update

                # Only process ended/finalized events
                if event_state != EventStateEnum.end:
                    continue

                # Only process tracked objects (not audio events)
                if source_type != EventTypeEnum.tracked_object:
                    continue

                self._queue_event_uploads(event_data)

            except Exception as e:
                logger.error(f"Error processing event: {e}")

        # Cleanup
        logger.info("Telegram uploader shutting down...")
        if self.executor:
            self.executor.shutdown(wait=True)
        self.client.close()

    def _should_upload_event(self, event_data: dict) -> bool:
        """Check if event should be uploaded based on filters.

        Args:
            event_data: Event data dictionary

        Returns:
            True if event should be uploaded
        """
        # Check camera filter
        if self.telegram_config.cameras:
            if event_data.get("camera") not in self.telegram_config.cameras:
                return False

        # Check label filter
        if self.telegram_config.labels:
            if event_data.get("label") not in self.telegram_config.labels:
                return False

        # Check zone filter
        if self.telegram_config.zones:
            event_zones = event_data.get("entered_zones", [])
            if not any(z in self.telegram_config.zones for z in event_zones):
                return False

        # Check minimum score
        if event_data.get("top_score", 0) < self.telegram_config.min_score:
            return False

        return True

    def _queue_event_uploads(self, event_data: dict) -> None:
        """Queue upload tasks for an event.

        Args:
            event_data: Event data dictionary
        """
        if not self._should_upload_event(event_data):
            return

        event_id = event_data.get("id")
        camera = event_data.get("camera")
        label = event_data.get("label")
        score = event_data.get("top_score", 0)
        timestamp = datetime.datetime.fromtimestamp(event_data.get("start_time", 0))
        zones = event_data.get("entered_zones", [])
        sub_label = event_data.get("sub_label")
        attributes = event_data.get("attributes")

        # Check if already uploaded
        existing = TelegramSync.select().where(TelegramSync.id == event_id)
        uploaded_types = {s.media_type for s in existing}

        # Queue snapshot upload
        if self.telegram_config.upload_snapshots and "snapshot" not in uploaded_types:
            snapshot_path = os.path.join(CLIPS_DIR, f"{camera}-{event_id}.jpg")
            if os.path.exists(snapshot_path):
                self.upload_queue.put(
                    UploadTask(
                        event_id=event_id,
                        camera=camera,
                        label=label,
                        score=score,
                        timestamp=timestamp,
                        zones=zones,
                        sub_label=sub_label,
                        media_type="snapshot",
                        file_path=snapshot_path,
                        attributes=attributes,
                    )
                )

        # Queue clip upload
        if self.telegram_config.upload_clips and "clip" not in uploaded_types:
            # Clips are generated on-demand, we need to check the event
            try:
                db_event = Event.get_or_none(Event.id == event_id)
                if db_event and db_event.has_clip:
                    # The clip path is constructed from the event
                    clip_path = os.path.join(CLIPS_DIR, f"{camera}-{event_id}.mp4")
                    if os.path.exists(clip_path):
                        self.upload_queue.put(
                            UploadTask(
                                event_id=event_id,
                                camera=camera,
                                label=label,
                                score=score,
                                timestamp=timestamp,
                                zones=zones,
                                sub_label=sub_label,
                                media_type="clip",
                                file_path=clip_path,
                                attributes=attributes,
                            )
                        )
            except Exception as e:
                logger.error(f"Error checking clip for event {event_id}: {e}")

        # Queue thumbnail upload
        if self.telegram_config.upload_thumbnails and "thumbnail" not in uploaded_types:
            thumb_path = os.path.join(CLIPS_DIR, "thumbs", camera, f"{event_id}.webp")
            if os.path.exists(thumb_path):
                self.upload_queue.put(
                    UploadTask(
                        event_id=event_id,
                        camera=camera,
                        label=label,
                        score=score,
                        timestamp=timestamp,
                        zones=zones,
                        sub_label=sub_label,
                        media_type="thumbnail",
                        file_path=thumb_path,
                        attributes=attributes,
                    )
                )

    def _process_upload_queue(self) -> None:
        """Process upload tasks from the queue."""
        while not self.stop_event.is_set():
            try:
                task = self.upload_queue.get(timeout=1)
                if self.executor:
                    self.executor.submit(self._upload_task, task)
            except queue.Empty:
                continue
            except Exception as e:
                logger.error(f"Error processing upload queue: {e}")

    def _upload_task(self, task: UploadTask) -> None:
        """Upload a single media file to Telegram.

        Args:
            task: Upload task with file info
        """
        try:
            # Generate caption
            caption = TelegramClient.format_caption(
                camera=task.camera,
                label=task.label,
                score=task.score,
                timestamp=task.timestamp,
                zones=task.zones if task.zones else None,
                sub_label=task.sub_label,
                attributes=task.attributes,
            )

            # Upload based on media type
            if task.media_type == "snapshot":
                with open(task.file_path, "rb") as f:
                    response = self.client.send_photo(
                        photo=f.read(),
                        caption=caption,
                        filename=f"{task.camera}-{task.event_id}.jpg",
                    )
            elif task.media_type == "clip":
                # Try to get thumbnail for video
                thumb_path = os.path.join(
                    CLIPS_DIR, "thumbs", task.camera, f"{task.event_id}.webp"
                )
                thumbnail = None
                if os.path.exists(thumb_path):
                    with open(thumb_path, "rb") as f:
                        thumbnail = f.read()

                response = self.client.send_video(
                    video_path=task.file_path,
                    caption=caption,
                    thumbnail=thumbnail,
                )
            elif task.media_type == "thumbnail":
                with open(task.file_path, "rb") as f:
                    response = self.client.send_photo(
                        photo=f.read(),
                        caption=f"[Thumbnail] {caption}",
                        filename=f"{task.camera}-{task.event_id}-thumb.webp",
                    )
            else:
                logger.error(f"Unknown media type: {task.media_type}")
                return

            if response.success:
                # Store sync record
                file_size = Path(task.file_path).stat().st_size
                TelegramSync.create(
                    id=task.event_id,
                    media_type=task.media_type,
                    telegram_message_id=response.message_id,
                    telegram_file_id=response.file_id,
                    uploaded_at=datetime.datetime.now(),
                    file_size=file_size,
                    camera=task.camera,
                )

                self.uploads_completed += 1
                logger.debug(
                    f"Uploaded {task.media_type} for event {task.event_id} "
                    f"(message_id: {response.message_id})"
                )

                # Optionally delete local file after upload
                if self.telegram_config.delete_local_after_upload:
                    try:
                        os.remove(task.file_path)
                        logger.debug(f"Deleted local file: {task.file_path}")
                    except OSError as e:
                        logger.warning(f"Failed to delete local file: {e}")
            else:
                self.uploads_failed += 1
                logger.error(
                    f"Failed to upload {task.media_type} for event {task.event_id}: "
                    f"{response.error}"
                )

        except Exception as e:
            self.uploads_failed += 1
            logger.error(f"Error uploading {task.media_type} for {task.event_id}: {e}")

    def get_stats(self) -> dict:
        """Get upload statistics.

        Returns:
            Dictionary with upload stats
        """
        return {
            "enabled": self.telegram_config.enabled,
            "queue_size": self.upload_queue.qsize(),
            "uploads_completed": self.uploads_completed,
            "uploads_failed": self.uploads_failed,
        }

    def trigger_upload(self, event_id: str) -> bool:
        """Manually trigger upload for a specific event.

        Args:
            event_id: Event ID to upload

        Returns:
            True if event was queued for upload
        """
        try:
            event = Event.get_or_none(Event.id == event_id)
            if not event:
                logger.warning(f"Event {event_id} not found")
                return False

            # Convert to dict format expected by _queue_event_uploads
            event_data = {
                "id": event.id,
                "camera": event.camera,
                "label": event.label,
                "top_score": event.data.get("score", 0) if event.data else 0,
                "start_time": event.start_time.timestamp(),
                "entered_zones": event.zones or [],
                "sub_label": event.sub_label,
                "attributes": event.data.get("attributes") if event.data else None,
            }

            # Force upload regardless of filters
            self._queue_event_uploads_force(event_data)
            return True

        except Exception as e:
            logger.error(f"Error triggering upload for {event_id}: {e}")
            return False

    def _queue_event_uploads_force(self, event_data: dict) -> None:
        """Queue upload tasks for an event without filter checks.

        Args:
            event_data: Event data dictionary
        """
        event_id = event_data.get("id")
        camera = event_data.get("camera")
        label = event_data.get("label")
        score = event_data.get("top_score", 0)
        timestamp = datetime.datetime.fromtimestamp(event_data.get("start_time", 0))
        zones = event_data.get("entered_zones", [])
        sub_label = event_data.get("sub_label")
        attributes = event_data.get("attributes")

        # Queue snapshot
        snapshot_path = os.path.join(CLIPS_DIR, f"{camera}-{event_id}.jpg")
        if os.path.exists(snapshot_path):
            self.upload_queue.put(
                UploadTask(
                    event_id=event_id,
                    camera=camera,
                    label=label,
                    score=score,
                    timestamp=timestamp,
                    zones=zones,
                    sub_label=sub_label,
                    media_type="snapshot",
                    file_path=snapshot_path,
                    attributes=attributes,
                )
            )

        # Queue clip
        clip_path = os.path.join(CLIPS_DIR, f"{camera}-{event_id}.mp4")
        if os.path.exists(clip_path):
            self.upload_queue.put(
                UploadTask(
                    event_id=event_id,
                    camera=camera,
                    label=label,
                    score=score,
                    timestamp=timestamp,
                    zones=zones,
                    sub_label=sub_label,
                    media_type="clip",
                    file_path=clip_path,
                    attributes=attributes,
                )
            )

    def stop(self) -> None:
        """Signal the worker to stop.

        The worker will finish processing pending uploads before stopping.
        Call join() after stop() to wait for the thread to finish.
        """
        # The stop_event is shared with the main app and will be set by it
        # This method provides an explicit stop interface for clarity
        if self.executor:
            self.executor.shutdown(wait=False)
        self.event_subscriber.stop()

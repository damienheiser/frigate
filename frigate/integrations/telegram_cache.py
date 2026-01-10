"""Local cache manager for Telegram media files."""

import datetime
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Optional

from frigate.config.telegram import TelegramConfig
from frigate.models import Event, TelegramCache, TelegramSync

from .telegram import TelegramClient

logger = logging.getLogger(__name__)


class TelegramCacheManager:
    """Manages local cache for Telegram media with LRU eviction and prefetch.

    The cache stores downloaded Telegram files locally for fast retrieval.
    It implements LRU (Least Recently Used) eviction based on:
    - cache_days: Maximum age of cached files
    - cache_size_gb: Maximum total cache size

    Prefetching downloads nearby media when viewing timeline for smooth playback.
    """

    CACHE_DIR = "/media/frigate/telegram_cache"

    def __init__(self, config: TelegramConfig, client: TelegramClient) -> None:
        """Initialize cache manager.

        Args:
            config: Telegram configuration
            client: Telegram client for downloading files
        """
        self.config = config
        self.client = client
        self._lock = threading.Lock()

        # Ensure cache directory exists
        os.makedirs(self.CACHE_DIR, exist_ok=True)

        # Statistics
        self.cache_hits = 0
        self.cache_misses = 0

    def get_media(self, file_id: str, event_id: str, media_type: str) -> Optional[str]:
        """Get local path for media, downloading if not cached.

        Args:
            file_id: Telegram file identifier
            event_id: Event ID for file naming
            media_type: Type of media (clip, snapshot, thumbnail)

        Returns:
            Local file path or None if download fails
        """
        with self._lock:
            # Check cache first
            cache_entry = TelegramCache.get_or_none(
                TelegramCache.telegram_file_id == file_id
            )

            if cache_entry and os.path.exists(cache_entry.local_path):
                # Update last accessed time
                cache_entry.last_accessed = datetime.datetime.now()
                cache_entry.save()
                self.cache_hits += 1
                return cache_entry.local_path

            self.cache_misses += 1

        # Download from Telegram
        file_bytes = self.client.get_file(file_id)
        if not file_bytes:
            logger.error(f"Failed to download file {file_id} from Telegram")
            return None

        # Determine file extension
        ext = self._get_extension(media_type)
        local_path = os.path.join(self.CACHE_DIR, f"{event_id}_{media_type}{ext}")

        try:
            # Write to cache
            with open(local_path, "wb") as f:
                f.write(file_bytes)

            # Create or update cache entry
            with self._lock:
                TelegramCache.replace(
                    telegram_file_id=file_id,
                    local_path=local_path,
                    last_accessed=datetime.datetime.now(),
                    file_size=len(file_bytes),
                    prefetched=False,
                ).execute()

            logger.debug(f"Cached {media_type} for event {event_id}: {local_path}")
            return local_path

        except OSError as e:
            logger.error(f"Failed to write cache file {local_path}: {e}")
            return None

    def prefetch_for_playback(
        self, camera: str, start_time: float, duration: float = 300
    ) -> int:
        """Prefetch media around a timestamp for timeline playback.

        Downloads media for events near the requested time to enable
        smooth playback without loading delays.

        Args:
            camera: Camera name
            start_time: Unix timestamp of playback start
            duration: Seconds before and after to prefetch (default 5 minutes)

        Returns:
            Number of files queued for prefetch
        """
        if not self.config.prefetch_enabled:
            return 0

        # Find events in the time range
        start_dt = datetime.datetime.fromtimestamp(start_time - duration)
        end_dt = datetime.datetime.fromtimestamp(start_time + duration)

        # Get sync records for events in range
        synced = (
            TelegramSync.select(TelegramSync, Event)
            .join(Event, on=(TelegramSync.id == Event.id))
            .where(
                (Event.camera == camera)
                & (Event.start_time >= start_dt)
                & (Event.start_time <= end_dt)
            )
        )

        prefetch_count = 0
        for sync in synced:
            # Skip if already cached
            cached = TelegramCache.get_or_none(
                TelegramCache.telegram_file_id == sync.telegram_file_id
            )
            if cached and os.path.exists(cached.local_path):
                continue

            # Download and cache (mark as prefetched)
            file_bytes = self.client.get_file(sync.telegram_file_id)
            if file_bytes:
                ext = self._get_extension(sync.media_type)
                local_path = os.path.join(
                    self.CACHE_DIR, f"{sync.id}_{sync.media_type}{ext}"
                )

                try:
                    with open(local_path, "wb") as f:
                        f.write(file_bytes)

                    TelegramCache.replace(
                        telegram_file_id=sync.telegram_file_id,
                        local_path=local_path,
                        last_accessed=datetime.datetime.now(),
                        file_size=len(file_bytes),
                        prefetched=True,
                    ).execute()

                    prefetch_count += 1
                    logger.debug(f"Prefetched {sync.media_type} for event {sync.id}")

                except OSError as e:
                    logger.warning(f"Failed to prefetch {sync.id}: {e}")

        return prefetch_count

    def cleanup_cache(self) -> dict:
        """Clean up cache based on age and size limits.

        Implements LRU eviction:
        1. Delete files older than cache_days
        2. Delete oldest files if size exceeds cache_size_gb

        Returns:
            Dictionary with cleanup statistics
        """
        stats = {
            "deleted_by_age": 0,
            "deleted_by_size": 0,
            "bytes_freed": 0,
        }

        max_age = datetime.datetime.now() - datetime.timedelta(days=self.config.cache_days)
        max_size_bytes = int(self.config.cache_size_gb * 1024 * 1024 * 1024)

        # Phase 1: Delete files older than cache_days
        old_entries = TelegramCache.select().where(
            TelegramCache.last_accessed < max_age
        )

        for entry in old_entries:
            if os.path.exists(entry.local_path):
                try:
                    file_size = os.path.getsize(entry.local_path)
                    os.remove(entry.local_path)
                    stats["bytes_freed"] += file_size
                    stats["deleted_by_age"] += 1
                except OSError as e:
                    logger.warning(f"Failed to delete old cache file {entry.local_path}: {e}")

            entry.delete_instance()

        # Phase 2: Delete oldest files if size exceeds limit
        current_size = self._get_cache_size()

        if current_size > max_size_bytes:
            # Get entries sorted by last_accessed (oldest first)
            # Prefetched files that haven't been accessed are deleted first
            entries = (
                TelegramCache.select()
                .order_by(TelegramCache.prefetched.desc(), TelegramCache.last_accessed)
            )

            for entry in entries:
                if current_size <= max_size_bytes:
                    break

                if os.path.exists(entry.local_path):
                    try:
                        file_size = os.path.getsize(entry.local_path)
                        os.remove(entry.local_path)
                        current_size -= file_size
                        stats["bytes_freed"] += file_size
                        stats["deleted_by_size"] += 1
                    except OSError as e:
                        logger.warning(f"Failed to delete cache file {entry.local_path}: {e}")

                entry.delete_instance()

        logger.info(
            f"Cache cleanup: deleted {stats['deleted_by_age']} by age, "
            f"{stats['deleted_by_size']} by size, freed {stats['bytes_freed'] / 1024 / 1024:.1f} MB"
        )

        return stats

    def get_stats(self) -> dict:
        """Get cache statistics.

        Returns:
            Dictionary with cache stats
        """
        cache_size = self._get_cache_size()
        entry_count = TelegramCache.select().count()
        prefetched_count = TelegramCache.select().where(TelegramCache.prefetched == True).count()

        hit_rate = 0
        total_requests = self.cache_hits + self.cache_misses
        if total_requests > 0:
            hit_rate = self.cache_hits / total_requests

        return {
            "cache_size_mb": cache_size / 1024 / 1024,
            "cache_limit_mb": self.config.cache_size_gb * 1024,
            "entry_count": entry_count,
            "prefetched_count": prefetched_count,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "hit_rate": hit_rate,
        }

    def invalidate(self, file_id: str) -> bool:
        """Remove a specific file from cache.

        Args:
            file_id: Telegram file identifier

        Returns:
            True if file was removed
        """
        entry = TelegramCache.get_or_none(TelegramCache.telegram_file_id == file_id)
        if not entry:
            return False

        if os.path.exists(entry.local_path):
            try:
                os.remove(entry.local_path)
            except OSError as e:
                logger.warning(f"Failed to delete cache file: {e}")

        entry.delete_instance()
        return True

    def clear_cache(self) -> int:
        """Clear all cached files.

        Returns:
            Number of files deleted
        """
        count = 0

        # Delete all cache entries
        for entry in TelegramCache.select():
            if os.path.exists(entry.local_path):
                try:
                    os.remove(entry.local_path)
                    count += 1
                except OSError:
                    pass
            entry.delete_instance()

        # Also clean any orphaned files in cache directory
        for file in Path(self.CACHE_DIR).glob("*"):
            if file.is_file():
                try:
                    file.unlink()
                    count += 1
                except OSError:
                    pass

        self.cache_hits = 0
        self.cache_misses = 0

        logger.info(f"Cleared {count} files from Telegram cache")
        return count

    def _get_cache_size(self) -> int:
        """Get total size of cache directory in bytes."""
        total = 0
        for entry in os.scandir(self.CACHE_DIR):
            if entry.is_file():
                total += entry.stat().st_size
        return total

    @staticmethod
    def _get_extension(media_type: str) -> str:
        """Get file extension for media type."""
        extensions = {
            "clip": ".mp4",
            "snapshot": ".jpg",
            "thumbnail": ".webp",
        }
        return extensions.get(media_type, "")

"""Cross-camera re-identification for tracking objects across multiple cameras."""

import logging
import threading
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from peewee import DoesNotExist

from frigate.models import Event

if TYPE_CHECKING:
    from frigate.config import FrigateConfig
    from frigate.db.sqlitevecq import SqliteVecQueueDatabase
    from frigate.embeddings import EmbeddingsContext

logger = logging.getLogger(__name__)


class CrossCameraMatch:
    """Represents a cross-camera match between two events."""

    def __init__(
        self,
        source_event_id: str,
        matched_event_id: str,
        matched_camera: str,
        similarity_score: float,
        time_gap_seconds: float,
        match_type: str = "visual",
    ):
        self.source_event_id = source_event_id
        self.matched_event_id = matched_event_id
        self.matched_camera = matched_camera
        self.similarity_score = similarity_score
        self.time_gap_seconds = time_gap_seconds
        self.match_type = match_type

    def to_dict(self) -> dict:
        return {
            "event_id": self.matched_event_id,
            "camera": self.matched_camera,
            "similarity_score": round(self.similarity_score, 4),
            "time_gap": round(self.time_gap_seconds, 2),
            "match_type": self.match_type,
        }


class CrossCameraReIdMatcher:
    """
    Matches objects across cameras using visual similarity.

    When an event ends, this matcher:
    1. Queries similar events from other cameras using thumbnail embeddings
    2. Filters by label match, time proximity, and similarity threshold
    3. Assigns a cross_camera_id to link related events
    4. Updates Event.data with match information
    """

    def __init__(
        self,
        config: "FrigateConfig",
        db: "SqliteVecQueueDatabase",
        embeddings_context: "EmbeddingsContext",
    ) -> None:
        self.config = config
        self.db = db
        self.embeddings_context = embeddings_context

        # Configuration for matching (from config)
        reid_config = config.cross_camera_reid
        # Convert similarity threshold (0-1) to cosine distance threshold
        # similarity = 1 - distance, so distance = 1 - similarity
        self.similarity_threshold = 1.0 - reid_config.similarity_threshold
        self.max_time_gap = reid_config.max_time_gap
        self.min_labels = set(reid_config.labels)
        self.require_sub_label_match = reid_config.require_sub_label_match

        # Cache of recent cross-camera IDs
        self._cross_camera_id_counter = 0
        self._cross_camera_id_lock = threading.Lock()

        logger.info(
            f"Cross-camera re-ID initialized: threshold={reid_config.similarity_threshold}, "
            f"max_time_gap={self.max_time_gap}s, labels={self.min_labels}"
        )

    def _generate_cross_camera_id(self, label: str) -> str:
        """Generate a unique cross-camera identity ID."""
        with self._cross_camera_id_lock:
            self._cross_camera_id_counter += 1
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            return f"{label}-xc-{timestamp}-{self._cross_camera_id_counter:04d}"

    def _get_event_by_id(self, event_id: str) -> Optional[Event]:
        """Fetch an event from the database."""
        try:
            return Event.get(Event.id == event_id)
        except DoesNotExist:
            return None

    def _find_similar_events(
        self,
        source_event: Event,
        source_camera: str,
    ) -> list[CrossCameraMatch]:
        """
        Find similar events from other cameras using embedding similarity.

        Args:
            source_event: The event to find matches for
            source_camera: The source camera name

        Returns:
            List of CrossCameraMatch objects sorted by similarity
        """
        # Skip if label not suitable for cross-camera tracking
        if source_event.label not in self.min_labels:
            return []

        # Query similar thumbnails using embeddings
        try:
            similar_results = self.embeddings_context.search_thumbnail(source_event)
        except Exception as e:
            logger.warning(f"Error searching thumbnails for {source_event.id}: {e}")
            return []

        if not similar_results:
            return []

        matches = []
        source_end_time = source_event.end_time.timestamp() if source_event.end_time else None

        for event_id, distance in similar_results:
            # Skip self-matches
            if event_id == source_event.id:
                continue

            # Skip if distance exceeds threshold (cosine distance: 0 = identical)
            if distance > self.similarity_threshold:
                continue

            # Fetch the candidate event
            candidate = self._get_event_by_id(event_id)
            if not candidate:
                continue

            # Skip if same camera (we want cross-camera matches)
            if candidate.camera == source_camera:
                continue

            # Skip if label doesn't match
            if candidate.label != source_event.label:
                continue

            # Calculate time gap
            candidate_time = (
                candidate.end_time.timestamp()
                if candidate.end_time
                else candidate.start_time.timestamp()
            )

            if source_end_time:
                time_gap = abs(source_end_time - candidate_time)
            else:
                time_gap = abs(source_event.start_time.timestamp() - candidate_time)

            # Skip if time gap too large
            if time_gap > self.max_time_gap:
                continue

            # Check for sub_label match (face name, license plate)
            match_type = "visual"
            if source_event.sub_label and candidate.sub_label:
                if source_event.sub_label == candidate.sub_label:
                    match_type = "sub_label"
                elif self.require_sub_label_match:
                    # Sub-labels don't match and config requires match, skip
                    continue

            # Convert distance to similarity score (1 - distance for cosine)
            similarity = 1.0 - distance

            matches.append(CrossCameraMatch(
                source_event_id=source_event.id,
                matched_event_id=event_id,
                matched_camera=candidate.camera,
                similarity_score=similarity,
                time_gap_seconds=time_gap,
                match_type=match_type,
            ))

        # Sort by similarity (highest first)
        matches.sort(key=lambda m: m.similarity_score, reverse=True)

        return matches[:5]  # Return top 5 matches

    def _get_existing_cross_camera_id(self, event_id: str) -> Optional[str]:
        """Check if an event already has a cross_camera_id."""
        event = self._get_event_by_id(event_id)
        if event and event.data:
            return event.data.get("cross_camera_id")
        return None

    def _update_event_cross_camera_data(
        self,
        event_id: str,
        cross_camera_id: str,
        matches: list[CrossCameraMatch],
    ) -> None:
        """Update the event's data field with cross-camera information."""
        try:
            event = Event.get(Event.id == event_id)
            data = event.data or {}

            data["cross_camera_id"] = cross_camera_id
            data["cross_camera_matches"] = [m.to_dict() for m in matches]
            data["cross_camera_updated"] = datetime.now().isoformat()

            Event.update(data=data).where(Event.id == event_id).execute()

            logger.debug(
                f"Updated event {event_id} with cross_camera_id={cross_camera_id}, "
                f"{len(matches)} matches"
            )
        except Exception as e:
            logger.warning(f"Failed to update cross-camera data for {event_id}: {e}")

    def process_event_end(
        self,
        event: Event,
        camera: str,
    ) -> Optional[str]:
        """
        Process an event that just ended and find cross-camera matches.

        This is called when we receive an event end notification.
        We search for similar events in other cameras and link them.

        Args:
            event: The event that just ended
            camera: The camera name

        Returns:
            The cross_camera_id if a match was found, None otherwise
        """
        # Skip if event has no thumbnail (can't do visual matching)
        if not event.thumbnail:
            return None

        # Find similar events from other cameras
        matches = self._find_similar_events(event, camera)

        if not matches:
            return None

        # Check if best match already has a cross_camera_id
        best_match = matches[0]
        existing_xc_id = self._get_existing_cross_camera_id(best_match.matched_event_id)

        if existing_xc_id:
            # Use existing cross_camera_id
            cross_camera_id = existing_xc_id
        else:
            # Generate new cross_camera_id
            cross_camera_id = self._generate_cross_camera_id(event.label)

            # Also update the matched event with this ID
            self._update_event_cross_camera_data(
                best_match.matched_event_id,
                cross_camera_id,
                [],  # No additional matches to store for the matched event
            )

        # Update source event with cross_camera_id and matches
        self._update_event_cross_camera_data(event.id, cross_camera_id, matches)

        logger.info(
            f"Cross-camera match: {event.label} in {camera} -> "
            f"{best_match.matched_camera} (similarity={best_match.similarity_score:.2f}, "
            f"gap={best_match.time_gap_seconds:.1f}s, id={cross_camera_id})"
        )

        return cross_camera_id

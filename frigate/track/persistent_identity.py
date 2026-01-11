"""Persistent identity tracking across detection sessions.

This module tracks recurring visitors (primarily people) across time,
linking multiple detection events to the same real-world individual.

The tracker uses thumbnail embeddings to match new detections against
known identities, maintaining a running mean embedding for each identity.
"""

import logging
import struct
import threading
import time
from datetime import datetime
from typing import Optional

import numpy as np
from peewee import DoesNotExist

from frigate.config import FrigateConfig
from frigate.db.sqlitevecq import SqliteVecQueueDatabase
from frigate.embeddings import EmbeddingsContext
from frigate.models import Event, IdentitySighting, PersistentIdentity
from frigate.util.builtin import serialize

logger = logging.getLogger(__name__)


class PersistentIdentityTracker:
    """
    Tracks persistent identities across detection sessions.

    When an event ends, this tracker:
    1. Gets the event's thumbnail embedding
    2. Searches for matching identities based on embedding similarity
    3. Either links the event to an existing identity or creates a new one
    4. Updates identity statistics (sighting count, last_seen, mean embedding)
    """

    def __init__(
        self,
        config: FrigateConfig,
        db: SqliteVecQueueDatabase,
        embeddings_context: EmbeddingsContext,
    ) -> None:
        self.config = config
        self.db = db
        self.embeddings_context = embeddings_context

        # Configuration
        self.enabled = config.persistent_identity.enabled
        self.similarity_threshold = config.persistent_identity.similarity_threshold
        self.min_sightings_to_confirm = config.persistent_identity.min_sightings_to_confirm
        self.labels = set(config.persistent_identity.labels)
        self.merge_threshold = config.persistent_identity.merge_threshold

        # Thread safety
        self._lock = threading.Lock()
        self._identity_counter = 0

        if self.enabled:
            logger.info(
                f"Persistent identity tracker initialized: threshold={self.similarity_threshold}, "
                f"labels={self.labels}, min_sightings={self.min_sightings_to_confirm}"
            )

    def _generate_identity_id(self, label: str) -> str:
        """Generate a unique identity ID."""
        with self._lock:
            self._identity_counter += 1
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            return f"identity-{label}-{timestamp}-{self._identity_counter:04d}"

    def _get_event_embedding(self, event: Event) -> Optional[np.ndarray]:
        """Get the thumbnail embedding for an event."""
        try:
            cursor = self.db.execute_sql(
                """
                SELECT thumbnail_embedding FROM vec_thumbnails WHERE id = ?
                """,
                [event.id],
            )
            row = cursor.fetchone() if cursor else None

            if row and row[0]:
                # Convert blob to numpy array
                embedding_blob = row[0]
                # Embeddings are stored as float32 arrays
                embedding = np.frombuffer(embedding_blob, dtype=np.float32)
                return embedding
            return None
        except Exception as e:
            logger.warning(f"Failed to get embedding for event {event.id}: {e}")
            return None

    def _embedding_to_blob(self, embedding: np.ndarray) -> bytes:
        """Convert numpy embedding to storable blob."""
        return embedding.astype(np.float32).tobytes()

    def _blob_to_embedding(self, blob: bytes) -> np.ndarray:
        """Convert blob back to numpy embedding."""
        return np.frombuffer(blob, dtype=np.float32)

    def _cosine_distance(self, a: np.ndarray, b: np.ndarray) -> float:
        """Calculate cosine distance between two embeddings."""
        norm_a = np.linalg.norm(a)
        norm_b = np.linalg.norm(b)
        if norm_a == 0 or norm_b == 0:
            return 1.0
        similarity = np.dot(a, b) / (norm_a * norm_b)
        return 1.0 - similarity

    def _find_matching_identity(
        self,
        embedding: np.ndarray,
        label: str,
        exclude_merged: bool = True,
    ) -> Optional[tuple[PersistentIdentity, float]]:
        """
        Find a matching identity for the given embedding.

        Args:
            embedding: The query embedding
            label: Object label (must match)
            exclude_merged: Skip identities that have been merged

        Returns:
            Tuple of (identity, distance) or None
        """
        try:
            query = PersistentIdentity.select().where(
                PersistentIdentity.label == label,
                PersistentIdentity.embedding.is_null(False),
            )

            if exclude_merged:
                query = query.where(PersistentIdentity.merged_into.is_null())

            best_match = None
            best_distance = float("inf")

            for identity in query:
                if not identity.embedding:
                    continue

                identity_embedding = self._blob_to_embedding(identity.embedding)
                distance = self._cosine_distance(embedding, identity_embedding)

                if distance < best_distance:
                    best_distance = distance
                    best_match = identity

            # Check if best match meets threshold
            if best_match and best_distance < (1.0 - self.similarity_threshold):
                return best_match, best_distance

            return None
        except Exception as e:
            logger.warning(f"Error finding matching identity: {e}")
            return None

    def _update_identity_embedding(
        self,
        identity: PersistentIdentity,
        new_embedding: np.ndarray,
    ) -> None:
        """
        Update identity's mean embedding with a new observation.

        Uses running mean: new_mean = old_mean + (new_value - old_mean) / n
        """
        if identity.embedding:
            old_embedding = self._blob_to_embedding(identity.embedding)
            n = identity.sighting_count
            # Running mean update
            updated_embedding = old_embedding + (new_embedding - old_embedding) / (n + 1)
        else:
            updated_embedding = new_embedding

        identity.embedding = self._embedding_to_blob(updated_embedding)

    def _create_identity(
        self,
        event: Event,
        embedding: np.ndarray,
    ) -> PersistentIdentity:
        """Create a new persistent identity from an event."""
        identity_id = self._generate_identity_id(event.label)
        now = datetime.now()

        # Build data dictionary
        data = {
            "representative_event_id": event.id,
            "thumbnail_b64": event.thumbnail if event.thumbnail else None,
            "recent_event_ids": [event.id],
            "cameras_seen": [event.camera],
        }

        # Add face name if available
        if event.sub_label:
            data["face_name"] = event.sub_label

        identity = PersistentIdentity.create(
            id=identity_id,
            label=event.label,
            display_name=None,
            created_at=now,
            last_seen=now,
            first_camera=event.camera,
            sighting_count=1,
            confidence=0.5,
            embedding=self._embedding_to_blob(embedding),
            data=data,
            is_known=False,
            merged_into=None,
        )

        logger.debug(f"Created new identity {identity_id} for {event.label}")
        return identity

    def _record_sighting(
        self,
        identity: PersistentIdentity,
        event: Event,
        distance: Optional[float],
    ) -> IdentitySighting:
        """Record a sighting of an identity."""
        now = datetime.now()

        # Calculate match confidence from distance
        if distance is not None:
            confidence = 1.0 - distance
        else:
            confidence = 1.0  # First sighting, perfect match to itself

        sighting = IdentitySighting.create(
            identity=identity,
            event_id=event.id,
            camera=event.camera,
            timestamp=now,
            confidence=confidence,
            embedding_distance=distance,
        )

        return sighting

    def _update_identity_data(
        self,
        identity: PersistentIdentity,
        event: Event,
        embedding: np.ndarray,
        distance: float,
    ) -> None:
        """Update identity with new sighting information."""
        now = datetime.now()

        # Update embedding
        self._update_identity_embedding(identity, embedding)

        # Update sighting count
        identity.sighting_count += 1
        identity.last_seen = now

        # Update confidence based on consistency of matches
        # More sightings with good matches = higher confidence
        match_quality = 1.0 - distance
        old_confidence = identity.confidence
        # Exponential moving average
        identity.confidence = old_confidence * 0.9 + match_quality * 0.1

        # Update data
        data = identity.data or {}

        # Update recent event IDs (keep last 10)
        recent_events = data.get("recent_event_ids", [])
        recent_events.append(event.id)
        data["recent_event_ids"] = recent_events[-10:]

        # Update cameras seen
        cameras_seen = set(data.get("cameras_seen", []))
        cameras_seen.add(event.camera)
        data["cameras_seen"] = list(cameras_seen)

        # Update representative if this is a better match
        if match_quality > 0.9 and event.thumbnail:
            data["representative_event_id"] = event.id
            data["thumbnail_b64"] = event.thumbnail

        # Update face name if recognized
        if event.sub_label and not data.get("face_name"):
            data["face_name"] = event.sub_label
            identity.is_known = True

        identity.data = data
        identity.save()

    def process_event_end(
        self,
        event: Event,
        camera: str,
    ) -> Optional[str]:
        """
        Process an event that just ended and link to persistent identity.

        Args:
            event: The event that just ended
            camera: The camera name

        Returns:
            The identity ID if linked, None otherwise
        """
        if not self.enabled:
            return None

        # Skip if label not configured for tracking
        if event.label not in self.labels:
            return None

        # Skip if no thumbnail
        if not event.thumbnail:
            return None

        # Get embedding for this event
        embedding = self._get_event_embedding(event)
        if embedding is None:
            logger.debug(f"No embedding found for event {event.id}")
            return None

        with self._lock:
            # Search for matching identity
            match_result = self._find_matching_identity(embedding, event.label)

            if match_result:
                identity, distance = match_result

                # Record sighting
                self._record_sighting(identity, event, distance)

                # Update identity with new data
                self._update_identity_data(identity, event, embedding, distance)

                logger.debug(
                    f"Matched event {event.id} to identity {identity.id} "
                    f"(distance={distance:.3f}, sightings={identity.sighting_count})"
                )

                # Update event data with identity link
                self._link_event_to_identity(event, identity)

                return identity.id
            else:
                # Create new identity
                identity = self._create_identity(event, embedding)

                # Record first sighting
                self._record_sighting(identity, event, None)

                # Link event
                self._link_event_to_identity(event, identity)

                logger.info(
                    f"Created new identity {identity.id} for {event.label} "
                    f"in {camera}"
                )

                return identity.id

    def _link_event_to_identity(
        self,
        event: Event,
        identity: PersistentIdentity,
    ) -> None:
        """Update event data with persistent identity link."""
        try:
            data = event.data or {}
            data["persistent_identity_id"] = identity.id
            data["persistent_identity_updated"] = datetime.now().isoformat()

            Event.update(data=data).where(Event.id == event.id).execute()
        except Exception as e:
            logger.warning(f"Failed to link event {event.id} to identity: {e}")

    def merge_identities(
        self,
        source_id: str,
        target_id: str,
    ) -> bool:
        """
        Merge two identities, moving all sightings from source to target.

        Args:
            source_id: The identity to merge (will be marked as merged)
            target_id: The identity to merge into

        Returns:
            True if successful
        """
        try:
            source = PersistentIdentity.get_by_id(source_id)
            target = PersistentIdentity.get_by_id(target_id)

            # Move all sightings
            IdentitySighting.update(identity=target).where(
                IdentitySighting.identity == source
            ).execute()

            # Update target statistics
            target.sighting_count += source.sighting_count
            target.confidence = max(target.confidence, source.confidence)

            # Merge data
            target_data = target.data or {}
            source_data = source.data or {}

            # Merge recent events
            target_events = target_data.get("recent_event_ids", [])
            source_events = source_data.get("recent_event_ids", [])
            target_data["recent_event_ids"] = (target_events + source_events)[-10:]

            # Merge cameras
            target_cameras = set(target_data.get("cameras_seen", []))
            source_cameras = set(source_data.get("cameras_seen", []))
            target_data["cameras_seen"] = list(target_cameras | source_cameras)

            # Keep face name if set
            if source_data.get("face_name") and not target_data.get("face_name"):
                target_data["face_name"] = source_data["face_name"]
                target.is_known = True

            target.data = target_data

            # Recalculate mean embedding
            if source.embedding and target.embedding:
                source_emb = self._blob_to_embedding(source.embedding)
                target_emb = self._blob_to_embedding(target.embedding)
                # Weighted average based on sighting counts
                total = target.sighting_count
                src_weight = source.sighting_count / total
                tgt_weight = (target.sighting_count - source.sighting_count) / total
                merged_emb = target_emb * tgt_weight + source_emb * src_weight
                target.embedding = self._embedding_to_blob(merged_emb)

            target.save()

            # Mark source as merged
            source.merged_into = target_id
            source.save()

            logger.info(f"Merged identity {source_id} into {target_id}")
            return True

        except DoesNotExist:
            logger.error(f"Identity not found for merge: {source_id} or {target_id}")
            return False
        except Exception as e:
            logger.error(f"Failed to merge identities: {e}")
            return False

    def set_display_name(self, identity_id: str, name: str) -> bool:
        """Set a display name for an identity."""
        try:
            identity = PersistentIdentity.get_by_id(identity_id)
            identity.display_name = name
            identity.is_known = True
            identity.save()
            return True
        except DoesNotExist:
            return False

    def get_identity(self, identity_id: str) -> Optional[dict]:
        """Get identity details."""
        try:
            identity = PersistentIdentity.get_by_id(identity_id)
            return {
                "id": identity.id,
                "label": identity.label,
                "display_name": identity.display_name,
                "created_at": identity.created_at.isoformat(),
                "last_seen": identity.last_seen.isoformat(),
                "first_camera": identity.first_camera,
                "sighting_count": identity.sighting_count,
                "confidence": identity.confidence,
                "is_known": identity.is_known,
                "merged_into": identity.merged_into,
                "data": identity.data,
            }
        except DoesNotExist:
            return None

    def get_identity_sightings(
        self,
        identity_id: str,
        limit: int = 50,
    ) -> list[dict]:
        """Get recent sightings for an identity."""
        try:
            sightings = (
                IdentitySighting.select()
                .where(IdentitySighting.identity == identity_id)
                .order_by(IdentitySighting.timestamp.desc())
                .limit(limit)
            )

            return [
                {
                    "event_id": s.event_id,
                    "camera": s.camera,
                    "timestamp": s.timestamp.isoformat(),
                    "confidence": s.confidence,
                    "embedding_distance": s.embedding_distance,
                }
                for s in sightings
            ]
        except Exception as e:
            logger.error(f"Failed to get sightings: {e}")
            return []

    def list_identities(
        self,
        label: Optional[str] = None,
        is_known: Optional[bool] = None,
        limit: int = 100,
    ) -> list[dict]:
        """List identities with optional filtering."""
        query = PersistentIdentity.select().where(
            PersistentIdentity.merged_into.is_null()
        )

        if label:
            query = query.where(PersistentIdentity.label == label)
        if is_known is not None:
            query = query.where(PersistentIdentity.is_known == is_known)

        query = query.order_by(PersistentIdentity.last_seen.desc()).limit(limit)

        return [
            {
                "id": i.id,
                "label": i.label,
                "display_name": i.display_name,
                "last_seen": i.last_seen.isoformat(),
                "sighting_count": i.sighting_count,
                "confidence": i.confidence,
                "is_known": i.is_known,
                "thumbnail": (i.data or {}).get("thumbnail_b64"),
            }
            for i in query
        ]

    def delete_identity(self, identity_id: str) -> bool:
        """Delete an identity and all its sightings."""
        try:
            identity = PersistentIdentity.get_by_id(identity_id)

            # Delete sightings (should cascade, but be explicit)
            IdentitySighting.delete().where(
                IdentitySighting.identity == identity
            ).execute()

            # Delete identity
            identity.delete_instance()

            logger.info(f"Deleted identity {identity_id}")
            return True
        except DoesNotExist:
            return False
        except Exception as e:
            logger.error(f"Failed to delete identity: {e}")
            return False

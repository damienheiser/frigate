"""Track and cluster unknown faces for automatic identity creation."""

import datetime
import logging
import os
import shutil
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from frigate.config import FaceRecognitionConfig
from frigate.const import FACE_DIR

logger = logging.getLogger(__name__)


@dataclass
class UnknownFaceSample:
    """A single unknown face sample with its embedding."""

    embedding: np.ndarray
    image_path: str
    timestamp: float
    score: float
    event_id: str


@dataclass
class UnknownCluster:
    """A cluster of similar unknown faces that may represent one person."""

    cluster_id: str
    samples: list[UnknownFaceSample] = field(default_factory=list)
    mean_embedding: Optional[np.ndarray] = None
    created_at: float = field(default_factory=lambda: datetime.datetime.now().timestamp())
    last_seen: float = field(default_factory=lambda: datetime.datetime.now().timestamp())

    def update_mean_embedding(self) -> None:
        """Recalculate mean embedding from samples."""
        if self.samples:
            embeddings = np.array([s.embedding for s in self.samples])
            self.mean_embedding = np.mean(embeddings, axis=0)


class UnknownFaceTracker:
    """
    Tracks unknown faces and clusters them for automatic identity creation.

    When face recognition returns 'unknown', we store the embedding and check
    if it clusters with existing unknown faces. When a cluster reaches the
    minimum sample threshold with high internal similarity, we auto-create
    a new identity.
    """

    def __init__(self, config: FaceRecognitionConfig) -> None:
        self.config = config
        self.clusters: dict[str, UnknownCluster] = {}
        self._cluster_counter = 0
        self._lock = threading.Lock()
        self._next_identity_number = self._scan_existing_identities()

        logger.info(
            f"UnknownFaceTracker initialized: min_samples={config.auto_add_min_samples}, "
            f"similarity={config.auto_add_similarity}, max_unknowns={config.auto_add_max_unknowns}"
        )

    def _scan_existing_identities(self) -> int:
        """Scan FACE_DIR to find the next available identity number."""
        prefix = self.config.auto_add_name_prefix
        max_num = 0

        if not os.path.exists(FACE_DIR):
            return 1

        for name in os.listdir(FACE_DIR):
            if name.startswith(f"{prefix}_"):
                try:
                    num = int(name.split("_")[-1])
                    max_num = max(max_num, num)
                except (ValueError, IndexError):
                    continue

        return max_num + 1

    def _cosine_similarity(self, emb1: np.ndarray, emb2: np.ndarray) -> float:
        """Calculate cosine similarity between two embeddings."""
        dot_product = np.dot(emb1, emb2)
        norm1 = np.linalg.norm(emb1)
        norm2 = np.linalg.norm(emb2)
        if norm1 == 0 or norm2 == 0:
            return 0.0
        return float(dot_product / (norm1 * norm2))

    def _find_matching_cluster(self, embedding: np.ndarray) -> Optional[str]:
        """Find an existing cluster that matches this embedding."""
        best_cluster_id = None
        best_similarity = 0.0

        for cluster_id, cluster in self.clusters.items():
            if cluster.mean_embedding is None:
                continue

            similarity = self._cosine_similarity(embedding, cluster.mean_embedding)
            if similarity >= self.config.auto_add_similarity and similarity > best_similarity:
                best_similarity = similarity
                best_cluster_id = cluster_id

        return best_cluster_id

    def _generate_cluster_id(self) -> str:
        """Generate a unique cluster ID."""
        self._cluster_counter += 1
        return f"cluster_{self._cluster_counter}_{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}"

    def _evict_oldest_cluster(self) -> None:
        """Remove the oldest cluster when at capacity."""
        if not self.clusters:
            return

        oldest_id = min(self.clusters.keys(), key=lambda k: self.clusters[k].last_seen)
        removed = self.clusters.pop(oldest_id)
        logger.debug(f"Evicted oldest cluster {oldest_id} with {len(removed.samples)} samples")

    def _generate_identity_name(self) -> str:
        """Generate a new identity name."""
        name = f"{self.config.auto_add_name_prefix}_{self._next_identity_number:03d}"
        self._next_identity_number += 1
        return name

    def _create_identity_from_cluster(self, cluster: UnknownCluster) -> Optional[str]:
        """
        Create a new identity from a mature cluster.

        Returns the new identity name if successful, None otherwise.
        """
        identity_name = self._generate_identity_name()
        identity_folder = os.path.join(FACE_DIR, identity_name)

        try:
            os.makedirs(identity_folder, exist_ok=True)

            # Move the best samples to the new identity folder
            for sample in cluster.samples:
                if os.path.exists(sample.image_path):
                    dest_path = os.path.join(
                        identity_folder,
                        f"{identity_name}_{sample.timestamp}.webp"
                    )
                    shutil.move(sample.image_path, dest_path)

            logger.info(
                f"Auto-created identity '{identity_name}' from {len(cluster.samples)} samples"
            )
            return identity_name

        except Exception as e:
            logger.error(f"Failed to create identity from cluster: {e}")
            # Clean up partial folder if created
            if os.path.exists(identity_folder) and not os.listdir(identity_folder):
                os.rmdir(identity_folder)
            return None

    def _check_cluster_quality(self, cluster: UnknownCluster) -> bool:
        """
        Check if a cluster has sufficient internal consistency.

        TODO: This is where you can implement the clustering quality check.
        The decision involves a trade-off between:
        - Stricter checks: fewer false identities, but might miss real people
        - Looser checks: captures more people, but might create duplicates

        Current implementation checks that all samples are similar to the mean.
        You could also check pairwise similarities or use other metrics.
        """
        if len(cluster.samples) < self.config.auto_add_min_samples:
            return False

        if cluster.mean_embedding is None:
            return False

        # Check that all samples are similar enough to the mean
        similarities = [
            self._cosine_similarity(s.embedding, cluster.mean_embedding)
            for s in cluster.samples
        ]

        min_similarity = min(similarities)
        avg_similarity = sum(similarities) / len(similarities)

        # Require both minimum and average to meet threshold
        quality_check = (
            min_similarity >= self.config.auto_add_similarity * 0.95 and
            avg_similarity >= self.config.auto_add_similarity
        )

        if quality_check:
            logger.debug(
                f"Cluster {cluster.cluster_id} passed quality check: "
                f"min_sim={min_similarity:.3f}, avg_sim={avg_similarity:.3f}"
            )

        return quality_check

    def add_unknown_face(
        self,
        embedding: np.ndarray,
        image_path: str,
        timestamp: float,
        score: float,
        event_id: str,
    ) -> Optional[str]:
        """
        Add an unknown face to tracking.

        Args:
            embedding: The face embedding vector
            image_path: Path to the saved face image
            timestamp: When the face was captured
            score: Recognition confidence score
            event_id: The event this face belongs to

        Returns:
            New identity name if auto-add triggered, None otherwise
        """
        if not self.config.auto_add_enabled:
            return None

        with self._lock:
            sample = UnknownFaceSample(
                embedding=embedding,
                image_path=image_path,
                timestamp=timestamp,
                score=score,
                event_id=event_id,
            )

            # Find or create cluster
            cluster_id = self._find_matching_cluster(embedding)

            if cluster_id:
                cluster = self.clusters[cluster_id]
                cluster.samples.append(sample)
                cluster.last_seen = timestamp
                cluster.update_mean_embedding()

                logger.debug(
                    f"Added sample to cluster {cluster_id}, now has {len(cluster.samples)} samples"
                )

                # Check if cluster is ready for auto-add
                if self._check_cluster_quality(cluster):
                    identity_name = self._create_identity_from_cluster(cluster)
                    if identity_name:
                        # Remove the cluster after successful identity creation
                        del self.clusters[cluster_id]
                        return identity_name

            else:
                # Create new cluster
                if len(self.clusters) >= self.config.auto_add_max_unknowns:
                    self._evict_oldest_cluster()

                new_cluster_id = self._generate_cluster_id()
                new_cluster = UnknownCluster(
                    cluster_id=new_cluster_id,
                    samples=[sample],
                    mean_embedding=embedding.copy(),
                    created_at=timestamp,
                    last_seen=timestamp,
                )
                self.clusters[new_cluster_id] = new_cluster

                logger.debug(f"Created new cluster {new_cluster_id}")

            return None

    def get_cluster_stats(self) -> dict:
        """Get statistics about current tracking state."""
        with self._lock:
            return {
                "num_clusters": len(self.clusters),
                "clusters": [
                    {
                        "id": c.cluster_id,
                        "num_samples": len(c.samples),
                        "created_at": c.created_at,
                        "last_seen": c.last_seen,
                    }
                    for c in self.clusters.values()
                ],
                "next_identity_number": self._next_identity_number,
            }

    def clear_clusters(self) -> None:
        """Clear all tracked clusters."""
        with self._lock:
            self.clusters.clear()
            logger.info("Cleared all unknown face clusters")

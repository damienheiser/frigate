"""Tests for persistent identity tracking."""

import datetime
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch, PropertyMock

import numpy as np
import pytest

from frigate.config.classification import PersistentIdentityConfig


class TestPersistentIdentityConfig(unittest.TestCase):
    """Tests for PersistentIdentityConfig."""

    def test_default_values(self):
        """Test default configuration values."""
        config = PersistentIdentityConfig()
        assert config.enabled is False
        assert config.similarity_threshold == 0.70
        assert config.min_sightings_to_confirm == 3
        assert config.labels == ["person"]
        assert config.merge_threshold == 0.85
        assert config.retention_days == 90
        assert config.max_identities == 1000

    def test_similarity_threshold_bounds(self):
        """Test similarity threshold validation."""
        config = PersistentIdentityConfig(similarity_threshold=0.8)
        assert config.similarity_threshold == 0.8

        with pytest.raises(ValueError):
            PersistentIdentityConfig(similarity_threshold=1.5)

        with pytest.raises(ValueError):
            PersistentIdentityConfig(similarity_threshold=0.0)

    def test_min_sightings_bounds(self):
        """Test min sightings validation."""
        config = PersistentIdentityConfig(min_sightings_to_confirm=5)
        assert config.min_sightings_to_confirm == 5

        with pytest.raises(ValueError):
            PersistentIdentityConfig(min_sightings_to_confirm=0)

        with pytest.raises(ValueError):
            PersistentIdentityConfig(min_sightings_to_confirm=25)

    def test_custom_labels(self):
        """Test custom label configuration."""
        config = PersistentIdentityConfig(labels=["person", "dog", "cat"])
        assert "person" in config.labels
        assert "dog" in config.labels
        assert len(config.labels) == 3


class TestPersistentIdentityTracker(unittest.TestCase):
    """Tests for PersistentIdentityTracker."""

    def setUp(self):
        """Set up test fixtures."""
        self.mock_config = MagicMock()
        self.mock_config.persistent_identity = PersistentIdentityConfig(
            enabled=True,
            similarity_threshold=0.70,
            min_sightings_to_confirm=3,
            labels=["person"],
        )

        self.mock_db = MagicMock()
        self.mock_embeddings = MagicMock()

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_initialization(self, mock_sighting, mock_identity):
        """Test tracker initialization."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        assert tracker.enabled is True
        assert tracker.similarity_threshold == 0.70
        assert tracker.min_sightings_to_confirm == 3
        assert "person" in tracker.labels

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_disabled_tracker(self, mock_sighting, mock_identity):
        """Test tracker when disabled."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        self.mock_config.persistent_identity.enabled = False
        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        mock_event = MagicMock()
        result = tracker.process_event_end(mock_event, "cam1")
        assert result is None

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_generate_identity_id(self, mock_sighting, mock_identity):
        """Test unique identity ID generation."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        id1 = tracker._generate_identity_id("person")
        id2 = tracker._generate_identity_id("person")

        assert id1 != id2
        assert "identity-person-" in id1
        assert "identity-person-" in id2

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_generate_identity_id_thread_safe(self, mock_sighting, mock_identity):
        """Test thread-safe ID generation."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        ids = []

        def generate():
            for _ in range(100):
                ids.append(tracker._generate_identity_id("person"))

        threads = [threading.Thread(target=generate) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(ids) == len(set(ids))

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_embedding_to_blob_and_back(self, mock_sighting, mock_identity):
        """Test embedding serialization/deserialization."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        original = np.random.rand(512).astype(np.float32)
        blob = tracker._embedding_to_blob(original)
        recovered = tracker._blob_to_embedding(blob)

        np.testing.assert_array_almost_equal(original, recovered)

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_cosine_distance_identical(self, mock_sighting, mock_identity):
        """Test cosine distance for identical vectors."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        vec = np.random.rand(512).astype(np.float32)
        distance = tracker._cosine_distance(vec, vec)
        assert abs(distance) < 0.001  # Should be ~0

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_cosine_distance_orthogonal(self, mock_sighting, mock_identity):
        """Test cosine distance for orthogonal vectors."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        vec1 = np.array([1, 0, 0], dtype=np.float32)
        vec2 = np.array([0, 1, 0], dtype=np.float32)
        distance = tracker._cosine_distance(vec1, vec2)
        assert abs(distance - 1.0) < 0.001  # Should be 1.0

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_cosine_distance_opposite(self, mock_sighting, mock_identity):
        """Test cosine distance for opposite vectors."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        vec1 = np.array([1, 0, 0], dtype=np.float32)
        vec2 = np.array([-1, 0, 0], dtype=np.float32)
        distance = tracker._cosine_distance(vec1, vec2)
        assert abs(distance - 2.0) < 0.001  # Should be 2.0

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_cosine_distance_zero_vector(self, mock_sighting, mock_identity):
        """Test cosine distance with zero vector."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        vec1 = np.zeros(3, dtype=np.float32)
        vec2 = np.array([1, 0, 0], dtype=np.float32)
        distance = tracker._cosine_distance(vec1, vec2)
        assert distance == 1.0  # Should return 1.0 for zero vectors

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_process_event_end_wrong_label(self, mock_sighting, mock_identity):
        """Test processing event with non-tracked label."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        mock_event = MagicMock()
        mock_event.label = "car"  # Not in labels list
        mock_event.thumbnail = b"data"

        result = tracker.process_event_end(mock_event, "cam1")
        assert result is None

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_process_event_end_no_thumbnail(self, mock_sighting, mock_identity):
        """Test processing event without thumbnail."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        tracker = PersistentIdentityTracker(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        mock_event = MagicMock()
        mock_event.label = "person"
        mock_event.thumbnail = None

        result = tracker.process_event_end(mock_event, "cam1")
        assert result is None


class TestRunningMeanEmbedding(unittest.TestCase):
    """Tests for running mean embedding update."""

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_update_embedding_first_observation(self, mock_sighting, mock_identity):
        """Test embedding update for first observation."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        mock_config = MagicMock()
        mock_config.persistent_identity = PersistentIdentityConfig(enabled=True)

        tracker = PersistentIdentityTracker(mock_config, MagicMock(), MagicMock())

        # Identity without embedding
        mock_id = MagicMock()
        mock_id.embedding = None

        new_embedding = np.random.rand(512).astype(np.float32)
        tracker._update_identity_embedding(mock_id, new_embedding)

        # Should set embedding directly for first observation
        assert mock_id.embedding is not None

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_update_embedding_running_mean(self, mock_sighting, mock_identity):
        """Test running mean calculation for embedding update."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        mock_config = MagicMock()
        mock_config.persistent_identity = PersistentIdentityConfig(enabled=True)

        tracker = PersistentIdentityTracker(mock_config, MagicMock(), MagicMock())

        # Create identity with existing embedding
        old_embedding = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        mock_id = MagicMock()
        mock_id.embedding = tracker._embedding_to_blob(old_embedding)
        mock_id.sighting_count = 1

        # Update with new embedding
        new_embedding = np.array([0.0, 1.0, 0.0], dtype=np.float32)
        tracker._update_identity_embedding(mock_id, new_embedding)

        # Verify running mean: old + (new - old) / (n + 1)
        # With n=1: [1,0,0] + ([0,1,0] - [1,0,0]) / 2 = [0.5, 0.5, 0]
        updated = tracker._blob_to_embedding(mock_id.embedding)
        expected = np.array([0.5, 0.5, 0.0], dtype=np.float32)
        np.testing.assert_array_almost_equal(updated, expected)


class TestIdentityMerging(unittest.TestCase):
    """Tests for identity merging functionality."""

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_merge_identities_not_found(self, mock_sighting, mock_identity):
        """Test merging with non-existent identity."""
        from peewee import DoesNotExist

        from frigate.track.persistent_identity import PersistentIdentityTracker

        mock_config = MagicMock()
        mock_config.persistent_identity = PersistentIdentityConfig(enabled=True)

        mock_identity.get_by_id.side_effect = DoesNotExist()

        tracker = PersistentIdentityTracker(mock_config, MagicMock(), MagicMock())
        result = tracker.merge_identities("nonexistent_1", "nonexistent_2")

        assert result is False

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_set_display_name(self, mock_sighting, mock_identity):
        """Test setting display name."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        mock_config = MagicMock()
        mock_config.persistent_identity = PersistentIdentityConfig(enabled=True)

        mock_id = MagicMock()
        mock_identity.get_by_id.return_value = mock_id

        tracker = PersistentIdentityTracker(mock_config, MagicMock(), MagicMock())
        result = tracker.set_display_name("id_001", "John Doe")

        assert result is True
        assert mock_id.display_name == "John Doe"
        assert mock_id.is_known is True
        mock_id.save.assert_called_once()

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_set_display_name_not_found(self, mock_sighting, mock_identity):
        """Test setting display name for non-existent identity."""
        from peewee import DoesNotExist

        from frigate.track.persistent_identity import PersistentIdentityTracker

        mock_config = MagicMock()
        mock_config.persistent_identity = PersistentIdentityConfig(enabled=True)

        mock_identity.get_by_id.side_effect = DoesNotExist()

        tracker = PersistentIdentityTracker(mock_config, MagicMock(), MagicMock())
        result = tracker.set_display_name("nonexistent", "Name")

        assert result is False

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_delete_identity(self, mock_sighting, mock_identity):
        """Test deleting an identity."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        mock_config = MagicMock()
        mock_config.persistent_identity = PersistentIdentityConfig(enabled=True)

        mock_id = MagicMock()
        mock_identity.get_by_id.return_value = mock_id

        tracker = PersistentIdentityTracker(mock_config, MagicMock(), MagicMock())
        result = tracker.delete_identity("id_001")

        assert result is True
        mock_sighting.delete.return_value.where.return_value.execute.assert_called()
        mock_id.delete_instance.assert_called_once()


class TestIdentityQueries(unittest.TestCase):
    """Tests for identity query methods."""

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_get_identity(self, mock_sighting, mock_identity):
        """Test getting identity details."""
        from frigate.track.persistent_identity import PersistentIdentityTracker

        mock_config = MagicMock()
        mock_config.persistent_identity = PersistentIdentityConfig(enabled=True)

        mock_id = MagicMock()
        mock_id.id = "id_001"
        mock_id.label = "person"
        mock_id.display_name = "John"
        mock_id.created_at = datetime.datetime(2024, 1, 1, 10, 0, 0)
        mock_id.last_seen = datetime.datetime(2024, 1, 15, 14, 30, 0)
        mock_id.first_camera = "front_door"
        mock_id.sighting_count = 10
        mock_id.confidence = 0.85
        mock_id.is_known = True
        mock_id.merged_into = None
        mock_id.data = {"cameras_seen": ["front_door", "backyard"]}

        mock_identity.get_by_id.return_value = mock_id

        tracker = PersistentIdentityTracker(mock_config, MagicMock(), MagicMock())
        result = tracker.get_identity("id_001")

        assert result["id"] == "id_001"
        assert result["label"] == "person"
        assert result["display_name"] == "John"
        assert result["sighting_count"] == 10
        assert result["is_known"] is True

    @patch("frigate.track.persistent_identity.PersistentIdentity")
    @patch("frigate.track.persistent_identity.IdentitySighting")
    def test_get_identity_not_found(self, mock_sighting, mock_identity):
        """Test getting non-existent identity."""
        from peewee import DoesNotExist

        from frigate.track.persistent_identity import PersistentIdentityTracker

        mock_config = MagicMock()
        mock_config.persistent_identity = PersistentIdentityConfig(enabled=True)

        mock_identity.get_by_id.side_effect = DoesNotExist()

        tracker = PersistentIdentityTracker(mock_config, MagicMock(), MagicMock())
        result = tracker.get_identity("nonexistent")

        assert result is None


if __name__ == "__main__":
    unittest.main()

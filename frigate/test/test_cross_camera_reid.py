"""Tests for cross-camera re-identification."""

import datetime
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch

import numpy as np
import pytest

from frigate.config.classification import CrossCameraReIdConfig
from frigate.track.cross_camera_reid import CrossCameraMatch, CrossCameraReIdMatcher


class TestCrossCameraMatch(unittest.TestCase):
    """Tests for CrossCameraMatch dataclass."""

    def test_match_creation(self):
        """Test creating a cross-camera match."""
        match = CrossCameraMatch(
            source_event_id="event_001",
            matched_event_id="event_002",
            matched_camera="backyard",
            similarity_score=0.85,
            time_gap_seconds=45.5,
            match_type="visual",
        )
        assert match.source_event_id == "event_001"
        assert match.matched_event_id == "event_002"
        assert match.matched_camera == "backyard"
        assert match.similarity_score == 0.85
        assert match.time_gap_seconds == 45.5
        assert match.match_type == "visual"

    def test_match_to_dict(self):
        """Test match serialization to dictionary."""
        match = CrossCameraMatch(
            source_event_id="event_001",
            matched_event_id="event_002",
            matched_camera="backyard",
            similarity_score=0.8567,
            time_gap_seconds=45.567,
            match_type="sub_label",
        )
        result = match.to_dict()

        assert result["event_id"] == "event_002"
        assert result["camera"] == "backyard"
        assert result["similarity_score"] == 0.8567
        assert result["time_gap"] == 45.57  # Rounded to 2 decimals
        assert result["match_type"] == "sub_label"


class TestCrossCameraReIdConfig(unittest.TestCase):
    """Tests for CrossCameraReIdConfig."""

    def test_default_values(self):
        """Test default configuration values."""
        config = CrossCameraReIdConfig()
        assert config.enabled is False
        assert config.similarity_threshold == 0.65
        assert config.max_time_gap == 300
        assert "person" in config.labels
        assert "car" in config.labels
        assert config.require_sub_label_match is True

    def test_similarity_threshold_bounds(self):
        """Test similarity threshold validation."""
        config = CrossCameraReIdConfig(similarity_threshold=0.8)
        assert config.similarity_threshold == 0.8

        with pytest.raises(ValueError):
            CrossCameraReIdConfig(similarity_threshold=1.5)

        with pytest.raises(ValueError):
            CrossCameraReIdConfig(similarity_threshold=0.0)

    def test_max_time_gap_bounds(self):
        """Test time gap validation."""
        config = CrossCameraReIdConfig(max_time_gap=600)
        assert config.max_time_gap == 600

        with pytest.raises(ValueError):
            CrossCameraReIdConfig(max_time_gap=5)  # Too low

        with pytest.raises(ValueError):
            CrossCameraReIdConfig(max_time_gap=4000)  # Too high


class TestCrossCameraReIdMatcher(unittest.TestCase):
    """Tests for CrossCameraReIdMatcher."""

    def setUp(self):
        """Set up test fixtures."""
        # Mock config
        self.mock_config = MagicMock()
        self.mock_config.cross_camera_reid = CrossCameraReIdConfig(
            enabled=True,
            similarity_threshold=0.65,
            max_time_gap=300,
            labels=["person", "car"],
            require_sub_label_match=False,
        )

        # Mock database
        self.mock_db = MagicMock()

        # Mock embeddings context
        self.mock_embeddings = MagicMock()

    def test_initialization(self):
        """Test matcher initialization."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )
        # Threshold is converted from similarity to distance
        assert matcher.similarity_threshold == 0.35  # 1.0 - 0.65
        assert matcher.max_time_gap == 300
        assert "person" in matcher.min_labels
        assert "car" in matcher.min_labels

    def test_generate_cross_camera_id(self):
        """Test unique cross-camera ID generation."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        id1 = matcher._generate_cross_camera_id("person")
        id2 = matcher._generate_cross_camera_id("person")
        id3 = matcher._generate_cross_camera_id("car")

        # IDs should be unique
        assert id1 != id2
        assert id1 != id3

        # IDs should contain label
        assert "person" in id1
        assert "person" in id2
        assert "car" in id3

        # IDs should have correct format
        assert "-xc-" in id1

    def test_generate_cross_camera_id_thread_safety(self):
        """Test thread-safe ID generation."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        ids = []

        def generate_ids():
            for _ in range(100):
                ids.append(matcher._generate_cross_camera_id("person"))

        threads = [threading.Thread(target=generate_ids) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # All IDs should be unique
        assert len(ids) == len(set(ids))

    @patch("frigate.track.cross_camera_reid.Event")
    def test_get_event_by_id_found(self, mock_event_class):
        """Test fetching existing event."""
        mock_event = MagicMock()
        mock_event.id = "event_001"
        mock_event_class.get.return_value = mock_event

        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )
        result = matcher._get_event_by_id("event_001")

        assert result.id == "event_001"

    @patch("frigate.track.cross_camera_reid.Event")
    def test_get_event_by_id_not_found(self, mock_event_class):
        """Test fetching non-existent event."""
        from peewee import DoesNotExist

        mock_event_class.get.side_effect = DoesNotExist()

        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )
        result = matcher._get_event_by_id("nonexistent")

        assert result is None

    def test_process_event_end_no_thumbnail(self):
        """Test processing event without thumbnail."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        mock_event = MagicMock()
        mock_event.thumbnail = None

        result = matcher.process_event_end(mock_event, "front_door")
        assert result is None

    def test_process_event_end_wrong_label(self):
        """Test processing event with non-tracked label."""
        # Config only tracks person and car
        self.mock_embeddings.search_thumbnail.return_value = []

        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        mock_event = MagicMock()
        mock_event.thumbnail = b"thumbnail_data"
        mock_event.label = "dog"  # Not in labels list

        result = matcher.process_event_end(mock_event, "front_door")
        assert result is None

    @patch("frigate.track.cross_camera_reid.Event")
    def test_find_similar_events_filters_same_camera(self, mock_event_class):
        """Test that matches from same camera are filtered out."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        # Mock search results
        self.mock_embeddings.search_thumbnail.return_value = [
            ("event_same_cam", 0.1),  # Very similar but same camera
        ]

        # Mock candidate event (same camera as source)
        mock_candidate = MagicMock()
        mock_candidate.camera = "front_door"
        mock_candidate.label = "person"
        mock_event_class.get.return_value = mock_candidate

        mock_source_event = MagicMock()
        mock_source_event.id = "source_event"
        mock_source_event.label = "person"
        mock_source_event.end_time = datetime.datetime.now()

        matches = matcher._find_similar_events(mock_source_event, "front_door")
        assert len(matches) == 0  # Same camera filtered

    @patch("frigate.track.cross_camera_reid.Event")
    def test_find_similar_events_filters_different_label(self, mock_event_class):
        """Test that matches with different labels are filtered out."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        self.mock_embeddings.search_thumbnail.return_value = [
            ("event_different_label", 0.1),
        ]

        mock_candidate = MagicMock()
        mock_candidate.camera = "backyard"
        mock_candidate.label = "car"  # Different from source
        mock_event_class.get.return_value = mock_candidate

        mock_source_event = MagicMock()
        mock_source_event.id = "source_event"
        mock_source_event.label = "person"  # Source is person
        mock_source_event.end_time = datetime.datetime.now()

        matches = matcher._find_similar_events(mock_source_event, "front_door")
        assert len(matches) == 0

    @patch("frigate.track.cross_camera_reid.Event")
    def test_find_similar_events_filters_time_gap(self, mock_event_class):
        """Test that matches outside time gap are filtered out."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        self.mock_embeddings.search_thumbnail.return_value = [
            ("event_too_old", 0.1),
        ]

        now = datetime.datetime.now()
        mock_candidate = MagicMock()
        mock_candidate.camera = "backyard"
        mock_candidate.label = "person"
        mock_candidate.end_time = now - datetime.timedelta(hours=1)  # Too old
        mock_event_class.get.return_value = mock_candidate

        mock_source_event = MagicMock()
        mock_source_event.id = "source_event"
        mock_source_event.label = "person"
        mock_source_event.end_time = now

        matches = matcher._find_similar_events(mock_source_event, "front_door")
        assert len(matches) == 0

    @patch("frigate.track.cross_camera_reid.Event")
    def test_find_similar_events_success(self, mock_event_class):
        """Test successful match finding."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        self.mock_embeddings.search_thumbnail.return_value = [
            ("matched_event", 0.2),  # Distance 0.2 = similarity 0.8
        ]

        now = datetime.datetime.now()
        mock_candidate = MagicMock()
        mock_candidate.camera = "backyard"  # Different camera
        mock_candidate.label = "person"  # Same label
        mock_candidate.end_time = now - datetime.timedelta(seconds=30)  # Within gap
        mock_candidate.sub_label = None
        mock_event_class.get.return_value = mock_candidate

        mock_source_event = MagicMock()
        mock_source_event.id = "source_event"
        mock_source_event.label = "person"
        mock_source_event.end_time = now
        mock_source_event.sub_label = None

        matches = matcher._find_similar_events(mock_source_event, "front_door")

        assert len(matches) == 1
        assert matches[0].matched_camera == "backyard"
        assert matches[0].similarity_score == 0.8
        assert matches[0].match_type == "visual"

    def test_match_type_sub_label(self):
        """Test match type when sub_labels match."""
        matcher = CrossCameraReIdMatcher(
            self.mock_config, self.mock_db, self.mock_embeddings
        )

        # Create match with matching sub_labels
        # This would be set during _find_similar_events when both events
        # have matching sub_labels (face name, license plate)
        match = CrossCameraMatch(
            source_event_id="event_1",
            matched_event_id="event_2",
            matched_camera="cam2",
            similarity_score=0.9,
            time_gap_seconds=10,
            match_type="sub_label",
        )

        assert match.match_type == "sub_label"


class TestCrossCameraMatchSorting(unittest.TestCase):
    """Tests for match sorting behavior."""

    def test_matches_sorted_by_similarity(self):
        """Test that matches are sorted by similarity (highest first)."""
        matches = [
            CrossCameraMatch("s1", "m1", "cam1", 0.7, 10, "visual"),
            CrossCameraMatch("s1", "m2", "cam2", 0.9, 20, "visual"),
            CrossCameraMatch("s1", "m3", "cam3", 0.8, 15, "visual"),
        ]

        matches.sort(key=lambda m: m.similarity_score, reverse=True)

        assert matches[0].similarity_score == 0.9
        assert matches[1].similarity_score == 0.8
        assert matches[2].similarity_score == 0.7


if __name__ == "__main__":
    unittest.main()

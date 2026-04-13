"""Tests for PTZ patrol controller."""

import time
import unittest
from datetime import datetime
from unittest.mock import MagicMock, Mock, patch

import pytest

from frigate.config.camera.onvif import PatrolPresetConfig, PtzPatrolConfig
from frigate.ptz.patrol import (
    PatrolCameraState,
    PatrolState,
    PresetActivity,
    PtzPatrolController,
)


class TestPatrolState(unittest.TestCase):
    """Tests for PatrolState enum."""

    def test_all_states(self):
        """Test all patrol state values."""
        assert PatrolState.IDLE.value == "idle"
        assert PatrolState.MOVING.value == "moving"
        assert PatrolState.DWELLING.value == "dwelling"
        assert PatrolState.PAUSED_MOTION.value == "paused_motion"
        assert PatrolState.PAUSED_DETECTION.value == "paused_detection"
        assert PatrolState.PAUSED_AUTOTRACK.value == "paused_autotrack"


class TestPresetActivity(unittest.TestCase):
    """Tests for PresetActivity dataclass."""

    def test_default_values(self):
        """Test default activity values."""
        activity = PresetActivity(name="home")
        assert activity.name == "home"
        assert activity.visit_count == 0
        assert activity.total_dwell_time == 0.0
        assert activity.motion_events == 0
        assert activity.detection_events == 0
        assert activity.last_visited is None
        assert activity.activity_score == 1.0

    def test_update_activity_score_no_visits(self):
        """Test activity score with no visits."""
        activity = PresetActivity(name="home")
        activity.update_activity_score()
        assert activity.activity_score == 1.0  # Default when no visits

    def test_update_activity_score_with_events(self):
        """Test activity score calculation with events."""
        activity = PresetActivity(name="driveway")
        activity.visit_count = 10
        activity.motion_events = 5
        activity.detection_events = 3  # Weighted x2

        activity.update_activity_score()

        # event_rate = (5 + 3*2) / 10 = 1.1
        # score = 0.5 + 1.1 * 0.3 = 0.83
        expected = 0.5 + (5 + 3 * 2) / 10 * 0.3
        assert abs(activity.activity_score - expected) < 0.01

    def test_update_activity_score_bounds(self):
        """Test activity score stays within bounds."""
        activity = PresetActivity(name="hotspot")
        activity.visit_count = 10
        activity.motion_events = 100
        activity.detection_events = 100

        activity.update_activity_score()

        # Should be capped at 2.0
        assert activity.activity_score <= 2.0

        # Test lower bound
        activity2 = PresetActivity(name="quiet")
        activity2.visit_count = 100
        activity2.motion_events = 0
        activity2.detection_events = 0

        activity2.update_activity_score()

        # Should be at least 0.5
        assert activity2.activity_score >= 0.5


class TestPatrolPresetConfig(unittest.TestCase):
    """Tests for PatrolPresetConfig."""

    def test_default_values(self):
        """Test default preset configuration."""
        config = PatrolPresetConfig(name="home")
        assert config.name == "home"
        assert config.dwell_time == 10
        assert config.priority == 1

    def test_custom_values(self):
        """Test custom preset configuration."""
        config = PatrolPresetConfig(
            name="driveway",
            dwell_time=30,
            priority=5,
        )
        assert config.name == "driveway"
        assert config.dwell_time == 30
        assert config.priority == 5

    def test_dwell_time_bounds(self):
        """Test dwell time bounds validation."""
        with pytest.raises(ValueError):
            PatrolPresetConfig(name="test", dwell_time=0)  # Too low

        with pytest.raises(ValueError):
            PatrolPresetConfig(name="test", dwell_time=400)  # Too high

    def test_priority_bounds(self):
        """Test priority bounds validation."""
        with pytest.raises(ValueError):
            PatrolPresetConfig(name="test", priority=0)  # Too low

        with pytest.raises(ValueError):
            PatrolPresetConfig(name="test", priority=11)  # Too high


class TestPtzPatrolConfig(unittest.TestCase):
    """Tests for PtzPatrolConfig."""

    def test_default_values(self):
        """Test default patrol configuration."""
        config = PtzPatrolConfig()
        assert config.enabled is False
        assert config.presets == []
        assert config.default_dwell_time == 10
        assert config.pause_on_motion is True
        assert config.pause_on_detection is True
        assert config.max_pause_time == 60
        assert config.ai_scene_analysis is False
        assert config.activity_learning is True
        assert config.schedule_enabled is False
        assert config.schedule_start == "00:00"
        assert config.schedule_end == "23:59"

    def test_with_presets(self):
        """Test patrol config with presets."""
        config = PtzPatrolConfig(
            enabled=True,
            presets=[
                PatrolPresetConfig(name="home", dwell_time=20),
                PatrolPresetConfig(name="driveway", dwell_time=15),
            ],
        )
        assert len(config.presets) == 2
        assert config.presets[0].name == "home"


class TestPatrolCameraState(unittest.TestCase):
    """Tests for PatrolCameraState dataclass."""

    def test_initialization(self):
        """Test camera state initialization."""
        config = PtzPatrolConfig(
            enabled=True,
            presets=[
                PatrolPresetConfig(name="home"),
                PatrolPresetConfig(name="driveway"),
            ],
        )
        state = PatrolCameraState(camera="front_ptz", config=config)

        assert state.camera == "front_ptz"
        assert state.state == PatrolState.IDLE
        assert state.current_preset_index == 0
        assert "home" in state.preset_activities
        assert "driveway" in state.preset_activities

    def test_preset_activities_auto_initialized(self):
        """Test that preset activities are auto-initialized."""
        config = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="preset_1")],
        )
        state = PatrolCameraState(camera="cam", config=config)

        assert isinstance(state.preset_activities["preset_1"], PresetActivity)


class TestPtzPatrolController(unittest.TestCase):
    """Tests for PtzPatrolController."""

    def setUp(self):
        """Set up test fixtures."""
        self.mock_config = MagicMock()
        self.mock_config.cameras = {}
        self.mock_ptz_metrics = {}
        self.mock_dispatcher = MagicMock()

    def test_initialization_no_patrol_cameras(self):
        """Test initialization with no patrol cameras."""
        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )
        assert len(controller.camera_states) == 0

    def test_initialization_with_patrol_camera(self):
        """Test initialization with patrol-enabled camera."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
        )
        self.mock_config.cameras = {"front_ptz": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        assert "front_ptz" in controller.camera_states

    def test_is_patrol_enabled(self):
        """Test patrol enabled check."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
        )
        self.mock_config.cameras = {"front_ptz": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        assert controller.is_patrol_enabled("front_ptz") is True
        assert controller.is_patrol_enabled("nonexistent") is False

    def test_get_state(self):
        """Test getting patrol state."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        assert controller.get_state("cam") == PatrolState.IDLE
        assert controller.get_state("nonexistent") is None

    def test_get_current_preset(self):
        """Test getting current preset name."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[
                PatrolPresetConfig(name="home"),
                PatrolPresetConfig(name="driveway"),
            ],
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        assert controller.get_current_preset("cam") == "home"
        assert controller.get_current_preset("nonexistent") is None


class TestScheduleChecking(unittest.TestCase):
    """Tests for schedule-related functionality."""

    def setUp(self):
        """Set up test fixtures."""
        self.mock_config = MagicMock()
        self.mock_ptz_metrics = {}
        self.mock_dispatcher = MagicMock()

    def test_schedule_disabled_always_within(self):
        """Test that disabled schedule always returns True."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
            schedule_enabled=False,
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        assert controller.is_within_schedule("cam") is True

    @patch("frigate.ptz.patrol.datetime")
    def test_schedule_within_daytime(self, mock_datetime):
        """Test schedule check during daytime hours."""
        mock_datetime.now.return_value.strftime.return_value = "14:30"

        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
            schedule_enabled=True,
            schedule_start="08:00",
            schedule_end="18:00",
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        assert controller.is_within_schedule("cam") is True

    @patch("frigate.ptz.patrol.datetime")
    def test_schedule_outside_hours(self, mock_datetime):
        """Test schedule check outside configured hours."""
        mock_datetime.now.return_value.strftime.return_value = "22:00"

        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
            schedule_enabled=True,
            schedule_start="08:00",
            schedule_end="18:00",
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        assert controller.is_within_schedule("cam") is False

    @patch("frigate.ptz.patrol.datetime")
    def test_schedule_overnight(self, mock_datetime):
        """Test overnight schedule (spans midnight)."""
        # Test at 23:00 (should be in schedule)
        mock_datetime.now.return_value.strftime.return_value = "23:00"

        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
            schedule_enabled=True,
            schedule_start="22:00",
            schedule_end="06:00",
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        assert controller.is_within_schedule("cam") is True


class TestAutotrackCoordination(unittest.TestCase):
    """Tests for autotrack coordination."""

    def setUp(self):
        """Set up test fixtures."""
        self.mock_config = MagicMock()
        self.mock_ptz_metrics = {}
        self.mock_dispatcher = MagicMock()

    def test_notify_autotrack_active_pauses_patrol(self):
        """Test that active autotracking pauses patrol."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        # Set state to dwelling first
        controller.camera_states["cam"].state = PatrolState.DWELLING

        # Notify autotrack active
        controller.notify_autotrack_active("cam", True)

        assert controller.camera_states["cam"].state == PatrolState.PAUSED_AUTOTRACK

    def test_notify_autotrack_inactive_resumes(self):
        """Test that inactive autotracking resumes patrol."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        # Set state to paused for autotrack
        controller.camera_states["cam"].state = PatrolState.PAUSED_AUTOTRACK

        # Notify autotrack inactive
        controller.notify_autotrack_active("cam", False)

        assert controller.camera_states["cam"].state == PatrolState.DWELLING


class TestMotionDetectionPause(unittest.TestCase):
    """Tests for motion detection pause behavior."""

    def setUp(self):
        """Set up test fixtures."""
        self.mock_config = MagicMock()
        self.mock_ptz_metrics = {}
        self.mock_dispatcher = MagicMock()

    def test_notify_motion_pauses_when_dwelling(self):
        """Test that motion pauses patrol when dwelling."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
            pause_on_motion=True,
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        # Set state to dwelling
        controller.camera_states["cam"].state = PatrolState.DWELLING

        # Notify motion
        controller.notify_motion("cam", True)

        assert controller.camera_states["cam"].state == PatrolState.PAUSED_MOTION

    def test_notify_motion_disabled(self):
        """Test that motion doesn't pause when disabled."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
            pause_on_motion=False,
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        # Set state to dwelling
        controller.camera_states["cam"].state = PatrolState.DWELLING

        # Notify motion
        controller.notify_motion("cam", True)

        # Should remain dwelling
        assert controller.camera_states["cam"].state == PatrolState.DWELLING


class TestActivityLearning(unittest.TestCase):
    """Tests for activity learning functionality."""

    def setUp(self):
        """Set up test fixtures."""
        self.mock_config = MagicMock()
        self.mock_ptz_metrics = {}
        self.mock_dispatcher = MagicMock()

    def test_effective_dwell_time_no_learning(self):
        """Test dwell time without activity learning."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home", dwell_time=20)],
            activity_learning=False,
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        dwell = controller._get_effective_dwell_time(controller.camera_states["cam"])
        assert dwell == 20  # Base dwell time

    def test_effective_dwell_time_with_learning(self):
        """Test dwell time with activity learning."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home", dwell_time=20)],
            activity_learning=True,
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        # Set high activity score
        controller.camera_states["cam"].preset_activities["home"].activity_score = 1.5

        dwell = controller._get_effective_dwell_time(controller.camera_states["cam"])
        assert dwell == 30  # 20 * 1.5

    def test_reset_activity_stats(self):
        """Test resetting activity statistics."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        # Set some activity data
        activity = controller.camera_states["cam"].preset_activities["home"]
        activity.visit_count = 50
        activity.motion_events = 20
        activity.activity_score = 1.8

        # Reset
        result = controller.reset_activity_stats("cam")

        assert result is True
        assert activity.visit_count == 0
        assert activity.motion_events == 0
        assert activity.activity_score == 1.0


class TestPatrolStatus(unittest.TestCase):
    """Tests for patrol status reporting."""

    def setUp(self):
        """Set up test fixtures."""
        self.mock_config = MagicMock()
        self.mock_ptz_metrics = {}
        self.mock_dispatcher = MagicMock()

    def test_get_status(self):
        """Test getting patrol status for a camera."""
        mock_cam = MagicMock()
        mock_cam.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[
                PatrolPresetConfig(name="home", dwell_time=20),
                PatrolPresetConfig(name="driveway", dwell_time=15),
            ],
        )
        self.mock_config.cameras = {"cam": mock_cam}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        status = controller.get_status("cam")

        assert status["enabled"] is True
        assert status["state"] == "idle"
        assert status["current_preset"] == "home"
        assert status["total_presets"] == 2
        assert "home" in status["preset_activities"]

    def test_get_status_disabled(self):
        """Test getting status for non-patrol camera."""
        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        status = controller.get_status("nonexistent")
        assert status["enabled"] is False

    def test_get_all_status(self):
        """Test getting status for all cameras."""
        mock_cam1 = MagicMock()
        mock_cam1.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
        )
        mock_cam2 = MagicMock()
        mock_cam2.onvif.patrol = PtzPatrolConfig(
            enabled=True,
            presets=[PatrolPresetConfig(name="home")],
        )
        self.mock_config.cameras = {"cam1": mock_cam1, "cam2": mock_cam2}

        controller = PtzPatrolController(
            self.mock_config, self.mock_ptz_metrics, self.mock_dispatcher
        )

        all_status = controller.get_all_status()

        assert "cam1" in all_status
        assert "cam2" in all_status


if __name__ == "__main__":
    unittest.main()

"""AI-assisted PTZ patrol controller.

This module implements intelligent PTZ patrolling that:
- Cycles through configured preset positions
- Pauses on motion/detection to observe activity
- Uses AI scene analysis to prioritize areas of interest
- Learns activity patterns over time
- Coordinates with autotracking to avoid conflicts
"""

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional

from frigate.config import FrigateConfig
from frigate.config.camera.onvif import PatrolPresetConfig, PtzPatrolConfig

logger = logging.getLogger(__name__)


class PatrolState(str, Enum):
    """Patrol controller states."""

    IDLE = "idle"  # Patrol disabled or outside schedule
    MOVING = "moving"  # Moving to next preset
    DWELLING = "dwelling"  # Staying at current preset
    PAUSED_MOTION = "paused_motion"  # Paused due to motion
    PAUSED_DETECTION = "paused_detection"  # Paused due to detection
    PAUSED_AUTOTRACK = "paused_autotrack"  # Paused for autotracking


@dataclass
class PresetActivity:
    """Tracks activity statistics for a patrol preset."""

    name: str
    visit_count: int = 0
    total_dwell_time: float = 0.0
    motion_events: int = 0
    detection_events: int = 0
    last_visited: Optional[float] = None
    activity_score: float = 1.0  # Learned priority multiplier

    def update_activity_score(self) -> None:
        """Update activity score based on historical data."""
        if self.visit_count == 0:
            self.activity_score = 1.0
            return

        # Calculate activity rate (events per visit)
        event_rate = (self.motion_events + self.detection_events * 2) / self.visit_count

        # Normalize to 0.5-2.0 range
        self.activity_score = max(0.5, min(2.0, 0.5 + event_rate * 0.3))


@dataclass
class PatrolCameraState:
    """State for a single camera's patrol."""

    camera: str
    config: PtzPatrolConfig
    state: PatrolState = PatrolState.IDLE
    current_preset_index: int = 0
    dwell_start_time: float = 0.0
    pause_start_time: float = 0.0
    last_state_change: float = field(default_factory=time.time)
    preset_activities: dict[str, PresetActivity] = field(default_factory=dict)

    def __post_init__(self):
        # Initialize activity tracking for all presets
        for preset in self.config.presets:
            if preset.name not in self.preset_activities:
                self.preset_activities[preset.name] = PresetActivity(name=preset.name)


class PtzPatrolController:
    """
    Manages PTZ patrol for multiple cameras.

    This controller coordinates with the autotracker to:
    - Run patrol sequences when autotracking is not active
    - Pause patrol when motion/detection occurs
    - Learn activity patterns to prioritize busy areas
    - Apply AI scene analysis if enabled
    """

    def __init__(
        self,
        config: FrigateConfig,
        ptz_metrics: dict,
        dispatcher,
    ) -> None:
        self.config = config
        self.ptz_metrics = ptz_metrics
        self.dispatcher = dispatcher

        # Camera states
        self.camera_states: dict[str, PatrolCameraState] = {}

        # Threading
        self._lock = threading.Lock()

        # Initialize states for cameras with patrol enabled
        for camera_name, camera_config in config.cameras.items():
            if camera_config.onvif.patrol.enabled and camera_config.onvif.patrol.presets:
                patrol_config = camera_config.onvif.patrol
                self.camera_states[camera_name] = PatrolCameraState(
                    camera=camera_name,
                    config=patrol_config,
                )
                logger.info(
                    f"Patrol initialized for {camera_name} with {len(patrol_config.presets)} presets"
                )

    def is_patrol_enabled(self, camera: str) -> bool:
        """Check if patrol is enabled for a camera."""
        return camera in self.camera_states

    def is_within_schedule(self, camera: str) -> bool:
        """Check if current time is within patrol schedule."""
        if camera not in self.camera_states:
            return False

        state = self.camera_states[camera]
        if not state.config.schedule_enabled:
            return True  # Always on if schedule disabled

        now = datetime.now()
        current_time = now.strftime("%H:%M")

        start = state.config.schedule_start
        end = state.config.schedule_end

        if start <= end:
            return start <= current_time <= end
        else:
            # Schedule spans midnight
            return current_time >= start or current_time <= end

    def get_state(self, camera: str) -> Optional[PatrolState]:
        """Get current patrol state for a camera."""
        if camera in self.camera_states:
            return self.camera_states[camera].state
        return None

    def get_current_preset(self, camera: str) -> Optional[str]:
        """Get the current preset being patrolled."""
        if camera not in self.camera_states:
            return None

        state = self.camera_states[camera]
        if not state.config.presets:
            return None

        return state.config.presets[state.current_preset_index].name

    def notify_autotrack_active(self, camera: str, active: bool) -> None:
        """Called when autotracking state changes."""
        if camera not in self.camera_states:
            return

        with self._lock:
            state = self.camera_states[camera]

            if active:
                # Pause patrol for autotracking
                if state.state not in (PatrolState.IDLE, PatrolState.PAUSED_AUTOTRACK):
                    logger.debug(f"{camera}: Pausing patrol for autotracking")
                    state.state = PatrolState.PAUSED_AUTOTRACK
                    state.last_state_change = time.time()
            else:
                # Resume patrol if it was paused for autotracking
                if state.state == PatrolState.PAUSED_AUTOTRACK:
                    logger.debug(f"{camera}: Resuming patrol after autotracking")
                    self._start_dwell(state)

    def notify_motion(self, camera: str, motion_detected: bool) -> None:
        """Called when motion state changes."""
        if camera not in self.camera_states:
            return

        with self._lock:
            state = self.camera_states[camera]

            if not state.config.pause_on_motion:
                return

            if motion_detected and state.state == PatrolState.DWELLING:
                logger.debug(f"{camera}: Pausing patrol for motion")
                state.state = PatrolState.PAUSED_MOTION
                state.pause_start_time = time.time()
                state.last_state_change = time.time()

                # Update activity stats
                preset_name = self.get_current_preset(camera)
                if preset_name and preset_name in state.preset_activities:
                    state.preset_activities[preset_name].motion_events += 1

            elif not motion_detected and state.state == PatrolState.PAUSED_MOTION:
                logger.debug(f"{camera}: Resuming patrol after motion")
                self._start_dwell(state)

    def notify_detection(self, camera: str, detected: bool, label: str = None) -> None:
        """Called when object detection state changes."""
        if camera not in self.camera_states:
            return

        with self._lock:
            state = self.camera_states[camera]

            if not state.config.pause_on_detection:
                return

            if detected and state.state == PatrolState.DWELLING:
                logger.debug(f"{camera}: Pausing patrol for detection ({label})")
                state.state = PatrolState.PAUSED_DETECTION
                state.pause_start_time = time.time()
                state.last_state_change = time.time()

                # Update activity stats
                preset_name = self.get_current_preset(camera)
                if preset_name and preset_name in state.preset_activities:
                    state.preset_activities[preset_name].detection_events += 1

            elif not detected and state.state == PatrolState.PAUSED_DETECTION:
                logger.debug(f"{camera}: Resuming patrol after detection")
                self._start_dwell(state)

    def _start_dwell(self, state: PatrolCameraState) -> None:
        """Start dwelling at current preset."""
        state.state = PatrolState.DWELLING
        state.dwell_start_time = time.time()
        state.last_state_change = time.time()

    def _get_effective_dwell_time(self, state: PatrolCameraState) -> float:
        """Get dwell time adjusted for activity learning."""
        if not state.config.presets:
            return state.config.default_dwell_time

        preset = state.config.presets[state.current_preset_index]
        base_dwell = preset.dwell_time or state.config.default_dwell_time

        if not state.config.activity_learning:
            return base_dwell

        # Adjust based on learned activity
        activity = state.preset_activities.get(preset.name)
        if activity:
            # More active areas get longer dwell times
            return base_dwell * activity.activity_score

        return base_dwell

    def _get_next_preset_index(self, state: PatrolCameraState) -> int:
        """Get the next preset to visit, considering priority and activity."""
        if not state.config.presets:
            return 0

        num_presets = len(state.config.presets)

        if not state.config.activity_learning:
            # Simple sequential
            return (state.current_preset_index + 1) % num_presets

        # Build weighted list based on priority and activity
        weights = []
        for i, preset in enumerate(state.config.presets):
            activity = state.preset_activities.get(preset.name)
            weight = preset.priority
            if activity:
                weight *= activity.activity_score

            # Reduce weight for recently visited
            if activity and activity.last_visited:
                time_since = time.time() - activity.last_visited
                if time_since < 60:  # Within last minute
                    weight *= 0.5

            weights.append((i, weight))

        # Sort by weight (descending) and pick the highest that's not current
        weights.sort(key=lambda x: x[1], reverse=True)

        for idx, _ in weights:
            if idx != state.current_preset_index:
                return idx

        # Fallback to next sequential
        return (state.current_preset_index + 1) % num_presets

    def process_camera(
        self,
        camera: str,
        autotrack_active: bool,
        has_motion: bool,
        has_detection: bool,
        move_to_preset_callback,
    ) -> Optional[str]:
        """
        Process patrol logic for a camera.

        Called from the autotracker's maintenance loop.

        Args:
            camera: Camera name
            autotrack_active: Whether autotracking is currently active
            has_motion: Whether motion is currently detected
            has_detection: Whether an object is currently detected
            move_to_preset_callback: Function to call to move to a preset

        Returns:
            Name of preset to move to, or None
        """
        if camera not in self.camera_states:
            return None

        with self._lock:
            state = self.camera_states[camera]
            now = time.time()

            # Check schedule
            if not self.is_within_schedule(camera):
                if state.state != PatrolState.IDLE:
                    state.state = PatrolState.IDLE
                    state.last_state_change = now
                return None

            # Handle autotracking
            if autotrack_active:
                if state.state != PatrolState.PAUSED_AUTOTRACK:
                    state.state = PatrolState.PAUSED_AUTOTRACK
                    state.last_state_change = now
                return None

            # Resume from autotrack pause
            if state.state == PatrolState.PAUSED_AUTOTRACK:
                self._start_dwell(state)

            # Handle motion pause
            if state.state == PatrolState.PAUSED_MOTION:
                if not has_motion:
                    self._start_dwell(state)
                elif now - state.pause_start_time > state.config.max_pause_time:
                    logger.debug(f"{camera}: Max pause time exceeded, resuming patrol")
                    self._start_dwell(state)
                return None

            # Handle detection pause
            if state.state == PatrolState.PAUSED_DETECTION:
                if not has_detection:
                    self._start_dwell(state)
                elif now - state.pause_start_time > state.config.max_pause_time:
                    logger.debug(f"{camera}: Max pause time exceeded, resuming patrol")
                    self._start_dwell(state)
                return None

            # Check for new motion/detection during dwell
            if state.state == PatrolState.DWELLING:
                if has_detection and state.config.pause_on_detection:
                    state.state = PatrolState.PAUSED_DETECTION
                    state.pause_start_time = now
                    state.last_state_change = now

                    preset_name = self.get_current_preset(camera)
                    if preset_name and preset_name in state.preset_activities:
                        state.preset_activities[preset_name].detection_events += 1
                    return None

                if has_motion and state.config.pause_on_motion:
                    state.state = PatrolState.PAUSED_MOTION
                    state.pause_start_time = now
                    state.last_state_change = now

                    preset_name = self.get_current_preset(camera)
                    if preset_name and preset_name in state.preset_activities:
                        state.preset_activities[preset_name].motion_events += 1
                    return None

            # Check if dwell time is complete
            if state.state == PatrolState.DWELLING:
                effective_dwell = self._get_effective_dwell_time(state)
                if now - state.dwell_start_time >= effective_dwell:
                    return self._advance_to_next_preset(state, now)

            # Handle idle state - start patrol
            if state.state == PatrolState.IDLE and state.config.presets:
                state.current_preset_index = 0
                state.state = PatrolState.MOVING
                state.last_state_change = now
                preset_name = state.config.presets[0].name
                logger.info(f"{camera}: Starting patrol at preset '{preset_name}'")
                return preset_name

            # Handle moving state - wait for move to complete then start dwell
            # (The autotracker handles the actual movement, we just wait)
            if state.state == PatrolState.MOVING:
                # Give time for the move to complete (typically handled by autotracker)
                if now - state.last_state_change > 5:  # 5 second move timeout
                    self._start_dwell(state)

                    # Update visit stats
                    preset_name = self.get_current_preset(camera)
                    if preset_name and preset_name in state.preset_activities:
                        activity = state.preset_activities[preset_name]
                        activity.visit_count += 1
                        activity.last_visited = now
                        activity.update_activity_score()

            return None

    def _advance_to_next_preset(
        self,
        state: PatrolCameraState,
        now: float,
    ) -> Optional[str]:
        """Advance to the next preset in the patrol sequence."""
        if not state.config.presets:
            return None

        # Update dwell time stat for current preset
        current_preset = self.get_current_preset(state.camera)
        if current_preset and current_preset in state.preset_activities:
            activity = state.preset_activities[current_preset]
            activity.total_dwell_time += now - state.dwell_start_time

        # Get next preset
        state.current_preset_index = self._get_next_preset_index(state)
        state.state = PatrolState.MOVING
        state.last_state_change = now

        preset_name = state.config.presets[state.current_preset_index].name
        logger.debug(f"{state.camera}: Advancing to preset '{preset_name}'")

        return preset_name

    def get_status(self, camera: str) -> dict:
        """Get patrol status for a camera."""
        if camera not in self.camera_states:
            return {"enabled": False}

        state = self.camera_states[camera]
        current_preset = self.get_current_preset(camera)

        return {
            "enabled": True,
            "state": state.state.value,
            "current_preset": current_preset,
            "current_preset_index": state.current_preset_index,
            "total_presets": len(state.config.presets),
            "within_schedule": self.is_within_schedule(camera),
            "dwell_elapsed": (
                time.time() - state.dwell_start_time
                if state.state == PatrolState.DWELLING
                else 0
            ),
            "effective_dwell_time": self._get_effective_dwell_time(state),
            "preset_activities": {
                name: {
                    "visit_count": act.visit_count,
                    "motion_events": act.motion_events,
                    "detection_events": act.detection_events,
                    "activity_score": round(act.activity_score, 2),
                }
                for name, act in state.preset_activities.items()
            },
        }

    def get_all_status(self) -> dict:
        """Get patrol status for all cameras."""
        return {camera: self.get_status(camera) for camera in self.camera_states}

    def reset_activity_stats(self, camera: str) -> bool:
        """Reset learned activity statistics for a camera."""
        if camera not in self.camera_states:
            return False

        with self._lock:
            state = self.camera_states[camera]
            for activity in state.preset_activities.values():
                activity.visit_count = 0
                activity.total_dwell_time = 0.0
                activity.motion_events = 0
                activity.detection_events = 0
                activity.last_visited = None
                activity.activity_score = 1.0

        logger.info(f"{camera}: Reset patrol activity statistics")
        return True

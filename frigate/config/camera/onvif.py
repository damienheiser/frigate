from enum import Enum
from typing import Optional, Union

from pydantic import Field, field_validator

from ..base import FrigateBaseModel
from ..env import EnvString
from .objects import DEFAULT_TRACKED_OBJECTS

__all__ = ["OnvifConfig", "PtzAutotrackConfig", "PtzPatrolConfig", "PatrolPresetConfig", "ZoomingModeEnum"]


class ZoomingModeEnum(str, Enum):
    disabled = "disabled"
    absolute = "absolute"
    relative = "relative"


class PatrolPresetConfig(FrigateBaseModel):
    """Configuration for a single patrol preset position."""

    name: str = Field(title="Preset name to move to.")
    dwell_time: int = Field(
        default=10,
        title="Seconds to stay at this position.",
        ge=1,
        le=300,
    )
    priority: int = Field(
        default=1,
        title="Base priority (higher = visited more often).",
        ge=1,
        le=10,
    )


class PtzPatrolConfig(FrigateBaseModel):
    """Configuration for AI-assisted PTZ patrolling."""

    enabled: bool = Field(default=False, title="Enable PTZ patrolling.")
    presets: list[PatrolPresetConfig] = Field(
        default_factory=list,
        title="List of preset positions to patrol.",
    )
    default_dwell_time: int = Field(
        default=10,
        title="Default seconds to stay at each position if not specified.",
        ge=1,
        le=300,
    )
    pause_on_motion: bool = Field(
        default=True,
        title="Pause patrol when motion is detected at current position.",
    )
    pause_on_detection: bool = Field(
        default=True,
        title="Pause patrol when an object is detected at current position.",
    )
    max_pause_time: int = Field(
        default=60,
        title="Maximum seconds to pause before resuming patrol.",
        ge=10,
        le=600,
    )
    ai_scene_analysis: bool = Field(
        default=False,
        title="Use AI to analyze scenes and adjust patrol behavior.",
    )
    activity_learning: bool = Field(
        default=True,
        title="Learn activity patterns to prioritize busy areas.",
    )
    schedule_enabled: bool = Field(
        default=False,
        title="Enable time-based patrol schedule.",
    )
    schedule_start: str = Field(
        default="00:00",
        title="Time to start patrol (HH:MM format).",
    )
    schedule_end: str = Field(
        default="23:59",
        title="Time to end patrol (HH:MM format).",
    )
    enabled_in_config: Optional[bool] = Field(
        default=None,
        title="Keep track of original state of patrol.",
    )


class PtzAutotrackConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable PTZ object autotracking.")
    calibrate_on_startup: bool = Field(
        default=False, title="Perform a camera calibration when Frigate starts."
    )
    zooming: ZoomingModeEnum = Field(
        default=ZoomingModeEnum.disabled, title="Autotracker zooming mode."
    )
    zoom_factor: float = Field(
        default=0.3,
        title="Zooming factor (0.1-0.75).",
        ge=0.1,
        le=0.75,
    )
    track: list[str] = Field(default=DEFAULT_TRACKED_OBJECTS, title="Objects to track.")
    required_zones: list[str] = Field(
        default_factory=list,
        title="List of required zones to be entered in order to begin autotracking.",
    )
    return_preset: str = Field(
        default="home",
        title="Name of camera preset to return to when object tracking is over.",
    )
    timeout: int = Field(
        default=10, title="Seconds to delay before returning to preset."
    )
    movement_weights: Optional[Union[str, list[str]]] = Field(
        default_factory=list,
        title="Internal value used for PTZ movements based on the speed of your camera's motor.",
    )
    enabled_in_config: Optional[bool] = Field(
        default=None, title="Keep track of original state of autotracking."
    )

    @field_validator("movement_weights", mode="before")
    @classmethod
    def validate_weights(cls, v):
        if v is None:
            return None

        if isinstance(v, str):
            weights = list(map(str, map(float, v.split(","))))
        elif isinstance(v, list):
            weights = [str(float(val)) for val in v]
        else:
            raise ValueError("Invalid type for movement_weights")

        if len(weights) != 6:
            raise ValueError(
                "movement_weights must have exactly 6 floats, remove this line from your config and run autotracking calibration"
            )

        return weights


class OnvifConfig(FrigateBaseModel):
    host: str = Field(default="", title="Onvif Host")
    port: int = Field(default=8000, title="Onvif Port")
    user: Optional[EnvString] = Field(default=None, title="Onvif Username")
    password: Optional[EnvString] = Field(default=None, title="Onvif Password")
    tls_insecure: bool = Field(default=False, title="Onvif Disable TLS verification")
    autotracking: PtzAutotrackConfig = Field(
        default_factory=PtzAutotrackConfig,
        title="PTZ auto tracking config.",
    )
    patrol: PtzPatrolConfig = Field(
        default_factory=PtzPatrolConfig,
        title="PTZ patrol config.",
    )
    ignore_time_mismatch: bool = Field(
        default=False,
        title="Onvif Ignore Time Synchronization Mismatch Between Camera and Server",
    )

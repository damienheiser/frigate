"""Camera geometry configuration for height and direction inference."""

from enum import Enum
from typing import Optional

from pydantic import Field

from ..base import FrigateBaseModel

__all__ = ["CameraGeometryConfig", "CameraOrientationEnum"]


class CameraOrientationEnum(str, Enum):
    """Camera mounting orientation."""

    horizontal = "horizontal"  # Standard horizontal mounting
    tilted_down = "tilted_down"  # Typical surveillance angle (15-45 degrees down)
    overhead = "overhead"  # Bird's eye view (60-90 degrees down)
    tilted_up = "tilted_up"  # Looking upward


class CameraGeometryConfig(FrigateBaseModel):
    """Configuration for camera geometry and perspective.

    These parameters can be manually set or auto-inferred from detections.
    Used to improve tracking accuracy, re-identification, and speed estimation.
    """

    # Auto-inference settings
    auto_calibrate: bool = Field(
        default=True,
        title="Enable auto-calibration.",
        description="Automatically infer camera geometry from person detections.",
    )
    calibration_min_samples: int = Field(
        default=50,
        title="Minimum samples for calibration.",
        description="Number of person detections needed before inferring geometry.",
        ge=10,
        le=500,
    )
    recalibrate_interval_hours: float = Field(
        default=24.0,
        title="Recalibration interval.",
        description="Hours between automatic recalibrations (0 = never recalibrate).",
        ge=0.0,
    )

    # Manual/inferred camera parameters
    mounting_height: Optional[float] = Field(
        default=None,
        title="Camera mounting height in meters.",
        description="Height of camera above ground. If None, will be inferred.",
        ge=0.5,
        le=50.0,
    )
    tilt_angle: Optional[float] = Field(
        default=None,
        title="Camera tilt angle in degrees.",
        description="Angle below horizontal (0=level, 90=straight down). If None, will be inferred.",
        ge=-30.0,
        le=90.0,
    )
    orientation: CameraOrientationEnum = Field(
        default=CameraOrientationEnum.tilted_down,
        title="Camera orientation.",
        description="General mounting orientation of the camera.",
    )

    # Reference measurements (for calibration accuracy)
    reference_person_height: float = Field(
        default=1.7,
        title="Reference person height in meters.",
        description="Average expected person height for calibration.",
        ge=1.0,
        le=2.5,
    )

    # Inferred values (read-only, set by calibration)
    vanishing_point_y: Optional[float] = Field(
        default=None,
        title="Vanishing point Y coordinate.",
        description="Normalized Y position (0-1) of the horizon/vanishing point.",
    )
    pixels_per_meter_at_center: Optional[float] = Field(
        default=None,
        title="Pixels per meter at frame center.",
        description="Estimated scale at the center of the frame.",
    )
    calibration_confidence: float = Field(
        default=0.0,
        title="Calibration confidence.",
        description="Confidence score of the inferred geometry (0-1).",
        ge=0.0,
        le=1.0,
    )
    last_calibration_time: Optional[float] = Field(
        default=None,
        title="Last calibration timestamp.",
        description="Unix timestamp of the last successful calibration.",
    )

"""Camera geometry calibration from person detections.

This module infers camera mounting height and tilt angle by analyzing
the relationship between person detections at different positions in the frame.

The key insight is that due to perspective, people closer to the camera
(lower in the frame) appear larger, while people farther away (higher
in the frame) appear smaller. By fitting a model to this relationship,
we can estimate the camera's viewing geometry.
"""

import logging
import math
import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy import stats

from frigate.config.camera.geometry import CameraGeometryConfig, CameraOrientationEnum

logger = logging.getLogger(__name__)


@dataclass
class PersonSample:
    """A single person detection sample for calibration."""

    y_bottom: float  # Normalized Y position of feet (0=top, 1=bottom)
    bbox_height: float  # Normalized height of bounding box
    confidence: float  # Detection confidence
    timestamp: float  # When detected


@dataclass
class CalibrationResult:
    """Result of camera geometry calibration."""

    vanishing_point_y: float  # Where objects converge (horizon)
    tilt_angle: float  # Degrees below horizontal
    mounting_height: float  # Estimated camera height in meters
    pixels_per_meter_at_center: float  # Scale at frame center
    confidence: float  # How confident we are in the result
    num_samples: int  # Number of samples used
    r_squared: float  # Goodness of fit


class GeometryCalibrator:
    """Calibrates camera geometry from person detections.

    Uses the pinhole camera model to relate apparent size to distance.
    For a person of known height h at distance d from camera:
        apparent_height = (focal_length * h) / d

    By analyzing multiple detections, we can estimate:
    - Vanishing point (where parallel lines converge)
    - Camera tilt angle
    - Camera mounting height
    """

    def __init__(
        self,
        config: CameraGeometryConfig,
        frame_height: int,
        frame_width: int,
    ):
        self.config = config
        self.frame_height = frame_height
        self.frame_width = frame_width

        # Store samples for calibration
        self.samples: list[PersonSample] = []
        self.max_samples = 500  # Keep recent samples

        # Calibration state
        self.last_calibration: Optional[CalibrationResult] = None
        self.calibration_count = 0

    def add_detection(
        self,
        bbox: tuple[int, int, int, int],  # x1, y1, x2, y2
        confidence: float,
        label: str = "person",
    ) -> None:
        """Add a person detection for calibration.

        Args:
            bbox: Bounding box coordinates (x1, y1, x2, y2)
            confidence: Detection confidence score
            label: Object label (should be 'person')
        """
        if label != "person":
            return

        if confidence < 0.7:  # Only use high-confidence detections
            return

        x1, y1, x2, y2 = bbox
        bbox_height = (y2 - y1) / self.frame_height
        y_bottom = y2 / self.frame_height

        # Filter out edge cases
        if bbox_height < 0.05 or bbox_height > 0.9:  # Too small or too large
            return
        if y_bottom < 0.1 or y_bottom > 0.98:  # Too close to edges
            return

        # Calculate aspect ratio to filter non-standing people
        bbox_width = (x2 - x1) / self.frame_width
        aspect_ratio = bbox_height / bbox_width if bbox_width > 0 else 0
        if aspect_ratio < 1.0 or aspect_ratio > 4.0:  # Not standing upright
            return

        sample = PersonSample(
            y_bottom=y_bottom,
            bbox_height=bbox_height,
            confidence=confidence,
            timestamp=time.time(),
        )
        self.samples.append(sample)

        # Keep only recent samples
        if len(self.samples) > self.max_samples:
            self.samples = self.samples[-self.max_samples :]

    def should_calibrate(self) -> bool:
        """Check if we should run calibration."""
        if not self.config.auto_calibrate:
            return False

        if len(self.samples) < self.config.calibration_min_samples:
            return False

        # Check recalibration interval
        if self.config.last_calibration_time is not None:
            hours_since = (
                time.time() - self.config.last_calibration_time
            ) / 3600
            if (
                self.config.recalibrate_interval_hours > 0
                and hours_since < self.config.recalibrate_interval_hours
            ):
                return False

        return True

    def calibrate(self) -> Optional[CalibrationResult]:
        """Run geometry calibration using collected samples.

        Uses linear regression on the relationship between Y position
        and inverse apparent height to estimate vanishing point.

        For a pinhole camera viewing a vertical object:
            1/apparent_height = (d/h) * (1/f)

        where d is distance, h is real height, f is focal length.
        Since d increases linearly with (vanishing_y - y_bottom):
            1/apparent_height ~ (vanishing_y - y_bottom)

        Returns:
            CalibrationResult or None if calibration failed
        """
        if len(self.samples) < self.config.calibration_min_samples:
            logger.debug(
                f"Not enough samples for calibration: {len(self.samples)}"
            )
            return None

        # Extract data from samples
        y_positions = np.array([s.y_bottom for s in self.samples])
        heights = np.array([s.bbox_height for s in self.samples])
        weights = np.array([s.confidence for s in self.samples])

        # Calculate inverse heights for linear model
        inv_heights = 1.0 / heights

        # Use weighted linear regression: inv_height = a * y_bottom + b
        # The vanishing point is where inv_height -> infinity, but practically
        # it's where our linear model intersects reasonable values

        try:
            # Perform weighted linear regression
            slope, intercept, r_value, p_value, std_err = stats.linregress(
                y_positions, inv_heights
            )

            r_squared = r_value ** 2

            # Validate the fit
            if r_squared < 0.3:  # Poor fit
                logger.debug(
                    f"Poor calibration fit: R² = {r_squared:.3f}"
                )
                return None

            if slope >= 0:  # Should be negative (larger objects at bottom)
                logger.debug("Invalid slope direction for perspective model")
                return None

            # Estimate vanishing point
            # When y_bottom approaches vanishing_y, objects become infinitely small
            # This is an extrapolation, so we use geometric constraints
            vanishing_y = self._estimate_vanishing_point(
                y_positions, heights, slope, intercept
            )

            # Estimate tilt angle from vanishing point
            # vanishing_y = 0.5 means camera is level
            # vanishing_y < 0.5 means camera is tilted down
            # vanishing_y > 0.5 means camera is tilted up
            tilt_angle = self._estimate_tilt_angle(vanishing_y)

            # Estimate mounting height using reference person height
            mounting_height = self._estimate_mounting_height(
                y_positions, heights, vanishing_y, tilt_angle
            )

            # Calculate pixels per meter at center
            center_y = 0.5
            center_height_norm = self._predict_height(
                center_y, slope, intercept
            )
            if center_height_norm > 0:
                pixels_per_meter = (
                    center_height_norm
                    * self.frame_height
                    / self.config.reference_person_height
                )
            else:
                pixels_per_meter = self.frame_height / 10  # Fallback

            # Calculate confidence based on fit quality and sample count
            sample_confidence = min(1.0, len(self.samples) / 200)
            confidence = (r_squared * 0.7 + sample_confidence * 0.3)

            result = CalibrationResult(
                vanishing_point_y=vanishing_y,
                tilt_angle=tilt_angle,
                mounting_height=mounting_height,
                pixels_per_meter_at_center=pixels_per_meter,
                confidence=confidence,
                num_samples=len(self.samples),
                r_squared=r_squared,
            )

            self.last_calibration = result
            self.calibration_count += 1

            logger.info(
                f"Camera geometry calibration complete: "
                f"tilt={tilt_angle:.1f}°, height={mounting_height:.1f}m, "
                f"confidence={confidence:.2f}"
            )

            return result

        except Exception as e:
            logger.error(f"Calibration failed: {e}")
            return None

    def _estimate_vanishing_point(
        self,
        y_positions: np.ndarray,
        heights: np.ndarray,
        slope: float,
        intercept: float,
    ) -> float:
        """Estimate vanishing point Y coordinate.

        The vanishing point is where objects would have zero apparent size.
        From our model: inv_height = slope * y + intercept
        When inv_height -> infinity (height -> 0):
            y_vanishing is extrapolated from the trend

        For a typical downward-tilted camera, vanishing point is above
        the frame (negative y in some coordinate systems).
        """
        # Find where the trend suggests objects become very small
        # Use the 95th percentile of predictions as reference
        min_observable_height = 0.02  # 2% of frame height

        # inv_height at vanishing would be very large
        # Solve: 1/min_observable_height = slope * y_vanish + intercept
        if abs(slope) > 1e-6:
            y_vanish = (1.0 / min_observable_height - intercept) / slope
        else:
            y_vanish = 0.0  # Default to top of frame

        # Clamp to reasonable range
        y_vanish = np.clip(y_vanish, -0.5, 0.8)

        return float(y_vanish)

    def _estimate_tilt_angle(self, vanishing_y: float) -> float:
        """Estimate camera tilt angle from vanishing point position.

        The relationship between vanishing point and tilt angle depends
        on field of view. For a typical ~60° vertical FOV:
        - vanishing_y = 0.5: camera is level (0° tilt)
        - vanishing_y = 0.0: camera tilted down ~30°
        - vanishing_y = -0.5: camera tilted down ~60°
        - vanishing_y = 1.0: camera tilted up ~30°
        """
        # Assume ~60° vertical field of view
        vfov = 60.0  # degrees
        half_vfov = vfov / 2.0

        # Map vanishing point to tilt angle
        # When vanishing is at center (0.5), tilt is 0
        # When vanishing is at top (0.0), tilt is half_vfov
        tilt = (0.5 - vanishing_y) * vfov

        # Clamp to reasonable range
        tilt = np.clip(tilt, -30.0, 90.0)

        return float(tilt)

    def _estimate_mounting_height(
        self,
        y_positions: np.ndarray,
        heights: np.ndarray,
        vanishing_y: float,
        tilt_angle: float,
    ) -> float:
        """Estimate camera mounting height.

        Using the pinhole camera model and known person height:
            h_camera = h_person * sin(tilt) * (d_to_ground / tan(angle_to_person))

        This is an approximation that assumes people are standing on a
        flat ground plane below the camera.
        """
        ref_height = self.config.reference_person_height

        # Find median relationship at bottom of frame
        bottom_samples = [
            (y, h) for y, h in zip(y_positions, heights) if y > 0.7
        ]

        if not bottom_samples:
            # Use all samples
            median_height = np.median(heights)
            median_y = np.median(y_positions)
        else:
            median_y = np.median([s[0] for s in bottom_samples])
            median_height = np.median([s[1] for s in bottom_samples])

        # Estimate distance from height ratio
        # apparent_height / frame_height = real_height / distance * f
        # Simplified: distance ~ real_height / (apparent_height * frame_ratio)
        frame_ratio = median_height  # Normalized height in frame

        if frame_ratio > 0 and tilt_angle > 5:
            # Use geometry: camera_height = distance * sin(tilt)
            # distance ~ ref_height / frame_ratio (simplified)
            estimated_distance = ref_height / frame_ratio * 2.0  # Factor for perspective
            camera_height = estimated_distance * math.sin(math.radians(tilt_angle))
            camera_height = np.clip(camera_height, 1.5, 15.0)
        else:
            # Fallback to typical surveillance camera height
            camera_height = 3.0

        return float(camera_height)

    def _predict_height(
        self, y_position: float, slope: float, intercept: float
    ) -> float:
        """Predict normalized height at a given Y position."""
        inv_height = slope * y_position + intercept
        if inv_height > 0:
            return 1.0 / inv_height
        return 0.0

    def apply_to_config(self, result: CalibrationResult) -> None:
        """Apply calibration result to config."""
        self.config.vanishing_point_y = result.vanishing_point_y
        self.config.tilt_angle = result.tilt_angle
        self.config.mounting_height = result.mounting_height
        self.config.pixels_per_meter_at_center = result.pixels_per_meter_at_center
        self.config.calibration_confidence = result.confidence
        self.config.last_calibration_time = time.time()

        # Update orientation based on tilt
        if result.tilt_angle > 60:
            self.config.orientation = CameraOrientationEnum.overhead
        elif result.tilt_angle > 10:
            self.config.orientation = CameraOrientationEnum.tilted_down
        elif result.tilt_angle > -10:
            self.config.orientation = CameraOrientationEnum.horizontal
        else:
            self.config.orientation = CameraOrientationEnum.tilted_up

    def get_scale_at_position(
        self, y_normalized: float
    ) -> float:
        """Get the scale factor (pixels per meter) at a given Y position.

        This allows adjusting object size expectations based on perspective.
        Useful for re-identification and tracking.

        Args:
            y_normalized: Normalized Y position (0=top, 1=bottom)

        Returns:
            Estimated pixels per meter at that position
        """
        if self.config.pixels_per_meter_at_center is None:
            return self.frame_height / 10  # Fallback

        if self.config.vanishing_point_y is None:
            return self.config.pixels_per_meter_at_center

        # Scale changes with distance from vanishing point
        vanish_y = self.config.vanishing_point_y
        center_y = 0.5

        # Distance from vanishing point
        dist_center = abs(center_y - vanish_y)
        dist_position = abs(y_normalized - vanish_y)

        if dist_center > 0.01:
            scale_ratio = dist_position / dist_center
            return self.config.pixels_per_meter_at_center * scale_ratio
        else:
            return self.config.pixels_per_meter_at_center

    def get_real_world_height(
        self,
        bbox_height_pixels: int,
        y_position: float,
    ) -> float:
        """Estimate real-world height of an object.

        Args:
            bbox_height_pixels: Height of bounding box in pixels
            y_position: Normalized Y position of object bottom

        Returns:
            Estimated real-world height in meters
        """
        scale = self.get_scale_at_position(y_position)
        if scale > 0:
            return bbox_height_pixels / scale
        return 0.0

    def clear_samples(self) -> None:
        """Clear all collected samples."""
        self.samples.clear()

    def get_stats(self) -> dict:
        """Get calibration statistics."""
        return {
            "num_samples": len(self.samples),
            "calibration_count": self.calibration_count,
            "last_result": (
                {
                    "vanishing_point_y": self.last_calibration.vanishing_point_y,
                    "tilt_angle": self.last_calibration.tilt_angle,
                    "mounting_height": self.last_calibration.mounting_height,
                    "confidence": self.last_calibration.confidence,
                    "r_squared": self.last_calibration.r_squared,
                }
                if self.last_calibration
                else None
            ),
            "config": {
                "auto_calibrate": self.config.auto_calibrate,
                "tilt_angle": self.config.tilt_angle,
                "mounting_height": self.config.mounting_height,
                "orientation": self.config.orientation.value,
                "calibration_confidence": self.config.calibration_confidence,
            },
        }

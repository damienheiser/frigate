from enum import Enum
from typing import Dict, List, Optional

from pydantic import ConfigDict, Field

from .base import FrigateBaseModel

__all__ = [
    "CameraFaceRecognitionConfig",
    "CameraLicensePlateRecognitionConfig",
    "CameraAudioTranscriptionConfig",
    "FaceRecognitionConfig",
    "SemanticSearchConfig",
    "CameraSemanticSearchConfig",
    "LicensePlateRecognitionConfig",
    "CrossCameraReIdConfig",
    "PersistentIdentityConfig",
]


class SemanticSearchModelEnum(str, Enum):
    jinav1 = "jinav1"
    jinav2 = "jinav2"


class EnrichmentsDeviceEnum(str, Enum):
    GPU = "GPU"
    CPU = "CPU"


class TriggerType(str, Enum):
    THUMBNAIL = "thumbnail"
    DESCRIPTION = "description"


class TriggerAction(str, Enum):
    NOTIFICATION = "notification"
    SUB_LABEL = "sub_label"
    ATTRIBUTE = "attribute"


class ObjectClassificationType(str, Enum):
    sub_label = "sub_label"
    attribute = "attribute"


class AudioTranscriptionConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable audio transcription.")
    language: str = Field(
        default="en",
        title="Language abbreviation to use for audio event transcription/translation.",
    )
    device: Optional[EnrichmentsDeviceEnum] = Field(
        default=EnrichmentsDeviceEnum.CPU,
        title="The device used for audio transcription.",
    )
    model_size: str = Field(
        default="small", title="The size of the embeddings model used."
    )
    live_enabled: Optional[bool] = Field(
        default=False, title="Enable live transcriptions."
    )


class BirdClassificationConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable bird classification.")
    threshold: float = Field(
        default=0.9,
        title="Minimum classification score required to be considered a match.",
        gt=0.0,
        le=1.0,
    )


class CustomClassificationStateCameraConfig(FrigateBaseModel):
    crop: list[float, float, float, float] = Field(
        title="Crop of image frame on this camera to run classification on."
    )


class CustomClassificationStateConfig(FrigateBaseModel):
    cameras: Dict[str, CustomClassificationStateCameraConfig] = Field(
        title="Cameras to run classification on."
    )
    motion: bool = Field(
        default=False,
        title="If classification should be run when motion is detected in the crop.",
    )
    interval: int | None = Field(
        default=None,
        title="Interval to run classification on in seconds.",
        gt=0,
    )


class CustomClassificationObjectConfig(FrigateBaseModel):
    objects: list[str] = Field(title="Object types to classify.")
    classification_type: ObjectClassificationType = Field(
        default=ObjectClassificationType.sub_label,
        title="Type of classification that is applied.",
    )


class CustomClassificationConfig(FrigateBaseModel):
    enabled: bool = Field(default=True, title="Enable running the model.")
    name: str | None = Field(default=None, title="Name of classification model.")
    threshold: float = Field(
        default=0.8, title="Classification score threshold to change the state."
    )
    save_attempts: int | None = Field(
        default=None,
        title="Number of classification attempts to save in the recent classifications tab. If not specified, defaults to 200 for object classification and 100 for state classification.",
        ge=0,
    )
    object_config: CustomClassificationObjectConfig | None = Field(default=None)
    state_config: CustomClassificationStateConfig | None = Field(default=None)


class ClassificationConfig(FrigateBaseModel):
    bird: BirdClassificationConfig = Field(
        default_factory=BirdClassificationConfig, title="Bird classification config."
    )
    custom: Dict[str, CustomClassificationConfig] = Field(
        default={}, title="Custom Classification Model Configs."
    )


class SemanticSearchConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable semantic search.")
    reindex: Optional[bool] = Field(
        default=False, title="Reindex all tracked objects on startup."
    )
    model: Optional[SemanticSearchModelEnum] = Field(
        default=SemanticSearchModelEnum.jinav1,
        title="The CLIP model to use for semantic search.",
    )
    model_size: str = Field(
        default="small", title="The size of the embeddings model used."
    )
    device: Optional[str] = Field(
        default=None,
        title="The device key to use for semantic search.",
        description="This is an override, to target a specific device. See https://onnxruntime.ai/docs/execution-providers/ for more information",
    )


class TriggerConfig(FrigateBaseModel):
    friendly_name: Optional[str] = Field(
        None, title="Trigger friendly name used in the Frigate UI."
    )
    enabled: bool = Field(default=True, title="Enable this trigger")
    type: TriggerType = Field(default=TriggerType.DESCRIPTION, title="Type of trigger")
    data: str = Field(title="Trigger content (text phrase or image ID)")
    threshold: float = Field(
        title="Confidence score required to run the trigger",
        default=0.8,
        gt=0.0,
        le=1.0,
    )
    actions: List[TriggerAction] = Field(
        default=[], title="Actions to perform when trigger is matched"
    )

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class CameraSemanticSearchConfig(FrigateBaseModel):
    triggers: Dict[str, TriggerConfig] = Field(
        default={},
        title="Trigger actions on tracked objects that match existing thumbnails or descriptions",
    )

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class FaceRecognitionConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable face recognition.")
    model_size: str = Field(
        default="small", title="The size of the embeddings model used."
    )
    unknown_score: float = Field(
        title="Minimum face distance score required to be marked as a potential match.",
        default=0.8,
        gt=0.0,
        le=1.0,
    )
    detection_threshold: float = Field(
        default=0.7,
        title="Minimum face detection score required to be considered a face.",
        gt=0.0,
        le=1.0,
    )
    recognition_threshold: float = Field(
        default=0.9,
        title="Minimum face distance score required to be considered a match.",
        gt=0.0,
        le=1.0,
    )
    min_area: int = Field(
        default=750, title="Min area of face box to consider running face recognition."
    )
    min_faces: int = Field(
        default=1,
        gt=0,
        le=6,
        title="Min face recognitions for the sub label to be applied to the person object.",
    )
    save_attempts: int = Field(
        default=200,
        ge=0,
        title="Number of face attempts to save in the recent recognitions tab.",
    )
    blur_confidence_filter: bool = Field(
        default=True, title="Apply blur quality filter to face confidence."
    )
    device: Optional[str] = Field(
        default=None,
        title="The device key to use for face recognition.",
        description="This is an override, to target a specific device. See https://onnxruntime.ai/docs/execution-providers/ for more information",
    )
    # Auto-add unknown faces configuration
    auto_add_enabled: bool = Field(
        default=False,
        title="Automatically add recurring unknown faces to the library.",
        description="When enabled, unknown faces that appear frequently with consistent embeddings will be auto-registered.",
    )
    auto_add_min_samples: int = Field(
        default=5,
        title="Minimum face samples required before auto-adding.",
        description="The number of high-quality face samples needed from a cluster before creating a new identity.",
        ge=3,
        le=20,
    )
    auto_add_similarity: float = Field(
        default=0.85,
        title="Minimum similarity for clustering unknown faces.",
        description="Faces must have at least this cosine similarity to be considered the same unknown person.",
        gt=0.5,
        le=1.0,
    )
    auto_add_max_unknowns: int = Field(
        default=10,
        title="Maximum unknown identities to track simultaneously.",
        description="Limits memory usage by capping the number of unknown person clusters tracked.",
        ge=1,
        le=50,
    )
    auto_add_name_prefix: str = Field(
        default="person",
        title="Prefix for auto-generated identity names.",
        description="New identities will be named '{prefix}_{number}', e.g., 'person_001'.",
    )


class CameraFaceRecognitionConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable face recognition.")
    min_area: int = Field(
        default=750, title="Min area of face box to consider running face recognition."
    )

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class ReplaceRule(FrigateBaseModel):
    pattern: str = Field(..., title="Regex pattern to match.")
    replacement: str = Field(
        ..., title="Replacement string (supports backrefs like '\\1')."
    )


class LicensePlateRecognitionConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable license plate recognition.")
    model_size: str = Field(
        default="small", title="The size of the embeddings model used."
    )
    detection_threshold: float = Field(
        default=0.7,
        title="License plate object confidence score required to begin running recognition.",
        gt=0.0,
        le=1.0,
    )
    min_area: int = Field(
        default=1000,
        title="Minimum area of license plate to begin running recognition.",
    )
    recognition_threshold: float = Field(
        default=0.9,
        title="Recognition confidence score required to add the plate to the object as a sub label.",
        gt=0.0,
        le=1.0,
    )
    min_plate_length: int = Field(
        default=4,
        title="Minimum number of characters a license plate must have to be added to the object as a sub label.",
    )
    format: Optional[str] = Field(
        default=None,
        title="Regular expression for the expected format of license plate.",
    )
    match_distance: int = Field(
        default=1,
        title="Allow this number of missing/incorrect characters to still cause a detected plate to match a known plate.",
        ge=0,
    )
    known_plates: Optional[Dict[str, List[str]]] = Field(
        default={}, title="Known plates to track (strings or regular expressions)."
    )
    enhancement: int = Field(
        default=0,
        title="Amount of contrast adjustment and denoising to apply to license plate images before recognition.",
        ge=0,
        le=10,
    )
    debug_save_plates: bool = Field(
        default=False,
        title="Save plates captured for LPR for debugging purposes.",
    )
    device: Optional[str] = Field(
        default=None,
        title="The device key to use for LPR.",
        description="This is an override, to target a specific device. See https://onnxruntime.ai/docs/execution-providers/ for more information",
    )
    replace_rules: List[ReplaceRule] = Field(
        default_factory=list,
        title="List of regex replacement rules for normalizing detected plates. Each rule has 'pattern' and 'replacement'.",
    )


class CameraLicensePlateRecognitionConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable license plate recognition.")
    expire_time: int = Field(
        default=3,
        title="Expire plates not seen after number of seconds (for dedicated LPR cameras only).",
        gt=0,
    )
    min_area: int = Field(
        default=1000,
        title="Minimum area of license plate to begin running recognition.",
    )
    enhancement: int = Field(
        default=0,
        title="Amount of contrast adjustment and denoising to apply to license plate images before recognition.",
        ge=0,
        le=10,
    )

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class CameraAudioTranscriptionConfig(FrigateBaseModel):
    enabled: bool = Field(default=False, title="Enable audio transcription.")
    enabled_in_config: Optional[bool] = Field(
        default=None, title="Keep track of original state of audio transcription."
    )
    live_enabled: Optional[bool] = Field(
        default=False, title="Enable live transcriptions."
    )

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class CrossCameraReIdConfig(FrigateBaseModel):
    """Configuration for cross-camera object re-identification."""

    enabled: bool = Field(
        default=False,
        title="Enable cross-camera re-identification.",
        description="Track the same object (person, car, etc.) as it moves between camera views.",
    )
    similarity_threshold: float = Field(
        default=0.65,
        title="Similarity threshold for matching.",
        description="Minimum similarity score (0-1) required to consider two detections as the same object. Higher = stricter matching.",
        gt=0.0,
        le=1.0,
    )
    max_time_gap: int = Field(
        default=300,
        title="Maximum time gap in seconds.",
        description="Maximum time difference between events to consider them as the same object.",
        ge=10,
        le=3600,
    )
    labels: List[str] = Field(
        default=["person", "car", "motorcycle", "bicycle", "dog", "cat"],
        title="Labels to track across cameras.",
        description="Object types to perform cross-camera re-identification on.",
    )
    require_sub_label_match: bool = Field(
        default=True,
        title="Require sub-label match when present.",
        description="If both events have sub-labels (face name, license plate), require them to match.",
    )


class PersistentIdentityConfig(FrigateBaseModel):
    """Configuration for persistent identity tracking across time.

    This feature tracks recurring visitors (people, vehicles, etc.) across
    multiple detection sessions, even across days or weeks. It maintains
    a library of known identities with their visual embeddings and allows
    linking new detections to previously seen individuals.
    """

    enabled: bool = Field(
        default=False,
        title="Enable persistent identity tracking.",
        description="Track recurring visitors across detection sessions over time.",
    )
    similarity_threshold: float = Field(
        default=0.70,
        title="Similarity threshold for identity matching.",
        description="Minimum similarity score (0-1) to match a detection to an existing identity. Higher = stricter matching.",
        gt=0.0,
        le=1.0,
    )
    min_sightings_to_confirm: int = Field(
        default=3,
        title="Minimum sightings to confirm identity.",
        description="Number of consistent sightings required before an identity is considered confirmed.",
        ge=1,
        le=20,
    )
    labels: List[str] = Field(
        default=["person"],
        title="Labels to track as persistent identities.",
        description="Object types to perform persistent identity tracking on. Typically 'person' works best.",
    )
    merge_threshold: float = Field(
        default=0.85,
        title="Automatic merge threshold.",
        description="Similarity threshold above which two identities may be auto-merged. Set to 1.0 to disable auto-merge.",
        gt=0.0,
        le=1.0,
    )
    retention_days: int = Field(
        default=90,
        title="Identity retention period in days.",
        description="How long to keep identity records without new sightings. Set to 0 for indefinite retention.",
        ge=0,
    )
    max_identities: int = Field(
        default=1000,
        title="Maximum number of identities to track.",
        description="Limit on total identities stored. Oldest inactive identities are removed when limit is reached.",
        ge=10,
        le=100000,
    )

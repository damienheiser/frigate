from peewee import (
    BlobField,
    BooleanField,
    CharField,
    CompositeKey,
    DateTimeField,
    FloatField,
    ForeignKeyField,
    IntegerField,
    Model,
    TextField,
)
from playhouse.sqlite_ext import JSONField


class Event(Model):
    id = CharField(null=False, primary_key=True, max_length=30)
    label = CharField(index=True, max_length=20)
    sub_label = CharField(max_length=100, null=True)
    camera = CharField(index=True, max_length=20)
    start_time = DateTimeField()
    end_time = DateTimeField()
    top_score = (
        FloatField()
    )  # TODO remove when columns can be dropped without rebuilding table
    score = (
        FloatField()
    )  # TODO remove when columns can be dropped without rebuilding table
    false_positive = BooleanField()
    zones = JSONField()
    thumbnail = TextField()
    has_clip = BooleanField(default=True)
    has_snapshot = BooleanField(default=True)
    region = (
        JSONField()
    )  # TODO remove when columns can be dropped without rebuilding table
    box = (
        JSONField()
    )  # TODO remove when columns can be dropped without rebuilding table
    area = (
        IntegerField()
    )  # TODO remove when columns can be dropped without rebuilding table
    retain_indefinitely = BooleanField(default=False)
    ratio = FloatField(
        default=1.0
    )  # TODO remove when columns can be dropped without rebuilding table
    plus_id = CharField(max_length=30)
    model_hash = CharField(max_length=32)
    detector_type = CharField(max_length=32)
    model_type = CharField(max_length=32)
    data = JSONField()  # ex: tracked object box, region, etc.


class Timeline(Model):
    timestamp = DateTimeField()
    camera = CharField(index=True, max_length=20)
    source = CharField(index=True, max_length=20)  # ex: tracked object, audio, external
    source_id = CharField(index=True, max_length=30)
    class_type = CharField(max_length=50)  # ex: entered_zone, audio_heard
    data = JSONField()  # ex: tracked object id, region, box, etc.


class Regions(Model):
    camera = CharField(null=False, primary_key=True, max_length=20)
    grid = JSONField()  # json blob of grid
    last_update = DateTimeField()


class Recordings(Model):
    id = CharField(null=False, primary_key=True, max_length=30)
    camera = CharField(index=True, max_length=20)
    path = CharField(unique=True)
    start_time = DateTimeField()
    end_time = DateTimeField()
    duration = FloatField()
    motion = IntegerField(null=True)
    objects = IntegerField(null=True)
    dBFS = IntegerField(null=True)
    segment_size = FloatField(default=0)  # this should be stored as MB
    regions = IntegerField(null=True)


class Export(Model):
    id = CharField(null=False, primary_key=True, max_length=30)
    camera = CharField(index=True, max_length=20)
    name = CharField(index=True, max_length=100)
    date = DateTimeField()
    video_path = CharField(unique=True)
    thumb_path = CharField(unique=True)
    in_progress = BooleanField()


class ReviewSegment(Model):
    id = CharField(null=False, primary_key=True, max_length=30)
    camera = CharField(index=True, max_length=20)
    start_time = DateTimeField()
    end_time = DateTimeField()
    severity = CharField(max_length=30)  # alert, detection
    thumb_path = CharField(unique=True)
    data = JSONField()  # additional data about detection like list of labels, zone, areas of significant motion


class UserReviewStatus(Model):
    user_id = CharField(max_length=30)
    review_segment = ForeignKeyField(ReviewSegment, backref="user_reviews")
    has_been_reviewed = BooleanField(default=False)

    class Meta:
        indexes = ((("user_id", "review_segment"), True),)


class Previews(Model):
    id = CharField(null=False, primary_key=True, max_length=30)
    camera = CharField(index=True, max_length=20)
    path = CharField(unique=True)
    start_time = DateTimeField()
    end_time = DateTimeField()
    duration = FloatField()


# Used for temporary table in record/cleanup.py
class RecordingsToDelete(Model):
    id = CharField(null=False, primary_key=False, max_length=30)

    class Meta:
        temporary = True


class User(Model):
    username = CharField(null=False, primary_key=True, max_length=30)
    role = CharField(
        max_length=20,
        default="admin",
    )
    password_hash = CharField(null=False, max_length=120)
    password_changed_at = DateTimeField(null=True)
    notification_tokens = JSONField()

    @classmethod
    def get_allowed_cameras(
        cls, role: str, roles_dict: dict[str, list[str]], all_camera_names: set[str]
    ) -> list[str]:
        if role not in roles_dict:
            return []  # Invalid role grants no access
        allowed = roles_dict[role]
        if not allowed:  # Empty list means all cameras
            return list(all_camera_names)

        return [cam for cam in allowed if cam in all_camera_names]


class Trigger(Model):
    camera = CharField(max_length=20)
    name = CharField()
    type = CharField(max_length=10)
    data = TextField()
    threshold = FloatField()
    model = CharField(max_length=30)
    embedding = BlobField()
    triggering_event_id = CharField(max_length=30)
    last_triggered = DateTimeField()

    class Meta:
        primary_key = CompositeKey("camera", "name")


class TelegramSync(Model):
    """Tracks media uploaded to Telegram for cloud storage."""

    id = CharField(max_length=50)  # event_id or recording_id
    media_type = CharField(max_length=20)  # clip, snapshot, thumbnail
    telegram_message_id = IntegerField()  # Telegram message ID
    telegram_file_id = CharField(max_length=100)  # Telegram file_id for retrieval
    uploaded_at = DateTimeField()
    file_size = IntegerField()  # Bytes
    camera = CharField(index=True, max_length=20)

    class Meta:
        primary_key = CompositeKey("id", "media_type")


class TelegramCache(Model):
    """Tracks local cache metadata for Telegram files."""

    telegram_file_id = CharField(max_length=100, primary_key=True)
    local_path = CharField(unique=True)
    last_accessed = DateTimeField(index=True)
    file_size = IntegerField()
    prefetched = BooleanField(default=False)


class PersistentIdentity(Model):
    """Tracks persistent identities for recurring visitors across time.

    This model stores identity information for objects (primarily people)
    that are seen multiple times, even across different sessions or days.
    """

    id = CharField(null=False, primary_key=True, max_length=50)  # identity-{label}-{timestamp}-{counter}
    label = CharField(index=True, max_length=20)  # person, car, etc.
    display_name = CharField(max_length=100, null=True)  # User-assigned name
    created_at = DateTimeField()
    last_seen = DateTimeField(index=True)
    first_camera = CharField(max_length=20)  # Where first detected
    sighting_count = IntegerField(default=1)  # How many times seen
    confidence = FloatField(default=0.5)  # Identity confidence score
    embedding = BlobField(null=True)  # Mean embedding vector for matching
    data = JSONField()  # Additional metadata: thumbnail, attributes, etc.
    # data fields:
    # - representative_event_id: Best event for this identity
    # - thumbnail_b64: Best thumbnail image
    # - recent_event_ids: List of recent event IDs
    # - cameras_seen: List of cameras where seen
    # - attributes: Any detected attributes (clothing, etc.)
    # - face_name: If linked to a face recognition identity
    is_known = BooleanField(default=False)  # True if user has confirmed/named
    merged_into = CharField(max_length=50, null=True)  # If merged with another identity


class IdentitySighting(Model):
    """Records each time a persistent identity is seen."""

    identity = ForeignKeyField(PersistentIdentity, backref="sightings", on_delete="CASCADE")
    event_id = CharField(max_length=30, index=True)
    camera = CharField(max_length=20, index=True)
    timestamp = DateTimeField(index=True)
    confidence = FloatField()  # Match confidence for this sighting
    embedding_distance = FloatField(null=True)  # How close to mean embedding

    class Meta:
        indexes = ((("identity", "event_id"), True),)  # Unique constraint

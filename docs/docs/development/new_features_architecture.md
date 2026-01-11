# New Features Architecture Guide

This document provides technical documentation for developers working on Frigate's new features: Telegram Storage, Cross-Camera Re-ID, Persistent Identity, HTTP PTZ, PTZ Patrol, and Camera Discovery.

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           Frigate Application                            │
│                                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │ Detection    │  │ Embeddings   │  │ PTZ Control  │  │ Integrations │ │
│  │ Pipeline     │  │ Maintainer   │  │              │  │              │ │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘ │
│         │                 │                 │                 │          │
│         │    ┌────────────┴────────────┐    │                 │          │
│         │    │                         │    │                 │          │
│         ▼    ▼                         ▼    ▼                 ▼          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │Cross-Camera  │  │ Persistent   │  │ PTZ Patrol   │  │  Telegram    │ │
│  │Re-ID Matcher │  │ Identity     │  │ Controller   │  │  Uploader    │ │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘ │
│                                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │ HTTP PTZ     │  │ Network      │  │ ONVIF Probe  │  │  Stream      │ │
│  │ Controller   │  │ Scanner      │  │              │  │  Tester      │ │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘ │
└─────────────────────────────────────────────────────────────────────────┘
```

## Module Structure

### 1. Telegram Cloud Storage

**Location**: `frigate/integrations/`

```
frigate/integrations/
├── __init__.py
├── telegram.py           # TelegramClient - Bot API client
├── telegram_uploader.py  # TelegramUploadWorker - Background upload
└── telegram_cache.py     # TelegramCacheManager - LRU cache
```

**Configuration**: `frigate/config/telegram.py`

**Database Models**: `frigate/models.py`
- `TelegramSync` - Tracks uploaded media
- `TelegramCache` - Cache metadata

**Key Classes**:

```python
class TelegramClient:
    """Synchronous Bot API client with retry logic."""

    def send_photo(self, photo: bytes, caption: str) -> TelegramResponse
    def send_video(self, video_path: str, caption: str) -> TelegramResponse
    def send_document(self, file_path: str, caption: str) -> TelegramResponse
    def get_file(self, file_id: str) -> Optional[bytes]
    def delete_message(self, message_id: int) -> bool

    @staticmethod
    def format_caption(...) -> str  # Hashtag-based searchable captions

class TelegramUploadWorker:
    """Background worker processing upload queue."""

    def start(self) -> None
    def stop(self) -> None
    async def process_event(self, event: Event) -> None
    async def upload_worker(self) -> None  # Main loop

class TelegramCacheManager:
    """LRU cache with prefetch support."""

    async def get_media(self, file_id: str) -> str  # Returns local path
    async def prefetch_for_playback(self, camera: str, timestamp: float)
    async def cleanup_cache(self) -> None
```

**Integration Points**:
- `frigate/events/maintainer.py` - Hook into event completion
- `frigate/api/media.py` - Fallback retrieval from Telegram

### 2. Cross-Camera Re-Identification

**Location**: `frigate/track/cross_camera_reid.py`

**Configuration**: `frigate/config/classification.py` → `CrossCameraReIdConfig`

**Key Classes**:

```python
@dataclass
class CrossCameraMatch:
    """Represents a match between two events."""
    source_event_id: str
    matched_event_id: str
    matched_camera: str
    similarity_score: float
    time_gap_seconds: float
    match_type: str  # "visual" or "sub_label"

class CrossCameraReIdMatcher:
    """Main matcher using embedding similarity."""

    def __init__(self, config, db, embeddings_context)
    def process_event_end(self, event: Event, camera: str) -> Optional[str]
    # Internal methods:
    def _find_similar_events(self, event, camera) -> list[CrossCameraMatch]
    def _generate_cross_camera_id(self, label: str) -> str
    def _update_event_cross_camera_data(self, event_id, xc_id, matches)
```

**Algorithm**:
1. Event ends → Get thumbnail embedding
2. Query `vec_thumbnails` for similar embeddings
3. Filter: different camera, same label, within time gap
4. Calculate similarity score (1 - cosine distance)
5. Link events with shared `cross_camera_id`

**Data Flow**:
```
Event End → EmbeddingsMaintainer → CrossCameraReIdMatcher
                                           │
                                           ▼
                                   Query vec_thumbnails
                                           │
                                           ▼
                                   Filter candidates
                                           │
                                           ▼
                                   Update Event.data
```

### 3. Persistent Identity Tracking

**Location**: `frigate/track/persistent_identity.py`

**Configuration**: `frigate/config/classification.py` → `PersistentIdentityConfig`

**Database Models**: `frigate/models.py`
- `PersistentIdentity` - Identity records
- `IdentitySighting` - Individual sighting records

**Key Classes**:

```python
class PersistentIdentityTracker:
    """Tracks recurring visitors across time."""

    def __init__(self, config, db, embeddings_context)

    # Main entry point
    def process_event_end(self, event: Event, camera: str) -> Optional[str]

    # Identity management
    def merge_identities(self, source_id: str, target_id: str) -> bool
    def set_display_name(self, identity_id: str, name: str) -> bool
    def delete_identity(self, identity_id: str) -> bool

    # Queries
    def get_identity(self, identity_id: str) -> Optional[dict]
    def get_identity_sightings(self, identity_id: str, limit: int) -> list[dict]
    def list_identities(self, label, is_known, limit) -> list[dict]

    # Internal
    def _find_matching_identity(self, embedding, label) -> Optional[tuple]
    def _create_identity(self, event, embedding) -> PersistentIdentity
    def _update_identity_embedding(self, identity, new_embedding)  # Running mean
    def _cosine_distance(self, a, b) -> float
```

**Embedding Update Algorithm** (Running Mean):
```python
def _update_identity_embedding(self, identity, new_embedding):
    old = self._blob_to_embedding(identity.embedding)
    n = identity.sighting_count
    updated = old + (new_embedding - old) / (n + 1)
    identity.embedding = self._embedding_to_blob(updated)
```

### 4. HTTP PTZ Control

**Location**: `frigate/ptz/http_ptz.py`

**Configuration**: `frigate/config/camera/http_ptz.py`

**Key Classes**:

```python
class HttpPtzProtocolEnum(str, Enum):
    hikvision = "hikvision"
    dahua = "dahua"
    reolink = "reolink"
    generic = "generic"

class HttpPtzCommandEnum(str, Enum):
    init = "init"
    move_up = "move_up"
    # ... other commands

class HttpPtzController:
    """Async HTTP-based PTZ control."""

    def __init__(self, config, ptz_metrics)

    # Main interface
    def handle_command(self, camera: str, command: str, param: str = "")
    async def handle_command_async(self, camera: str, command, param)

    # Protocol implementations
    async def _hikvision_move_relative(self, camera, pan, tilt, zoom)
    async def _hikvision_move_continuous(self, camera, pan, tilt, zoom)
    async def _hikvision_preset(self, camera, preset)
    async def _dahua_move_continuous(self, camera, pan, tilt, zoom)
    # ... similar for dahua, reolink, generic

    # Unified handlers
    async def _handle_stop(self, camera, protocol)
    async def _handle_preset(self, camera, protocol, preset)
    async def _handle_move_relative(self, camera, protocol, pan, tilt, zoom)
    async def _handle_move(self, camera, protocol, command)
    async def _handle_zoom(self, camera, protocol, command)
```

**Threading Model**:
```python
# HTTP PTZ runs async operations in a dedicated event loop thread
self.loop = asyncio.new_event_loop()
self.loop_thread = threading.Thread(target=self._run_event_loop, daemon=True)

def handle_command(self, camera, command, param):
    future = asyncio.run_coroutine_threadsafe(
        self.handle_command_async(camera, command, param),
        self.loop
    )
    future.result(timeout=10)
```

### 5. PTZ Patrol Controller

**Location**: `frigate/ptz/patrol.py`

**Configuration**: `frigate/config/camera/onvif.py` → `PtzPatrolConfig`, `PatrolPresetConfig`

**Key Classes**:

```python
class PatrolState(str, Enum):
    IDLE = "idle"
    MOVING = "moving"
    DWELLING = "dwelling"
    PAUSED_MOTION = "paused_motion"
    PAUSED_DETECTION = "paused_detection"
    PAUSED_AUTOTRACK = "paused_autotrack"

@dataclass
class PresetActivity:
    """Activity statistics for a preset."""
    name: str
    visit_count: int = 0
    motion_events: int = 0
    detection_events: int = 0
    activity_score: float = 1.0

    def update_activity_score(self):
        event_rate = (self.motion_events + self.detection_events * 2) / self.visit_count
        self.activity_score = max(0.5, min(2.0, 0.5 + event_rate * 0.3))

@dataclass
class PatrolCameraState:
    """State for a single camera's patrol."""
    camera: str
    config: PtzPatrolConfig
    state: PatrolState
    current_preset_index: int
    dwell_start_time: float
    preset_activities: dict[str, PresetActivity]

class PtzPatrolController:
    """Manages patrol for all cameras."""

    def __init__(self, config, ptz_metrics, dispatcher)

    # State queries
    def is_patrol_enabled(self, camera: str) -> bool
    def is_within_schedule(self, camera: str) -> bool
    def get_state(self, camera: str) -> Optional[PatrolState]
    def get_current_preset(self, camera: str) -> Optional[str]

    # Notifications from autotracker
    def notify_autotrack_active(self, camera: str, active: bool)
    def notify_motion(self, camera: str, detected: bool)
    def notify_detection(self, camera: str, detected: bool, label: str)

    # Main processing (called from autotracker maintenance)
    def process_camera(self, camera, autotrack_active, has_motion,
                       has_detection, move_callback) -> Optional[str]

    # Status
    def get_status(self, camera: str) -> dict
    def get_all_status(self) -> dict
    def reset_activity_stats(self, camera: str) -> bool
```

**State Machine**:
```
IDLE ──────────────▶ MOVING ──────────────▶ DWELLING
  │                     │                       │
  │ schedule start      │ move complete         │ dwell complete
  │                     │                       │
  │                     ▼                       ▼
  │               PAUSED_AUTOTRACK         MOVING (next)
  │                     │                       │
  │ autotrack ends      │                 detection/motion
  │                     ▼                       ▼
  └◀───────────────────DWELLING ◀───────── PAUSED_*
```

### 6. Camera Discovery

**Location**: `frigate/discovery/`

```
frigate/discovery/
├── __init__.py
├── network_scanner.py  # WS-Discovery + port scanning
├── onvif_probe.py      # Detailed ONVIF interrogation
├── stream_tester.py    # Stream validation with ffprobe
└── brand_detector.py   # HTTP-based brand detection
```

**Key Classes**:

```python
@dataclass
class DiscoveredDevice:
    ip: str
    port: int = 80
    manufacturer: Optional[str] = None
    model: Optional[str] = None
    protocols: list[str] = field(default_factory=list)
    onvif_port: Optional[int] = None
    rtsp_port: Optional[int] = None

class NetworkCameraScanner:
    """Network discovery via WS-Discovery and port scanning."""

    async def discover_all(self, timeout, scan_ports, subnet) -> list[DiscoveredDevice]
    async def ws_discovery(self, timeout) -> list[DiscoveredDevice]
    async def scan_subnet(self, subnet, ports, timeout) -> list[DiscoveredDevice]

    # Internal
    def _build_ws_discovery_probe(self, message_id: str) -> str
    def _parse_ws_discovery_response(self, xml_data: str, source_ip: str)
    async def _check_port(self, ip: str, port: int, timeout: float) -> tuple

class EnhancedOnvifProbe:
    """Detailed ONVIF device interrogation."""

    async def full_probe(self, host, port, username, password) -> dict
    # Returns: device info, capabilities, profiles, streams, PTZ info

class StreamTester:
    """Stream validation using ffprobe."""

    async def test_stream(self, url: str, timeout: int = 10) -> dict
    async def test_rtsp_variants(self, base_url: str) -> list[dict]
```

## Database Schema

### New Tables

```sql
-- Telegram sync tracking
CREATE TABLE telegramsync (
    id VARCHAR(50) PRIMARY KEY,     -- event_id or recording_id
    media_type VARCHAR(20),         -- clip, snapshot, thumbnail
    telegram_message_id INTEGER,
    telegram_file_id VARCHAR(100),
    uploaded_at DATETIME,
    file_size INTEGER,
    camera VARCHAR(20)
);

-- Telegram cache metadata
CREATE TABLE telegramcache (
    telegram_file_id VARCHAR(100) PRIMARY KEY,
    local_path VARCHAR UNIQUE,
    last_accessed DATETIME,
    file_size INTEGER,
    prefetched BOOLEAN DEFAULT FALSE
);

-- Persistent identities
CREATE TABLE persistentidentity (
    id VARCHAR(50) PRIMARY KEY,
    label VARCHAR(20),
    display_name VARCHAR(100),
    created_at DATETIME,
    last_seen DATETIME,
    first_camera VARCHAR(20),
    sighting_count INTEGER DEFAULT 1,
    confidence FLOAT DEFAULT 0.5,
    embedding BLOB,
    data JSON,
    is_known BOOLEAN DEFAULT FALSE,
    merged_into VARCHAR(50)
);

-- Identity sightings
CREATE TABLE identitysighting (
    id INTEGER PRIMARY KEY,
    identity_id VARCHAR(50) REFERENCES persistentidentity(id),
    event_id VARCHAR(30),
    camera VARCHAR(20),
    timestamp DATETIME,
    confidence FLOAT,
    embedding_distance FLOAT
);
```

### Indexes

```sql
CREATE INDEX idx_telegramsync_camera ON telegramsync(camera);
CREATE INDEX idx_telegramcache_last_accessed ON telegramcache(last_accessed);
CREATE INDEX idx_persistentidentity_label ON persistentidentity(label);
CREATE INDEX idx_persistentidentity_last_seen ON persistentidentity(last_seen);
CREATE INDEX idx_identitysighting_identity ON identitysighting(identity_id);
CREATE INDEX idx_identitysighting_event ON identitysighting(event_id);
CREATE INDEX idx_identitysighting_timestamp ON identitysighting(timestamp);
```

## API Reference

### Telegram API (`/api/telegram/`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/status` | Get sync status and stats |
| POST | `/sync/{event_id}` | Trigger upload for event |
| GET | `/media/{event_id}/{type}` | Stream media from cache |
| DELETE | `/sync/{event_id}` | Delete from Telegram |
| POST | `/backfill` | Upload historical events |

### Identity API (`/api/identities/`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | List identities |
| GET | `/{id}` | Get identity details |
| GET | `/{id}/sightings` | Get sighting history |
| PUT | `/{id}` | Update display name |
| POST | `/merge` | Merge identities |
| DELETE | `/{id}` | Delete identity |
| GET | `/status` | System status |

### Discovery API (`/api/discovery/`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/scan` | Start network scan |
| POST | `/probe` | Probe ONVIF device |
| POST | `/test_stream` | Test stream URL |

### Patrol API (`/api/cameras/`)

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/{cam}/patrol/status` | Get patrol status |
| GET | `/patrol/status` | All cameras status |
| POST | `/{cam}/patrol/reset` | Reset activity stats |

## Testing Guide

### Unit Testing

All new features have corresponding test files in `frigate/test/`:

```
frigate/test/
├── test_telegram.py          # Telegram client, uploader, cache
├── test_cross_camera_reid.py # Cross-camera matching
├── test_persistent_identity.py # Identity tracking
├── test_http_ptz.py          # HTTP PTZ protocols
├── test_patrol.py            # PTZ patrol state machine
└── test_discovery.py         # Network discovery
```

### Running Tests

```bash
# All tests
python -m pytest frigate/test/

# Specific feature
python -m pytest frigate/test/test_telegram.py -v

# With coverage
python -m pytest frigate/test/ --cov=frigate --cov-report=html
```

### Mock Dependencies

```python
# Example: Mocking Telegram API
@patch('frigate.integrations.telegram.requests.Session')
def test_send_photo(mock_session):
    mock_response = MagicMock()
    mock_response.json.return_value = {"ok": True, "result": {...}}
    mock_session.return_value.post.return_value = mock_response

    client = TelegramClient(config)
    result = client.send_photo(b"...", "caption")
    assert result.success

# Example: Mocking embeddings
@patch('frigate.track.persistent_identity.PersistentIdentityTracker._get_event_embedding')
def test_process_event(mock_embedding):
    mock_embedding.return_value = np.random.rand(512).astype(np.float32)
    # ...
```

## Configuration Reference

### Complete Config Example

```yaml
# Telegram Storage
telegram:
  enabled: true
  bot_token: "{FRIGATE_TELEGRAM_TOKEN}"
  chat_id: -1001234567890
  upload_clips: true
  upload_snapshots: true
  cache_days: 7
  cache_size_gb: 10.0

# Cross-Camera Re-ID
cross_camera_reid:
  enabled: true
  similarity_threshold: 0.65
  max_time_gap: 300
  labels: [person, car]

# Persistent Identity
persistent_identity:
  enabled: true
  similarity_threshold: 0.70
  min_sightings_to_confirm: 3
  labels: [person]
  retention_days: 90

# Camera with all PTZ features
cameras:
  front_ptz:
    ffmpeg:
      inputs:
        - path: rtsp://192.168.1.100:554/stream1
          roles: [detect]

    http_ptz:
      enabled: true
      protocol: hikvision
      host: 192.168.1.100
      user: admin
      password: "{FRIGATE_HIK_PASS}"

    onvif:
      host: 192.168.1.100
      user: admin
      password: "{FRIGATE_ONVIF_PASS}"

      autotracking:
        enabled: true
        track: [person]

      patrol:
        enabled: true
        presets:
          - name: home
            dwell_time: 30
          - name: driveway
            dwell_time: 20
        activity_learning: true
```

## Performance Considerations

### Telegram Uploads
- Use `concurrent_uploads` to balance throughput and bandwidth
- Enable `prefetch_enabled` for smooth timeline playback
- Cache reduces API calls significantly

### Cross-Camera Re-ID
- Embedding search is O(n) where n = events in time window
- Keep `max_time_gap` reasonable (300-600s)
- Consider label filtering for high-traffic installations

### Persistent Identity
- Running mean update is O(1)
- Identity search is O(m) where m = total identities
- Set `max_identities` appropriate to deployment

### HTTP PTZ
- Async operations prevent blocking main thread
- Connection pooling reduces latency
- Timeout handling prevents hangs

### PTZ Patrol
- State machine runs in autotracker maintenance loop
- Activity scores cached per preset
- Schedule check is O(1) string comparison

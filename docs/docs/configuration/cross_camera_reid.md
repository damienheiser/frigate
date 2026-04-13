# Cross-Camera Re-Identification

Cross-camera re-identification tracks objects (people, vehicles, etc.) as they move between different camera views. When enabled, Frigate links events that show the same individual across multiple cameras.

## Overview

When a person walks from your front door camera to your backyard camera, cross-camera re-ID:
1. Detects the person in the front door view
2. When they appear in the backyard view, matches visual features
3. Links both events with a shared `cross_camera_id`
4. Shows their path through your camera network

## How It Works

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│ Front Door   │────▶│  Embedding   │────▶│  Similarity  │
│ Event End    │     │  Extraction  │     │  Search      │
└──────────────┘     └──────────────┘     └──────────────┘
                                                 │
                                                 ▼
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│ Linked Events│◀────│ Assign XC-ID │◀────│  Filter:     │
│ Display      │     │              │     │  - Time gap  │
└──────────────┘     └──────────────┘     │  - Label     │
                                          │  - Threshold │
                                          └──────────────┘
```

The system uses thumbnail embeddings (visual fingerprints) to find similar-looking detections from other cameras within a configurable time window.

## Configuration

Add to your `config.yml`:

```yaml
cross_camera_reid:
  enabled: true

  # Matching thresholds
  similarity_threshold: 0.65    # 0-1, higher = stricter
  max_time_gap: 300             # seconds between events

  # Object types to track
  labels:
    - person
    - car
    - motorcycle
    - bicycle
    - dog
    - cat

  # If both events have sub-labels (face name, license plate),
  # require them to match
  require_sub_label_match: true
```

### Configuration Options

| Option | Default | Description |
|--------|---------|-------------|
| `enabled` | `false` | Enable cross-camera tracking |
| `similarity_threshold` | `0.65` | Minimum similarity (0-1) for a match |
| `max_time_gap` | `300` | Maximum seconds between related events |
| `labels` | `["person", "car", ...]` | Object types to track |
| `require_sub_label_match` | `true` | Require face/plate match if present |

### Tuning Similarity Threshold

- **0.5-0.6**: Permissive matching, may have false positives
- **0.65-0.75**: Balanced (recommended)
- **0.8+**: Strict matching, may miss valid matches

Start with `0.65` and adjust based on your results.

### Tuning Time Gap

Consider your property layout:
- Small property (quick transit): `120` seconds
- Medium property: `300` seconds (default)
- Large property or slow walking: `600` seconds

## API Endpoints

### Get Cross-Camera Matches for an Event

```bash
GET /api/events/{event_id}/cross_camera
```

Response:
```json
{
  "cross_camera_id": "person-xc-20240115143215-0001",
  "matches": [
    {
      "event_id": "1705312335.123456-abc123",
      "camera": "backyard",
      "similarity_score": 0.82,
      "time_gap": 45.2,
      "match_type": "visual"
    },
    {
      "event_id": "1705312280.654321-def456",
      "camera": "front_door",
      "similarity_score": 0.91,
      "time_gap": 0.0,
      "match_type": "visual"
    }
  ]
}
```

### Search Events by Cross-Camera ID

```bash
GET /api/events?cross_camera_id=person-xc-20240115143215-0001
```

## Event Data

When cross-camera matching succeeds, the event's `data` field is updated:

```json
{
  "cross_camera_id": "person-xc-20240115143215-0001",
  "cross_camera_matches": [
    {
      "event_id": "...",
      "camera": "backyard",
      "similarity_score": 0.82,
      "time_gap": 45.2,
      "match_type": "visual"
    }
  ],
  "cross_camera_updated": "2024-01-15T14:32:15.123456"
}
```

### Match Types

- `visual`: Matched by visual similarity (thumbnail embedding)
- `sub_label`: Matched by recognized face or license plate

## UI Integration

In the Frigate UI:
1. Events with cross-camera matches show a link icon
2. Click to see the full path across cameras
3. Timeline view shows connected events
4. Filter events by `cross_camera_id`

## Best Practices

### Camera Placement
- Ensure overlapping coverage areas where possible
- Position cameras to capture full-body views (not just faces)
- Consistent lighting helps matching accuracy

### Performance
- Cross-camera matching runs after events end
- Processing is lightweight (embedding comparison)
- Large event volumes may require tuning `max_time_gap`

### Privacy
- Cross-camera data stays local (no cloud processing)
- Data is linked to events and follows retention policies
- Can be disabled per-camera via `labels` filtering

## Troubleshooting

### No Matches Found
1. Check `similarity_threshold` isn't too high
2. Verify `max_time_gap` allows enough transit time
3. Ensure `labels` includes the object type
4. Check that semantic search is enabled (provides embeddings)

### False Positives (Wrong Matches)
1. Increase `similarity_threshold` (try 0.75)
2. Reduce `max_time_gap`
3. Enable `require_sub_label_match` with face/plate recognition

### Missing Events
1. Verify both cameras have events
2. Check event thumbnails are being generated
3. Ensure embeddings are being computed (check logs)

## Relationship with Other Features

### Persistent Identity
Cross-camera re-ID links events within a short time window. For long-term tracking of recurring visitors, use [Persistent Identity](persistent_identity.md).

### Face Recognition
When face recognition identifies the same person in multiple cameras, both visual similarity and face match contribute to confidence.

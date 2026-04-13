# Persistent Identity Tracking

Persistent Identity tracks recurring visitors across detection sessions over time. Unlike cross-camera re-identification (which links events within minutes), persistent identity maintains a library of known individuals who appear repeatedly over days, weeks, or months.

## Overview

When enabled, persistent identity:
1. Creates a unique identity for each new visitor
2. Matches returning visitors to their existing identity
3. Tracks sighting history across all cameras
4. Allows naming identities (e.g., "Mail Carrier", "Neighbor Bob")
5. Supports merging duplicate identities

## Use Cases

- **Delivery Recognition**: Track when the same mail carrier or delivery driver visits
- **Neighborhood Watch**: Identify recurring visitors vs. first-time visitors
- **Pet Tracking**: Distinguish between your pets and other animals
- **Visitor Logs**: Maintain history of who visits your property

## How It Works

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│ Event End    │────▶│  Get Event   │────▶│  Search      │
│ (with thumb) │     │  Embedding   │     │  Identities  │
└──────────────┘     └──────────────┘     └──────────────┘
                                                 │
                           ┌─────────────────────┴─────────────────────┐
                           │                                           │
                           ▼                                           ▼
                    ┌──────────────┐                            ┌──────────────┐
                    │ Match Found  │                            │ No Match     │
                    │ Update ID    │                            │ Create ID    │
                    └──────────────┘                            └──────────────┘
                           │                                           │
                           ▼                                           ▼
                    ┌──────────────┐                            ┌──────────────┐
                    │ Update Mean  │                            │ New Identity │
                    │ Embedding    │                            │ Record       │
                    └──────────────┘                            └──────────────┘
```

The system maintains a **running mean embedding** for each identity, improving accuracy with each sighting.

## Configuration

Add to your `config.yml`:

```yaml
persistent_identity:
  enabled: true

  # Matching settings
  similarity_threshold: 0.70    # 0-1, higher = stricter
  min_sightings_to_confirm: 3   # Sightings before "confirmed"

  # What to track
  labels:
    - person

  # Automatic merge for very similar identities
  merge_threshold: 0.85         # Set to 1.0 to disable

  # Data retention
  retention_days: 90            # 0 = keep forever
  max_identities: 1000          # Limit total identities
```

### Configuration Options

| Option | Default | Description |
|--------|---------|-------------|
| `enabled` | `false` | Enable persistent identity tracking |
| `similarity_threshold` | `0.70` | Minimum similarity to match identity |
| `min_sightings_to_confirm` | `3` | Sightings needed for confidence |
| `labels` | `["person"]` | Object types to track |
| `merge_threshold` | `0.85` | Auto-merge threshold (1.0 to disable) |
| `retention_days` | `90` | Days to keep inactive identities |
| `max_identities` | `1000` | Maximum identities to track |

### Tuning Similarity Threshold

- **0.60-0.70**: More permissive, may merge different people
- **0.70-0.80**: Balanced (recommended)
- **0.85+**: Very strict, may create duplicates

## API Endpoints

### List Identities

```bash
GET /api/identities?label=person&is_known=true&limit=50
```

Response:
```json
{
  "identities": [
    {
      "id": "identity-person-20240115143215-0001",
      "label": "person",
      "display_name": "Mail Carrier",
      "last_seen": "2024-01-15T14:32:15Z",
      "sighting_count": 47,
      "confidence": 0.92,
      "is_known": true,
      "thumbnail": "base64..."
    }
  ]
}
```

### Get Identity Details

```bash
GET /api/identities/{identity_id}
```

Response:
```json
{
  "id": "identity-person-20240115143215-0001",
  "label": "person",
  "display_name": "Mail Carrier",
  "created_at": "2024-01-10T09:15:00Z",
  "last_seen": "2024-01-15T14:32:15Z",
  "first_camera": "front_door",
  "sighting_count": 47,
  "confidence": 0.92,
  "is_known": true,
  "data": {
    "cameras_seen": ["front_door", "driveway", "side_gate"],
    "recent_event_ids": ["event1", "event2", "..."],
    "face_name": "John"
  }
}
```

### Get Identity Sightings

```bash
GET /api/identities/{identity_id}/sightings?limit=50
```

Response:
```json
{
  "sightings": [
    {
      "event_id": "1705312335.123456-abc123",
      "camera": "front_door",
      "timestamp": "2024-01-15T14:32:15Z",
      "confidence": 0.89,
      "embedding_distance": 0.11
    }
  ]
}
```

### Update Identity (Set Name)

```bash
PUT /api/identities/{identity_id}
Content-Type: application/json

{
  "display_name": "Mail Carrier"
}
```

### Merge Identities

```bash
POST /api/identities/merge
Content-Type: application/json

{
  "source_id": "identity-person-20240115-0001",
  "target_id": "identity-person-20240110-0005"
}
```

### Delete Identity

```bash
DELETE /api/identities/{identity_id}
```

### Get System Status

```bash
GET /api/identities/status
```

Response:
```json
{
  "enabled": true,
  "total_identities": 156,
  "known_identities": 12,
  "total_sightings": 4521,
  "oldest_identity": "2023-06-15T10:00:00Z",
  "newest_identity": "2024-01-15T14:32:15Z"
}
```

## Event Integration

Events linked to persistent identities have additional data:

```json
{
  "id": "1705312335.123456-abc123",
  "label": "person",
  "data": {
    "persistent_identity_id": "identity-person-20240115-0001",
    "persistent_identity_updated": "2024-01-15T14:32:15.123456"
  }
}
```

## Confidence Scoring

Each identity has a confidence score (0-1) that reflects:
- Consistency of visual embeddings across sightings
- Number of sightings
- Time span of sightings

Higher confidence = more certain the identity represents a real, single individual.

## UI Features

In the Frigate UI:
1. **Identity List**: View all tracked identities with thumbnails
2. **Identity Detail**: See sighting history, cameras visited
3. **Naming**: Assign friendly names to identities
4. **Merge**: Combine duplicate identities
5. **Filter Events**: View all events for a specific identity

## Best Practices

### Initial Setup
1. Start with default thresholds
2. Let the system run for a few days
3. Review identities and merge duplicates
4. Name known regular visitors

### Ongoing Maintenance
1. Periodically review unconfirmed identities
2. Merge obvious duplicates
3. Delete false identities (non-person detections)
4. Adjust `similarity_threshold` based on accuracy

### Performance
- Set appropriate `max_identities` limit
- Use `retention_days` to clean up old data
- Focus on `person` label for best results

## Troubleshooting

### Too Many Duplicate Identities
1. Lower `similarity_threshold` (try 0.65)
2. Lower `merge_threshold` for auto-merging
3. Manually merge duplicates via API/UI

### Wrong Matches (Different People Merged)
1. Increase `similarity_threshold` (try 0.80)
2. Increase `min_sightings_to_confirm`
3. Disable auto-merge (`merge_threshold: 1.0`)

### Identity Not Matching Return Visitor
1. Check thumbnail quality for both sightings
2. Verify embeddings are being computed
3. May need different lighting conditions stored

### High Memory Usage
1. Reduce `max_identities`
2. Reduce `retention_days`
3. Limit to fewer `labels`

## Integration with Face Recognition

When face recognition identifies a person:
1. The face name is stored in identity data
2. Identity becomes `is_known: true`
3. Future matches may use both face and body features

This provides more robust identification even when faces aren't visible.

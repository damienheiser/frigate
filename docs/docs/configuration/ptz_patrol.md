# PTZ Patrol

PTZ Patrol automatically cycles your PTZ camera through preset positions, providing comprehensive coverage of your property. The patrol system is intelligent - it pauses when motion or objects are detected and learns which areas are most active.

## Overview

When enabled, PTZ Patrol:
- Cycles through configured preset positions
- Dwells at each position for a configurable time
- Pauses on motion/detection to observe activity
- Learns activity patterns to prioritize busy areas
- Coordinates with autotracking to avoid conflicts
- Supports time-based schedules

## How It Works

```
┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐
│  IDLE   │───▶│ MOVING  │───▶│DWELLING │───▶│ PAUSED  │
│         │    │         │    │         │    │(motion) │
└─────────┘    └─────────┘    └─────────┘    └─────────┘
     │              │              │              │
     │              │              │              │
     └──────────────┴──────────────┴──────────────┘
                         ▲
                         │
                   Autotrack may
                   interrupt at any time
```

### States

| State | Description |
|-------|-------------|
| `idle` | Patrol disabled or outside schedule |
| `moving` | Transitioning to next preset |
| `dwelling` | Observing at current preset |
| `paused_motion` | Paused due to motion detection |
| `paused_detection` | Paused due to object detection |
| `paused_autotrack` | Paused while autotracking is active |

## Configuration

Add patrol configuration under your camera's ONVIF settings:

```yaml
cameras:
  front_ptz:
    ffmpeg:
      inputs:
        - path: rtsp://192.168.1.100:554/stream1
          roles: [detect]

    onvif:
      host: 192.168.1.100
      port: 8000
      user: admin
      password: "{FRIGATE_ONVIF_PASSWORD}"

      patrol:
        enabled: true

        # Preset positions to patrol
        presets:
          - name: home
            dwell_time: 30      # seconds at this position
            priority: 2         # higher = visited more often
          - name: driveway
            dwell_time: 20
            priority: 3
          - name: backyard
            dwell_time: 25
            priority: 1

        # Default dwell time if not specified per preset
        default_dwell_time: 15

        # Pause patrol when activity detected
        pause_on_motion: true
        pause_on_detection: true
        max_pause_time: 60      # Resume after 60s even if still detecting

        # Learn activity patterns
        activity_learning: true

        # Optional schedule (24h format)
        schedule_enabled: false
        schedule_start: "08:00"
        schedule_end: "22:00"
```

### Configuration Options

| Option | Default | Description |
|--------|---------|-------------|
| `enabled` | `false` | Enable patrol |
| `presets` | `[]` | List of preset configurations |
| `default_dwell_time` | `10` | Default seconds at each preset |
| `pause_on_motion` | `true` | Pause on motion detection |
| `pause_on_detection` | `true` | Pause on object detection |
| `max_pause_time` | `60` | Max seconds to pause |
| `activity_learning` | `true` | Learn and prioritize active areas |
| `schedule_enabled` | `false` | Enable time-based schedule |
| `schedule_start` | `"00:00"` | Schedule start time (HH:MM) |
| `schedule_end` | `"23:59"` | Schedule end time (HH:MM) |

### Preset Configuration

| Option | Default | Description |
|--------|---------|-------------|
| `name` | (required) | Preset name (must match camera preset) |
| `dwell_time` | `10` | Seconds to dwell at this position |
| `priority` | `1` | Base priority (1-10, higher = more visits) |

## Creating Camera Presets

Before using patrol, configure presets on your camera:

1. **Via Camera Web Interface**:
   - Access camera at http://camera-ip
   - Navigate to PTZ settings
   - Save current position as named preset

2. **Via ONVIF**:
   - Use an ONVIF client to set presets
   - Frigate can use `onvif_set_preset` API

3. **Common Preset Names**:
   - `home` - Default/rest position
   - `driveway` - Driveway view
   - `entrance` - Main entrance
   - `backyard` - Back area view

## Activity Learning

When `activity_learning` is enabled:

1. **Event Tracking**: Motion and detection events are counted per preset
2. **Score Calculation**: Active areas get higher scores
3. **Dwell Adjustment**: High-activity presets get longer dwell times
4. **Visit Priority**: Active presets are visited more frequently

Activity score range: 0.5x - 2.0x base dwell time

### How Scores Are Calculated

```
activity_score = 0.5 + (motion_events + detection_events * 2) / visits * 0.3
```

- Recent visits reduce priority temporarily
- Detection events count double vs motion
- Score is normalized to 0.5-2.0 range

## Schedule Configuration

Limit patrol to specific hours:

```yaml
patrol:
  schedule_enabled: true
  schedule_start: "08:00"   # Start at 8 AM
  schedule_end: "22:00"     # End at 10 PM
```

For overnight schedules (spans midnight):
```yaml
patrol:
  schedule_enabled: true
  schedule_start: "22:00"   # Start at 10 PM
  schedule_end: "06:00"     # End at 6 AM
```

## Autotracking Coordination

Patrol automatically coordinates with autotracking:

1. When autotracking activates (object detected), patrol pauses
2. Autotracker controls camera to follow object
3. When tracking ends, patrol resumes from current position
4. No configuration needed - happens automatically

Priority: Autotracking > Detection Pause > Motion Pause > Patrol

## API Endpoints

### Get Patrol Status

```bash
GET /api/cameras/{camera}/patrol/status
```

Response:
```json
{
  "enabled": true,
  "state": "dwelling",
  "current_preset": "driveway",
  "current_preset_index": 1,
  "total_presets": 3,
  "within_schedule": true,
  "dwell_elapsed": 12.5,
  "effective_dwell_time": 24.0,
  "preset_activities": {
    "home": {
      "visit_count": 45,
      "motion_events": 12,
      "detection_events": 8,
      "activity_score": 1.35
    },
    "driveway": {
      "visit_count": 52,
      "motion_events": 28,
      "detection_events": 15,
      "activity_score": 1.82
    }
  }
}
```

### Get All Cameras Patrol Status

```bash
GET /api/cameras/patrol/status
```

### Reset Activity Statistics

```bash
POST /api/cameras/{camera}/patrol/reset
```

Resets all learned activity data for a camera.

## MQTT Integration

Patrol publishes status to MQTT:

Topic: `frigate/{camera}/patrol`
```json
{
  "state": "dwelling",
  "preset": "driveway",
  "activity_score": 1.82
}
```

## Best Practices

### Preset Planning
1. Cover all areas of interest with minimal overlap
2. Position presets to capture full-body views (not just faces)
3. Include a "home" preset as default position
4. Consider lighting at different times of day

### Dwell Times
1. Longer dwell for high-traffic areas
2. Shorter dwell for transition zones
3. Minimum 10 seconds to allow detection processing
4. Maximum 60 seconds to maintain coverage

### Priorities
1. Use priorities to focus on important areas
2. Priority 1: Background coverage
3. Priority 3-5: Primary monitoring areas
4. Priority 10: Critical high-security zones

### Activity Learning
1. Let system run for a few days to learn patterns
2. Reset stats if coverage needs change
3. Combine with priorities for best results

## Troubleshooting

### Patrol Not Starting
1. Check `enabled: true` in config
2. Verify schedule (if enabled) includes current time
3. Check ONVIF/HTTP PTZ connectivity
4. Verify presets exist on camera

### Camera Not Moving
1. Verify preset names match camera presets
2. Check ONVIF credentials and connectivity
3. Test preset via API: `POST /api/cameras/{cam}/ptz/preset`
4. Check camera PTZ permissions

### Patrol Constantly Paused
1. Check if autotracking is capturing detections
2. Reduce `max_pause_time` value
3. Disable `pause_on_motion` if too sensitive
4. Adjust motion detection sensitivity

### Activity Learning Not Working
1. Verify `activity_learning: true`
2. Check patrol has completed multiple cycles
3. View preset_activities in status endpoint
4. Reset stats if needed and wait for new data

### Schedule Not Working
1. Verify `schedule_enabled: true`
2. Check time format is HH:MM (24-hour)
3. Verify server time matches expected timezone
4. For overnight schedules, start time should be > end time

## Example Configurations

### Basic 3-Position Patrol
```yaml
patrol:
  enabled: true
  presets:
    - name: home
      dwell_time: 20
    - name: left
      dwell_time: 15
    - name: right
      dwell_time: 15
```

### Daytime Security Patrol
```yaml
patrol:
  enabled: true
  schedule_enabled: true
  schedule_start: "06:00"
  schedule_end: "20:00"
  presets:
    - name: entrance
      dwell_time: 30
      priority: 5
    - name: parking
      dwell_time: 25
      priority: 3
    - name: side_gate
      dwell_time: 20
      priority: 2
  activity_learning: true
  pause_on_detection: true
```

### Low-Activity Night Mode
```yaml
patrol:
  enabled: true
  schedule_enabled: true
  schedule_start: "22:00"
  schedule_end: "06:00"
  presets:
    - name: home
      dwell_time: 60
      priority: 1
    - name: perimeter
      dwell_time: 45
      priority: 2
  activity_learning: false
  pause_on_motion: false
  pause_on_detection: true
```

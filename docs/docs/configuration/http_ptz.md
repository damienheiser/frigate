# HTTP PTZ Control

HTTP PTZ provides an alternative to ONVIF for controlling Pan-Tilt-Zoom cameras. This is useful when:
- Your camera doesn't support ONVIF
- ONVIF is unreliable on your camera
- You need protocol-specific features (Hikvision ISAPI, Dahua, Reolink)

## Supported Protocols

| Protocol | Cameras | Features |
|----------|---------|----------|
| `hikvision` | Hikvision (ISAPI) | Full PTZ, presets, relative move |
| `dahua` | Dahua, Amcrest | Full PTZ, presets |
| `reolink` | Reolink | Full PTZ, presets |
| `generic` | Any HTTP/CGI camera | Customizable URLs |

## Configuration

Add HTTP PTZ configuration to your camera in `config.yml`:

```yaml
cameras:
  front_door:
    ffmpeg:
      inputs:
        - path: rtsp://192.168.1.100:554/stream1
          roles: [detect]

    http_ptz:
      enabled: true
      protocol: hikvision    # hikvision, dahua, reolink, generic
      host: 192.168.1.100    # Camera IP (optional if same as stream)
      port: 80               # HTTP port
      user: admin
      password: "{FRIGATE_CAMERA_PASSWORD}"
      tls: false
      verify_ssl: false

      # Speed settings (0.0-1.0)
      move_speed: 0.5
      zoom_speed: 0.3

      # Channel (for multi-channel NVRs)
      channel: 1
```

### Protocol-Specific Examples

#### Hikvision ISAPI

```yaml
http_ptz:
  enabled: true
  protocol: hikvision
  host: 192.168.1.100
  port: 80
  user: admin
  password: "{FRIGATE_HIK_PASSWORD}"
  channel: 1
  move_speed: 0.5
  zoom_speed: 0.3
```

Hikvision uses ISAPI REST endpoints:
- Relative move: `PUT /ISAPI/PTZCtrl/channels/{ch}/relative`
- Continuous: `PUT /ISAPI/PTZCtrl/channels/{ch}/continuous`
- Presets: `PUT /ISAPI/PTZCtrl/channels/{ch}/presets/{id}/goto`

#### Dahua/Amcrest

```yaml
http_ptz:
  enabled: true
  protocol: dahua
  host: 192.168.1.101
  port: 80
  user: admin
  password: "{FRIGATE_DAHUA_PASSWORD}"
  channel: 0
  move_speed: 0.5
```

Dahua uses CGI endpoints:
- Move: `GET /cgi-bin/ptz.cgi?action=start&channel={ch}&code={dir}`
- Stop: `GET /cgi-bin/ptz.cgi?action=stop&channel={ch}`
- Preset: `GET /cgi-bin/ptz.cgi?action=start&code=GotoPreset&arg2={id}`

#### Reolink

```yaml
http_ptz:
  enabled: true
  protocol: reolink
  host: 192.168.1.102
  port: 80
  user: admin
  password: "{FRIGATE_REOLINK_PASSWORD}"
  channel: 1
  move_speed: 0.5
```

Reolink uses JSON API:
- PTZ Control: `POST /api.cgi?cmd=PtzCtrl`

#### Generic (Custom URLs)

For cameras not directly supported:

```yaml
http_ptz:
  enabled: true
  protocol: generic
  host: 192.168.1.103
  port: 80
  user: admin
  password: "{FRIGATE_CAM_PASSWORD}"

  # Custom URL templates
  move_up_url: "/cgi-bin/ptz.cgi?action=up&speed={speed}"
  move_down_url: "/cgi-bin/ptz.cgi?action=down&speed={speed}"
  move_left_url: "/cgi-bin/ptz.cgi?action=left&speed={speed}"
  move_right_url: "/cgi-bin/ptz.cgi?action=right&speed={speed}"
  zoom_in_url: "/cgi-bin/ptz.cgi?action=zoomin"
  zoom_out_url: "/cgi-bin/ptz.cgi?action=zoomout"
  stop_url: "/cgi-bin/ptz.cgi?action=stop"
  preset_url: "/cgi-bin/ptz.cgi?action=preset&id={preset}"
  move_relative_url: "/cgi-bin/ptz.cgi?pan={pan}&tilt={tilt}&zoom={zoom}"
```

Template variables:
- `{speed}` - Movement speed (0-1)
- `{preset}` - Preset number or name
- `{pan}`, `{tilt}`, `{zoom}` - Movement amounts (-1 to 1)

### Configuration Options

| Option | Default | Description |
|--------|---------|-------------|
| `enabled` | `false` | Enable HTTP PTZ |
| `protocol` | `generic` | Protocol type |
| `host` | (auto) | Camera IP address |
| `port` | `80` | HTTP port |
| `user` | - | Username |
| `password` | - | Password |
| `tls` | `false` | Use HTTPS |
| `verify_ssl` | `false` | Verify SSL certificate |
| `move_speed` | `0.5` | Pan/tilt speed (0-1) |
| `zoom_speed` | `0.3` | Zoom speed (0-1) |
| `channel` | `1` | Camera channel |

## API Endpoints

HTTP PTZ is controlled via the standard PTZ API:

### Move Camera

```bash
POST /api/cameras/{camera}/ptz/move
Content-Type: application/json

{
  "direction": "up"    # up, down, left, right
}
```

### Stop Movement

```bash
POST /api/cameras/{camera}/ptz/stop
```

### Go to Preset

```bash
POST /api/cameras/{camera}/ptz/preset
Content-Type: application/json

{
  "preset": "home"     # Preset name or number
}
```

### Zoom

```bash
POST /api/cameras/{camera}/ptz/zoom
Content-Type: application/json

{
  "direction": "in"    # in, out
}
```

### Relative Move

```bash
POST /api/cameras/{camera}/ptz/move_relative
Content-Type: application/json

{
  "pan": 0.1,
  "tilt": -0.05,
  "zoom": 0
}
```

## Integration with Autotracking

HTTP PTZ can be used with Frigate's autotracking feature:

```yaml
cameras:
  front_door:
    onvif:
      autotracking:
        enabled: true
        track:
          - person
        return_preset: home

    http_ptz:
      enabled: true
      protocol: hikvision
      # ... other settings
```

When both ONVIF and HTTP PTZ are configured:
- Autotracking uses ONVIF for position queries (PTZ status)
- HTTP PTZ is used for movement commands if ONVIF movement fails

## Integration with PTZ Patrol

HTTP PTZ works with the [PTZ Patrol](ptz_patrol.md) feature:

```yaml
cameras:
  front_door:
    http_ptz:
      enabled: true
      protocol: reolink

    onvif:
      patrol:
        enabled: true
        presets:
          - name: home
            dwell_time: 30
          - name: driveway
            dwell_time: 20
```

## Troubleshooting

### Camera Not Responding

1. **Verify network connectivity**:
   ```bash
   curl http://192.168.1.100/
   ```

2. **Check credentials**:
   - Verify username/password in camera web interface
   - Some cameras require admin privileges for PTZ

3. **Check protocol**:
   - Try a different protocol (hikvision vs dahua)
   - Use generic with custom URLs

### Movement Jerky or Slow

1. Adjust `move_speed`:
   ```yaml
   move_speed: 0.7  # Increase for faster movement
   ```

2. Check camera's native PTZ settings via web interface

### Presets Not Working

1. **Create presets in camera first**:
   - Access camera web interface
   - Set up PTZ presets with specific numbers/names

2. **Verify preset names**:
   - Some cameras use numbers only
   - Try numeric preset IDs

### SSL/TLS Errors

1. For self-signed certificates:
   ```yaml
   http_ptz:
     tls: true
     verify_ssl: false
   ```

2. For proper certificates, use full verification:
   ```yaml
   http_ptz:
     tls: true
     verify_ssl: true
   ```

### Multi-Channel NVR Issues

1. Verify correct channel number (0-based vs 1-based varies by brand):
   ```yaml
   channel: 1    # Hikvision typically uses 1-based
   channel: 0    # Dahua/Reolink may use 0-based
   ```

## Performance Considerations

- HTTP PTZ runs in an async event loop (non-blocking)
- Multiple cameras can be controlled simultaneously
- Connection pooling is used for efficiency
- Failed requests are logged, not fatal

## Fallback Behavior

When HTTP PTZ is configured alongside ONVIF:
1. ONVIF is tried first for movement commands
2. If ONVIF fails, HTTP PTZ is used as fallback
3. Both can be used for different features

This provides redundancy for critical PTZ operations.

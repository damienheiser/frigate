# Camera Discovery

Frigate includes a camera discovery system that automatically finds cameras on your network and helps configure them without manually editing YAML files.

## Overview

The discovery system provides:
- **WS-Discovery**: Find ONVIF-compliant cameras automatically
- **Port Scanning**: Detect cameras by common ports (554, 8000, etc.)
- **Brand Detection**: Identify Hikvision, Dahua, Reolink, and other brands
- **ONVIF Probing**: Get detailed camera capabilities and stream URLs
- **Stream Testing**: Validate streams before adding to config
- **Visual Config Builder**: UI-based camera configuration

## Discovery Methods

### WS-Discovery (Primary)

WS-Discovery is the standard protocol for finding ONVIF devices. It uses multicast to discover cameras without knowing their IP addresses.

```
┌────────────┐    Multicast Probe    ┌────────────┐
│  Frigate   │──────────────────────▶│  Camera    │
│            │                       │ (ONVIF)    │
│            │◀──────────────────────│            │
└────────────┘    ProbeMatch         └────────────┘
```

Discovered information:
- IP address and ONVIF port
- Manufacturer and model (from scopes)
- Service endpoints (XAddrs)
- Hardware ID

### Port Scanning (Fallback)

For cameras that don't respond to WS-Discovery, port scanning checks common ports:

| Port | Protocol | Typical Use |
|------|----------|-------------|
| 80 | HTTP | Web interface |
| 443 | HTTPS | Secure web interface |
| 554 | RTSP | Main stream |
| 8000 | ONVIF | ONVIF service |
| 8080 | HTTP | Alternate web |
| 8554 | RTSP | Alternate RTSP |
| 8888 | HTTP | Alternate web |

### Brand Detection

The discovery system identifies camera brands via:
- ONVIF scope strings
- HTTP endpoint responses
- Device information queries

Supported brand detection:
- Hikvision / HiLook
- Dahua / Amcrest
- Reolink
- Axis
- Hanwha / Wisenet
- Vivotek
- Uniview
- TP-Link / Tapo (limited)

## Using the Discovery UI

### Step 1: Start Discovery

In the Frigate web UI:
1. Go to **Settings** → **Cameras**
2. Click **"Discover Cameras"**
3. Wait for scan to complete (5-10 seconds)

### Step 2: Review Discovered Cameras

The UI shows discovered cameras with:
- IP address and detected ports
- Manufacturer and model (if identified)
- Available protocols (ONVIF, RTSP, HTTP)

### Step 3: Probe Camera (Optional)

For ONVIF cameras, click **"Probe"** to get:
- Detailed device information
- Available stream profiles
- Resolution, codec, and FPS for each stream
- PTZ capabilities
- Preset list

### Step 4: Test Streams

Before adding a camera:
1. Enter credentials if required
2. Click **"Test Stream"** on candidate URLs
3. Verify video appears and note codec/resolution

### Step 5: Configure Camera

Use the visual config builder:
1. Assign a camera name
2. Select detect and record streams
3. Configure zones (optional)
4. Set detection parameters
5. Review generated YAML
6. Save to configuration

## API Endpoints

### Start Network Scan

```bash
POST /api/discovery/scan
Content-Type: application/json

{
  "timeout": 5.0,
  "scan_ports": true,
  "subnet": "192.168.1.0/24"  # Optional, auto-detected if omitted
}
```

Response:
```json
{
  "devices": [
    {
      "ip": "192.168.1.100",
      "port": 80,
      "manufacturer": "Hikvision",
      "model": "DS-2CD2385G1",
      "hardware_id": "...",
      "scopes": ["..."],
      "xaddrs": ["http://192.168.1.100:80/onvif/device_service"],
      "protocols": ["onvif", "rtsp", "http"],
      "onvif_port": 8000,
      "rtsp_port": 554,
      "http_port": 80
    }
  ]
}
```

### Probe ONVIF Device

```bash
POST /api/discovery/probe
Content-Type: application/json

{
  "host": "192.168.1.100",
  "port": 8000,
  "username": "admin",
  "password": "password123"
}
```

Response:
```json
{
  "device": {
    "manufacturer": "Hikvision",
    "model": "DS-2CD2385G1",
    "firmware": "V5.6.5",
    "serial": "DS-2CD2385G1..."
  },
  "capabilities": {
    "ptz": true,
    "analytics": true,
    "events": true,
    "imaging": true
  },
  "profiles": [
    {
      "token": "Profile_1",
      "name": "mainStream",
      "video": {
        "resolution": "2560x1440",
        "codec": "H.265",
        "fps": 25,
        "bitrate": 4096
      },
      "audio": {
        "codec": "AAC",
        "sample_rate": 16000
      },
      "stream_uri": "rtsp://192.168.1.100:554/Streaming/Channels/101"
    },
    {
      "token": "Profile_2",
      "name": "subStream",
      "video": {
        "resolution": "640x480",
        "codec": "H.264",
        "fps": 15,
        "bitrate": 512
      },
      "stream_uri": "rtsp://192.168.1.100:554/Streaming/Channels/102"
    }
  ],
  "ptz": {
    "presets": [
      {"token": "1", "name": "home"},
      {"token": "2", "name": "driveway"}
    ],
    "continuous_move": true,
    "relative_move": true,
    "absolute_move": true
  }
}
```

### Test Stream

```bash
POST /api/discovery/test_stream
Content-Type: application/json

{
  "url": "rtsp://admin:password@192.168.1.100:554/Streaming/Channels/101",
  "timeout": 10
}
```

Response:
```json
{
  "success": true,
  "latency_ms": 245,
  "video": {
    "codec": "hevc",
    "resolution": "2560x1440",
    "fps": 25.0,
    "profile": "Main"
  },
  "audio": {
    "codec": "aac",
    "channels": 1
  },
  "thumbnail_b64": "/9j/4AAQSkZJ...",  # Test frame
  "error": null
}
```

### Create Camera Configuration

```bash
POST /api/config/cameras/create
Content-Type: application/json

{
  "name": "front_door",
  "detect_path": "rtsp://admin:pass@192.168.1.100:554/Streaming/Channels/102",
  "record_path": "rtsp://admin:pass@192.168.1.100:554/Streaming/Channels/101",
  "detect_width": 640,
  "detect_height": 480,
  "detect_fps": 5,
  "onvif": {
    "host": "192.168.1.100",
    "port": 8000,
    "user": "admin",
    "password": "password123"
  }
}
```

## Common Stream URL Patterns

### Hikvision
```
Main: rtsp://{user}:{pass}@{ip}:554/Streaming/Channels/101
Sub:  rtsp://{user}:{pass}@{ip}:554/Streaming/Channels/102
```

### Dahua/Amcrest
```
Main: rtsp://{user}:{pass}@{ip}:554/cam/realmonitor?channel=1&subtype=0
Sub:  rtsp://{user}:{pass}@{ip}:554/cam/realmonitor?channel=1&subtype=1
```

### Reolink
```
Main: rtsp://{user}:{pass}@{ip}:554/h264Preview_01_main
Sub:  rtsp://{user}:{pass}@{ip}:554/h264Preview_01_sub
```

### Generic ONVIF
```
Main: rtsp://{user}:{pass}@{ip}:554/stream1
Sub:  rtsp://{user}:{pass}@{ip}:554/stream2
```

## Troubleshooting

### No Cameras Found

1. **Check network connectivity**:
   - Frigate must be on same network/VLAN as cameras
   - Multicast must be allowed (WS-Discovery)

2. **Try port scanning**:
   - Enable `scan_ports: true` in scan request
   - Specify subnet explicitly

3. **Check firewall rules**:
   - Allow UDP 3702 (WS-Discovery)
   - Allow common camera ports

### ONVIF Probe Fails

1. **Verify credentials**:
   - Test login via camera web interface
   - Some cameras need admin privileges

2. **Check ONVIF port**:
   - Default is 8000, but varies by brand
   - Try 80, 8080, or check camera settings

3. **Enable ONVIF on camera**:
   - Some cameras have ONVIF disabled by default
   - Enable in camera web interface settings

### Stream Test Fails

1. **Check URL format**:
   - Verify protocol, credentials, port
   - Try URL in VLC player to validate

2. **Authentication issues**:
   - Try URL without credentials (if camera allows)
   - Check for special characters in password (URL encode)

3. **Network/firewall**:
   - Ensure RTSP port (554) is accessible
   - Check for NAT issues

### Camera Shows Wrong Brand

Brand detection is best-effort. If incorrect:
1. Use ONVIF probe for accurate info
2. Manually configure with known parameters
3. Test streams directly with known URL patterns

## Security Considerations

1. **Discovery broadcasts credentials**: Use secure networks
2. **ONVIF probe sends credentials**: Use HTTPS if supported
3. **Store credentials securely**: Use environment variables
4. **Limit network access**: Isolate camera VLAN if possible

## Integration with HTTP PTZ

Discovered cameras with PTZ capabilities can use:
- ONVIF PTZ (auto-configured from probe)
- HTTP PTZ (requires manual protocol selection)

See [HTTP PTZ](http_ptz.md) for manual configuration.

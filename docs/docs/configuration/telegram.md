# Telegram Cloud Storage

Frigate can automatically upload clips and snapshots to a Telegram group for permanent cloud storage. This provides free, unlimited storage with easy mobile access to your security footage.

## Overview

When enabled, Telegram storage:
- Uploads event clips and snapshots to a Telegram group/channel
- Maintains a local cache for fast retrieval
- Supports filtering by camera, label, zone, and detection score
- Enables searching via hashtags in Telegram
- Provides prefetching for smooth timeline playback

## Prerequisites

1. **Create a Telegram Bot**
   - Message [@BotFather](https://t.me/BotFather) on Telegram
   - Send `/newbot` and follow the prompts
   - Copy the bot token (format: `123456789:ABC-DEF1234ghIkl-zyx57W2v1u123ew11`)

2. **Create a Group/Channel**
   - Create a new Telegram group or channel
   - Add your bot as an administrator with "Post Messages" permission

3. **Get the Chat ID**
   - Add [@RawDataBot](https://t.me/RawDataBot) to your group temporarily
   - It will show you the chat ID (negative number for groups)
   - Remove RawDataBot after getting the ID

## Configuration

Add to your `config.yml`:

```yaml
telegram:
  enabled: true
  bot_token: "{FRIGATE_TELEGRAM_BOT_TOKEN}"  # Environment variable
  chat_id: -1001234567890  # Your group/channel ID

  # Upload settings
  upload_clips: true
  upload_snapshots: true
  upload_thumbnails: false

  # Filtering (empty = all)
  min_score: 0.7          # Only upload high-confidence detections
  labels:                 # Specific labels only
    - person
    - car
  cameras:                # Specific cameras only
    - front_door
    - driveway
  zones:                  # Only events entering these zones
    - yard
    - entrance

  # Cache settings
  cache_days: 7           # Keep files locally for 7 days
  cache_size_gb: 10.0     # Max 10GB local cache
  prefetch_enabled: true  # Preload nearby media

  # Upload behavior
  retry_attempts: 3
  concurrent_uploads: 2
  delete_local_after_upload: false  # Keep local copies
```

### Environment Variables

For security, use environment variables for sensitive values:

```bash
export FRIGATE_TELEGRAM_BOT_TOKEN="123456789:ABC-DEF..."
```

## Large Files (>50MB)

The standard Telegram Bot API limits files to 50MB. For larger clips, you have two options:

### Option 1: Local Bot API Server (Recommended)

Run Telegram's local-bot-api as a Docker container to remove size limits (up to 2GB):

```yaml
services:
  telegram-bot-api:
    image: aiogram/telegram-bot-api:latest
    environment:
      TELEGRAM_API_ID: "your_api_id"      # Get from my.telegram.org
      TELEGRAM_API_HASH: "your_api_hash"
      TELEGRAM_LOCAL: "true"
    ports:
      - "8081:8081"
    volumes:
      - telegram-bot-api-data:/var/lib/telegram-bot-api
```

Then configure Frigate to use it:

```yaml
telegram:
  api_server: "http://telegram-bot-api:8081"
```

### Option 2: Document Upload

Files exceeding 50MB are automatically uploaded as documents (not videos), which preserves the full file but loses inline playback in Telegram.

## Message Format

Uploaded media includes searchable captions:

```
#person #front_door #driveway
Score: 95% | 2024-01-15 14:32:15
Zones: driveway, walkway
Identified: John (face recognition)
```

**Hashtags** enable searching in Telegram:
- `#person` - Search all person detections
- `#front_door` - Search all events from front_door camera
- `#driveway` - Search events in driveway zone

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/telegram/status` | GET | Get sync status, queue depth, cache stats |
| `/api/telegram/sync/{event_id}` | POST | Manually trigger upload for an event |
| `/api/telegram/media/{event_id}/{type}` | GET | Stream media from Telegram cache |
| `/api/telegram/sync/{event_id}` | DELETE | Delete from Telegram |
| `/api/telegram/backfill` | POST | Upload historical events |

### Status Response Example

```json
{
  "enabled": true,
  "connected": true,
  "queue_depth": 3,
  "total_uploaded": 1547,
  "cache_stats": {
    "size_gb": 4.2,
    "files": 892,
    "hit_rate": 0.87
  },
  "last_upload": "2024-01-15T14:32:15Z"
}
```

## Troubleshooting

### Bot Not Responding
- Verify bot token is correct
- Ensure bot is added to the group as admin
- Check Frigate logs: `docker logs frigate 2>&1 | grep telegram`

### Upload Failures
- Check internet connectivity
- Verify `chat_id` is correct (negative for groups)
- Ensure bot has "Post Messages" permission

### Cache Issues
- Check available disk space
- Verify cache directory permissions
- Reduce `cache_size_gb` if storage is limited

### Performance
- Reduce `concurrent_uploads` if bandwidth is limited
- Increase `min_score` to reduce upload volume
- Filter by specific cameras/labels to reduce uploads

## Best Practices

1. **Storage Management**: Set appropriate `cache_days` and `cache_size_gb` based on your storage
2. **Filtering**: Use `min_score` filtering to avoid uploading low-quality detections
3. **Bandwidth**: Start with `concurrent_uploads: 1` and increase if stable
4. **Backup**: Don't enable `delete_local_after_upload` until you verify uploads are working
5. **Searching**: Use consistent camera and zone naming for effective Telegram searches

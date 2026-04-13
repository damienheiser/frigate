# frigate-hedon System Tests

End-to-end smoke tests for the integrated `frigate-hedon` image. The suite
brings up a camera-less Frigate container via docker-compose, then verifies
that the six integrated custom features, the RF-DETR model type, and the
embedded go2rtc-hksv binary are all present and wired correctly.

## Prerequisites

- `frigate-hedon:dev` image available locally (built by Phase 10)
- Docker Engine with the `compose` plugin
- Python 3.10+ and `pytest`
- Host ports 5000 and 1984 free

## Run

```bash
pip install pytest
cd <frigate root>
pytest tests/system/ -v
```

Or via the Makefile:

```bash
make system_test
```

The session fixture runs `docker compose up -d` before the first test and
`docker compose down -v` after the last one, so no manual stack management
is required. If the container fails to become healthy within two minutes,
the fixture dumps `docker compose logs` and fails the session so the cause
is visible in CI output.

## What it checks

| # | Test                                      | What it verifies                                                      |
|---|-------------------------------------------|-----------------------------------------------------------------------|
| 1 | `test_go2rtc_binary_reports_hksv_build`   | `/usr/local/go2rtc/bin/go2rtc` contains the `hksv` build string       |
| 2 | `test_rfdetr_model_type_registered`       | `ModelTypeEnum.rfdetr` imports from `frigate.detectors.detector_config` |
| 3 | `test_discovery_api_responds`             | `GET /api/discovery/status` returns a JSON object with `enabled`       |
| 4 | `test_telegram_config_section_present`    | `FrigateConfig.model_fields` contains `telegram`                       |
| 5 | `test_persistent_identity_api_registered` | `GET /api/identities` is registered (not 404)                          |
| 6 | `test_cross_camera_reid_config_section_present` | `FrigateConfig.model_fields` contains `cross_camera_reid`        |
| 7 | `test_http_ptz_auth_mode_enum_has_vendor_values` | `OnvifAuthModeEnum` has `hikvision_http`, `dahua_http`, `reolink_http` |
| 8 | `test_ptz_patrol_config_loadable`         | `PtzPatrolConfig` imports with an `enabled` field                      |

## Design notes

- The container exposes nginx's internal unauthenticated listen port (5000)
  instead of the external port (8971). The test config sets
  `auth.enabled: false` anyway, but 5000 sidesteps cookie handling entirely.
- Tests that introspect Python classes use `docker compose exec` to run
  `python3 -c` inside the container — that's the most reliable way to
  verify "the integrated code is really on disk inside the image" without
  duplicating import paths on the host.
- `pull_policy: never` in the compose file means a missing image fails fast
  with a clear error rather than hanging on a registry fetch.

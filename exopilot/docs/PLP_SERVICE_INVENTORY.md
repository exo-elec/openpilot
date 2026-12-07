# PLP v5 Service Inventory & Transport Parity Matrix

Updated: 2026-12-07. Source of truth for message numbers: [`exopilot/system/plp/registry.json`](../system/plp/registry.json) (mirrored in `navpilot/packages/plp/registry/plp_registry.json`).

## Invariants (Slice 2 acceptance gates)

1. **No unbacked advertisement.** A peer may advertise a service in `core.hello` **only** when every active message it accepts or emits for that service is wired to a working handler. Registry membership alone is never permission to advertise a service.
2. **USB is a strict superset of BLE.** On a host with identical feature permissions (e.g., EOP10/01M/02M with both USB `plpd` and BLE `plp_gatt`), USB advertises at least every service advertised over BLE, with equal or higher negotiated payload limits (`max_payload`: `16384` B on USB vs `512` B on BLE) and rates.
3. **Direction enforcement.** `PlpSession` enforces `p2d` / `d2p` directions from `registry.json` on both peers and rejects reversed requests with `wrong_direction`.
4. **Trust boundary.**
   - **USB (`link="usb"`):** Physical USB-C gadget subnet (`192.168.60.0/24`, port `5601`) is the trust anchor; `payload_crc=false` (TCP/USB transport protects payload integrity).
   - **BLE (`link="ble"`):** BlueZ GATT service `0ac2bfc2-457f-4979-b921-4ff0946bd329` requires encrypted/bonded link (`encrypt-write`, `encrypt-read`); `payload_crc=true` (catches dropped ATT notification boundaries).
5. **Strict JSON & advisory boundary.** All numeric fields must be finite (`allow_nan=False`). Malformed payloads or unknown enum values return `bad_payload` without tearing down the session. PLP never carries driving-model inference frames (those stay on the separate inference transport) and never overrides vehicle safety interlocks.

## Service Summary Matrix

| Service ID | Name | Host (NGP10 USB `plpd`) | Host (EOP10+ USB `plpd` & BLE `plp_gatt`) | Phone (`navpilot` `packages/plp` + `Client`) | Target Rate (USB / BLE) | Auth / Trust | Status |
|---:|---|---|---|---|---|---|---|
| 0 | `core` | `PlpSession` (`hello`, `ping`) | `PlpSession` (`hello`, `ping`) | `PlpSession` + `PlpTcpLink` | on connect / 0.33 Hz ping | Link trust | **Implemented** |
| 1 | `device` | `CompanionHandlers` (`capabilities` → `info`) | `CompanionHandlers` (`capabilities` → `info`) | `PlpDevice` → `Client.capabilities` | on connect / on change | Link trust | **Implemented** |
| 2 | `vehicle` | `CompanionHandlers` (`telemetry` d2p) | `CompanionHandlers` (`telemetry` d2p) | `PlpVehicle` → `Client.telemetryStream` | 10 Hz / 5–10 Hz | Link trust | **Implemented (telemetry); OBD/info planned** |
| 3 | `nav` | — (not advertised yet) | — (stays on legacy NCP v4.1 until host handler lands) | **`PlpNav`** (`navigate`/`cancel`/`route`/`guidance`/`favorites`/`traffic`/`convoy_*`) wired in `Client` & `RoutingService` with NCP fallback | event / 1 Hz | Paired / Link | **Phone implemented; host planned** |
| 4 | `drive` | `CompanionHandlers` (`profile` p2d req, `adas_state` d2p) | `CompanionHandlers` (`profile` p2d req, `adas_state` d2p) | **`PlpDrive`** ↔ `Client` (`profile` + `adas_state` active; `sendMission` & `onAlert` → `SafetyAlertBanner` wired on phone) | on demand / 5–10 Hz | Link trust | **Active (`profile` + `adas_state`); `mission`/`alert` phone-ready, host planned** |
| 5 | `perception` | — (not advertised on comma 3; no corner radar) | `CompanionHandlers` (`blind_spot` d2p, `radar_pair_control` p2d req, `radar_pair_status` d2p) | **`PlpPerception`** ↔ `Client` (`blind_spot` + `radar_pair_*` active; additive `onScene` `(5, 4)` → `RealityViewCanvas` phone-ready) | 10–20 Hz / 5–10 Hz (pair status 1 Hz open) | Link trust | **Active (EOP10+ corner radar); `scene` phone-ready, host planned** |
| 6 | `auth` | — (not advertised) | — (stays on legacy NCP v4.1) | — (stays on NCP v4.1) | on pair | Encrypted BLE / Link | **Planned (3 retired slots)** |
| 7 | `voice` | — (not advertised) | — (stays on legacy NCP v4.1) | — (stays on NCP v4.1) | on demand | Paired / Link | **Planned** |
| 8 | `locate` | `LocateSink` (`gnss_fix`, `map_horizon`) | `LocateSink` (`gnss_fix`, `map_horizon`) | `PlpLocate` ← `Client.sendGnssFix` / `sendMapHorizon` | 1–5 Hz fix / 0.2–1 Hz horizon | Link trust | **Implemented** |
| 9 | `system` | — (not advertised) | — (stays on legacy NCP v4.1) | — (stays on NCP v4.1) | 1 Hz | Link trust | **Planned** |

## Complete Message Registry Inventory (42 Registered + Additive `(5, 4)` Phone-GPU Scene Slot)

| Key | Full Name | Legacy v4 | Dir | Kind | Channel | Payload Contract (JSON) | Host Handler | Phone Handler | State |
|---|---|---|---|---|---|---|---|---|---|
| `(0, 1)` | `core.hello` | — | `both` | req/resp | `0` control | `{version, encodings, max_payload, max_message, payload_crc, services, link}` | `PlpSession._on_hello` | `PlpSession._onHello` | **Active** |
| `(0, 2)` | `core.ping` | `0x40`/`0x41` | `both` | req/resp | `0` control | opaque echo bytes | `PlpSession._dispatch` | `PlpSession.request` | **Active** |
| `(1, 1)` | `device.capabilities` | `0x00` | `p2d` | request | `2` interactive | `{}` (optional metadata) | `CompanionHandlers._on_capabilities` | `PlpDevice.requestCapabilities` | **Active** |
| `(1, 2)` | `device.info` | `0x01`/`0x35` | `d2p` | response/notify | `2` interactive | `{protocolVersion, deviceType, platform, hardware, requiresPairing, isPaired, supportsMode22, supportedOBDModes, supportedServices, supportedVehicles}` | `CompanionHandlers.device_info` | `PlpDevice.onDeviceInfo` → `DeviceCapabilities.fromJson` | **Active** |
| `(2, 1)` | `vehicle.telemetry` | `0x10` | `d2p` | notify | `1` realtime | `{speedMps, steeringAngleDeg, gear, leftTurnSignal?, rightTurnSignal?, timestamp, ...OBD/EV fields}` | `CompanionHandlers.send_vehicle_telemetry` | `PlpVehicle.onTelemetry` → `VehicleData.fromTelemetryMap` | **Active** |
| `(2, 2)` | `vehicle.info` | `0x24`/`0x34` | `both` | req/resp | `2` interactive | `{vin, vehicleType, make, ...}` | Planned (`obdState` bridge) | Planned | Planned |
| `(2, 3)` | `vehicle.control` | `0x25` | `p2d` | request | `2` interactive | Reserved vehicle control | Planned | Planned | Planned |
| `(2, 4)` | `vehicle.obd_request` | `0x2D` | `p2d` | request | `2` interactive | `{command}` | Planned (`obdCommand` pub) | Planned | Planned |
| `(2, 5)` | `vehicle.data` | `0x2E` | `p2d` | notify | `1` realtime | Interpreted OBD `VehicleData` | Planned (`ncpVehicleData` pub) | Planned | Planned |
| `(3, 1)` | `nav.guidance` | `0x11` | `d2p` | notify | `2` interactive | Next maneuver instruction (`instruction`, `roadName`, `distanceM`, `duration`, `type`) | Planned | `PlpNav.onGuidance` → `Client.navStream` → `RoutingService` | **Phone-ready** |
| `(3, 2)` | `nav.route` | `0x15` | `d2p` | notify | `3` bulk | Route geometry polyline (`coordinates`, `maneuvers`, `distanceRemainingM`, `timeRemainingS`) | Planned | `PlpNav.onRoute` → `Client.navStream` → `RoutingService` | **Phone-ready** |
| `(3, 3)` | `nav.navigate` | `0x20` | `p2d` | request | `2` interactive | `{latitude, longitude, name?, address?, waypoints?, arrivalOption?}` | Planned | `PlpNav.sendNavigate` ← `Client.sendNavigate` | **Phone-ready** |
| `(3, 4)` | `nav.cancel` | `0x21` | `p2d` | request | `2` interactive | `{}` | Planned | `PlpNav.sendCancel` ← `Client.sendCancelNav` | **Phone-ready** |
| `(3, 5)` | `nav.favorites` | `0x26` | `p2d` | notify | `3` bulk | `{favorites: [...]}` | Planned | `PlpNav.sendFavorites` ← `Client.sendSyncFavorites` | **Phone-ready** |
| `(3, 6)` | `nav.traffic` | `0x27` | `p2d` | notify | `3` bulk | `{segments: [...], timestamp}` | Planned | `PlpNav.sendTraffic` ← `Client.sendTrafficUpdate` | **Phone-ready** |
| `(3, 7)` | `nav.search` | `0x50`/`0x51` | `both` | req/resp | `2` interactive | Place search request/response | Planned | Planned | Planned |
| `(3, 8)` | `nav.convoy_lead` | `0x70` | `p2d` | notify | `2` interactive | `{friendId, latitude, longitude, accuracy?, speed?, heading?}` | Planned | `PlpNav.sendConvoyLead` ← `Client.sendConvoyLead` | **Phone-ready** |
| `(3, 9)` | `nav.convoy_cancel` | `0x71` | `p2d` | notify | `2` interactive | `{}` | Planned | `PlpNav.sendConvoyCancel` ← `Client.sendConvoyCancel` | **Phone-ready** |
| `(3, 10)` | `nav.convoy_status` | `0x72` | `d2p` | notify | `2` interactive | Follow status | Planned | `PlpNav.onConvoyStatus` → `Client.convoyStatusStream` | **Phone-ready** |
| `(4, 1)` | `drive.profile` | `0x22` | `p2d` | request | `2` interactive | req: `{profile, accelLimit?, maxSpeed?, jerk*?, followDistance?}` / resp: `{ok, profile, driveMode, personality}` | `CompanionHandlers._on_drive_profile` | `PlpDrive.setProfile` ← `Client.sendDrivingProfile` | **Active** |
| `(4, 2)` | `drive.mission` | `0x23` | `p2d` | request | `2` interactive | `{guidanceType, message?, targetSoc?, suggestedSpeed?}` (supports `arrival_option`, `convoy_ping`) | Planned | `PlpDrive.sendMission` ← `Client.sendMissionGuidance` | **Phone-ready** |
| `(4, 3)` | `drive.adas_state` | `0x12` | `d2p` | notify | `1` realtime | `{enabled, state, engaged, vCruise, latActive, longActive}` | `CompanionHandlers.send_adas_state` | `PlpDrive.onAdasState` → `Client.adasStateStream` / `adasModelStream` | **Active** |
| `(4, 4)` | `drive.alert` | `0x13` | `d2p` | notify | `1` realtime | `{active, severity, alertText1/title, alertText2/subtitle, code?}` | Planned | `PlpDrive.onAlert` → `SafetyAlertModel` → `SafetyAlertBanner` | **Phone-ready** |
| `(5, 1)` | `perception.blind_spot` | `0x0602` | `d2p` | notify | `1` realtime | `{valid, left, right, rearCrossTraffic, lcaBlocked, radarPresence, radarUnknown}` | `CompanionHandlers.send_blind_spot` | `PlpPerception.onBlindSpot` → `BlindSpotModel.fromJson` | **Active (EOP10+)** |
| `(5, 2)` | `perception.radar_pair_control` | `0x0610` | `p2d` | request | `2` interactive | req: `{open: bool}` / resp: `{ok: true, open: bool}` | `CompanionHandlers._on_radar_pair_control` | `PlpPerception.setRadarPairControl` ← `Client.sendRadarPairControl` | **Active (EOP10+)** |
| `(5, 3)` | `perception.radar_pair_status` | `0x0611` | `d2p` | notify | `2` interactive | `{windowOpen, pairs, candidates}` | `CompanionHandlers.send_radar_pair_status` | `PlpPerception.onRadarPairStatus` → `RadarPairStatusModel.fromJson` | **Active (EOP10+)** |
| `(5, 4)` | `perception.scene` *(additive)* | — | `d2p` | notify | `1` realtime | `{pathCurvature?, speedLimitKph?, leftLaneProb?, rightLaneProb?, leadDistanceM?, actors: [{id, kind, x, y, vRel?, isLead?, alert?}]}` | Planned (`modelV2`/`radarState`/`stereoObjects` publisher) | `PlpPerception.onScene` → `PerceptionSceneModel` → `RealityViewCanvas` | **Phone-ready** |
| `(6, 1)` | `auth.handshake` | `0x2A` | `p2d` | request | — | Retired (reserved) | — | — | **Retired** |
| `(6, 2)` | `auth.pair` | `0x2B`/`0x36` | `both` | req/resp | `2` interactive | `{code}` → `{success, error?}` | Planned | Planned | Planned |
| `(6, 3)` | `auth.unpair` | `0x2C` | `p2d` | request | `2` interactive | `{}` | Planned | Planned | Planned |
| `(6, 4)` | `auth.device_id` | `0x60` | `d2p` | notify | `2` interactive | Hardware device ID | Planned | Planned | Planned |
| `(6, 5)` | `auth.subscription` | `0x61` | `d2p` | notify | `2` interactive | Subscription tier state | Planned | Planned | Planned |
| `(6, 6)` | `auth.token_validate` | `0x62` | `d2p` | notify | `2` interactive | Token validation result | Planned | Planned | Planned |
| `(6, 7)` | `auth.oauth_status` | `0x63` | `d2p` | notify | — | Retired (reserved) | — | — | **Retired** |
| `(6, 8)` | `auth.device_credential` | `0x64` | `p2d` | notify | `2` interactive | `{credential, deviceId}` | Planned | Planned | Planned |
| `(6, 9)` | `auth.oauth_token` | `0x2F` | `p2d` | notify | — | Retired (reserved) | — | — | **Retired** |
| `(7, 1)` | `voice.intent` | `0x28` | `p2d` | notify | `2` interactive | `{action, params?, commandId?}` | Planned | Planned | Planned |
| `(7, 2)` | `voice.tts` | `0x29` | `d2p` | request | `2` interactive | `{text, priority, interrupt}` | Planned | Planned | Planned |
| `(8, 1)` | `locate.gnss_fix` | `0x0620` | `p2d` | notify | `1` realtime | `{t_ms, lat, lon, h_acc, alt?, speed?, bearing?, sats?, source?, mount?}` | `LocateSink._gnss_fix` | `PlpLocate.sendGnssFix` ← `Client.sendGnssFix` | **Active** |
| `(8, 2)` | `locate.map_horizon` | `0x0621` | `p2d` | notify | `3` bulk | `{horizon_id, route_id, map_version, source, start_s, length_m, end_of_route, ttl_s, polyline, speed_limits, ...}` | `LocateSink._map_horizon` | `PlpLocate.sendMapHorizon` ← `Client.sendMapHorizon` | **Active** |
| `(9, 1)` | `system.health` | `0x14` | `d2p` | notify | `2` interactive | `{cpuTempC?, gpuTempC?, freeSpacePercent?, memoryUsagePercent?}` | Planned | Planned | Planned |
| `(9, 2)` | `system.status` | `0x33` | `d2p` | response | `2` interactive | Generic status response | Planned | Planned | Planned |
| `(9, 3)` | `system.data` | `0x32` | `d2p` | response | `2` interactive | Generic data response | Planned | Planned | Planned |

## Profile Mapping (`drive.profile`)

| Incoming `profile` | `LongitudinalPersonality` | `DriveMode` preset |
|---|---:|---|
| `aggressive`, `sport` | `0` (`aggressive`) | `sport` |
| `standard`, `normal`, `adaptive` | `1` (`standard`) | `normal` |
| `relaxed`, `eco` | `2` (`relaxed`) | `eco` |
| `traffic`, `range_saver` | `3` (`traffic` / relaxed) | `eco` |
| Any other string or non-finite numeric parameter | Rejected (`KIND_ERROR`, `code="bad_payload"`) | Unchanged |

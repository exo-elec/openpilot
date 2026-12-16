#!/usr/bin/env python3
"""BLE GATT central for ESP32-S3 corner radars — publishes cereal `radarCornerTracks`.

This module is the BLE CENTRAL counterpart to plp_gatt.py (which is the
PERIPHERAL for NavPilot). It connects to up to 4 ESP32-S3
corner radar nodes, each of which runs an on-node Kalman tracker with
occlusion coasting and streams the resulting tracked-object list over GATT
notifications, in a wire shape strictly matching the real NanoRadarCore
Radar3D vendor protocol (id/range/velocity/azimuth/elevation/SNR). Cross-repo
reference: ESP32_RADAR/docs/ble-tracked-objects.md.

GATT CONTRACT (the ESP32 firmware stage-2 BLE server implements against this)
============================================================================
    Service:  7DC4D9A1-E436-4A4F-A191-E7361E7C5F23  (custom, EOP corner radar)
    Char:     D907C96A-E0DE-400F-A0A3-B665E72D120F  (notify only, one frame per
                                                     notification, up to 20 Hz)

Each notification carries ONE binary datagram, little-endian throughout:

    Header (8 bytes):
        u8  corner_id        0=FL, 1=FR, 2=RL, 3=RR, 0xFF=unresolved strap
        u8  count            0..12 object records following
        u16 seq              monotonic per-node frame counter, wraps at 65536
        u32 capture_time_us  esp_timer_get_time() at CFAR/track completion —
                             monotonic per node, NOT wall-clock, NOT synced
                             across corners

    Object record (14 bytes) × count — 2026-09-16 redesign, strictly
    vendor-alike (matches the real NanoRadarCore Radar3D protocol's own
    id/P/R/V/A/E fields exactly, see ESP32_RADAR's wire_format.h):
        u32 track_id         Kalman-confirmed, stable within a boot
        i16 range_cm         range_m * 100 — true leveled 3D range, NOT
                             ground-flattened
        i16 vel_mps_x100     vRel * 100, NEGATIVE = approaching (radial only)
        i16 azimuth_deg_x10  azimuth * 10, 0=forward, +left, LEVELED
        i16 elevation_deg_x10 elevation * 10, 0=boresight, +up, LEVELED
        i16 snr_db_x10       snr * 10

    existence_prob/flags(measured/is_static/ttc_valid)/ttc_ms are GONE as of
    2026-09-16 — the on-node Kalman filter + occlusion coasting that
    produces track_id/range/azimuth/elevation/velocity is unchanged (still
    the most reliable data the node can deliver), but those wire-level
    value-adds had no equivalent in the real sensor's own protocol and were
    removed as dead code. TTC specifically has NO replacement: it needed the
    Cartesian [vx,vy] the node's Kalman tracker holds, which was never on
    the wire either and cannot be reconstructed from radial velocity alone
    — see _fill_objects()'s and _publish()'s comments below for how this
    module degrades (existenceProb/ttcS -> NaN, ttcValid -> False, measured
    -> True, dynProp -> assume-moving; downstream safetyd consumers fall
    back to their distance-only zone, the same path already built for a
    pre-TTC node).

HOST → NODE VEHICLE STATE (2026-09-23, ESP32_RADAR docs/ble-link.md)
    Char:     35B582CD-D335-444B-8F38-715DCC5AFE85  (write / write-without-
              response; the node requires an ENCRYPTED link and only accepts
              writes from the connection that subscribed to objects)
    10 bytes, little-endian: u8 seq, u8 flags (bit0 = valid),
    i16 speed_mps_x100 (>= 0), i16 yaw_rate_mradps (+ = turning left, ISO
    8855), u32 capture_time_us (host monotonic, not comparable to the node's
    clock). Written by _send_vehicle_state() at VEHICLE_STATE_HZ to every
    connected node: speed from carState.vEgo, yaw rate from locationd's
    livePose (device frame, z down → negated). The node treats a record as
    fresh for ~250 ms and falls back to its own IMU otherwise, so a record
    with flags=0 (no trustworthy input) is the correct way to say "unknown".
    BLE is the node's critical link: speed/yaw never go over WiFi.
    (A command characteristic, B188013B-BE48-48C1-870D-0F4933F5049C, also
    exists for params/calibration; this module does not use it — service
    tooling does, see ESP32_RADAR tools/ble_bench.py.)

Max 12 objects per datagram → 8 + 12*14 = 176 bytes, fitting a 244-byte
BLE 5 ATT MTU with margin. Fixed-point conventions (cm, deg×10, x100
scalings) deliberately mirror ESP32_RADAR/00_common/wire_format so both
repositories share one house convention.

PAIRING: ESP32 corner nodes MUST use no-input-no-output (Just-Works) BLE
pairing — they have no display/keyboard. BlueZ handles Just-Works bonding
automatically under the existing DisplayOnly pairing agent; no PIN is ever
involved on this path.

PAIR SET (CornerPairTable): a node's BLE public address is its factory eFuse
BT MAC — unique per IC, stable across flashes/OTA — so it is the UNIT
identity, while the corner_id in each datagram (from the resistor strap) is
the POSITION identity. Every valid datagram teaches the table
{ble_address: corner_id}, persisted in the BLECornerPairs param (JSON) so the
mapping survives restarts — the BLE analogue of the WiFi fleet's MAC pairing
(hostapd macaddr_acl + exopilot's pair_corner_nodes.sh). Conflict semantics
(kept deliberately simple):
    - corner_id from the strap is AUTHORITATIVE (see the multi-corner rule below).
    - one address MAY serve several corners (CornerPilot paired-radar
      gateway: two radars, two corner ids, one BLE link). A further corner
      from a known address is added, not substituted; the param stores a
      bare int for one corner and a list for several. A moved unit leaves its
      old corner in the set (clear BLECornerPairs to re-learn).
    - snr_db_x10 == -32768 means "SNR not reported" and is published as NaN.
    - if two different addresses claim the SAME corner simultaneously, both
      stay connected with a warning logged; the per-corner liveness logic
      (CORNER_STALE_S) already arbitrates whose frames get published.

AUTHORIZATION (mirrors the WiFi fleet's hostapd MAC-ACL semantics — only
known units may feed openpilot). A sender is authorized if:
    - its address is already in the pair set, OR
    - the pair set is EMPTY (first-run bootstrap: with nothing paired yet,
      any unit may be learned — otherwise the fleet could never be
      commissioned), OR
    - BLERadarPairingOpen=1 (pairing window open).
Operator workflow — same ritual as exopilot's pair_corner_nodes.sh adding a
MAC to ap0.accept: set BLERadarPairingOpen=1 during calibration/pairing,
power the node, confirm `paired <addr> → corner <name>` in the log, then set
it back to 0. Enforcement is applied twice (defense in depth): the connect
sweep skips unauthorized peripherals, and the frame path drops their
datagrams before any corner state is touched.
NOTE: this is a host-side SOFTWARE check — BLE gating here is NOT
radio-level admission control. WiFi's MAC ACL (hostapd denies association)
remains the stronger boundary; a rogue BLE peripheral can still occupy the
link layer, it just never reaches radarCornerTracks.
BLERadarPairingOpen is deliberately NOT BluetoothPairWindow — the latter
is the PHONE discoverable window in bluetoothd.py, a different concern.

CROSS-VEHICLE CONFUSION PROTECTION (parking-lot threat): a neighboring
identical fleet vehicle's corner nodes advertise the SAME service UUID. The
gate above protects us AFTER pairing; the gap is during bootstrap or an open
pairing window, when a NEIGHBOR's node could be learned. So learning a NEW
unit additionally requires these eligibility factors:
    1. DWELL (presence stability) — the candidate is continuously observed
       advertising for >= PAIR_DWELL_S; disappearing resets the timer.
       (TPMS auto-learn precedent: sustained presence before adoption.)
    2. IDENTITY (THE identity mechanism) — the node's BLE scan response
       carries manufacturer data [u16 LE company id 0x02E5 (Espressif)]
       [6-byte WiFi STA MAC]; the claimed MAC must be in OUR vehicle's
       roster: the WiFi MAC ACL (/etc/hostapd/ap0.accept, maintained by
       pair_corner_nodes.sh; 02M only, the only hardware with the
       corner-node WiFi antenna) UNION the BLERadarRoster param. The param
       exists for BLE-only nodes (ESP32_RADAR dev/TR13 has no WiFi, so it
       never joins the AP and pair_corner_nodes.sh cannot learn it): the
       operator enters the factory WiFi STA MAC from the unit's label /
       boot log. A neighbor's node claims a MAC in the NEIGHBOR's roster,
       not ours.
    3. RSSI — ADVISORY ONLY, never a gate. BLE RSSI error is 1-10 m: a
       neighbor one parking slot over would pass any threshold, and an own
       node with an obstructed host antenna could fail one. RSSI is not
       distance. An eligible candidate with RSSI < PAIR_RSSI_DBM gets a
       rate-limited anomaly warning ("check antenna/placement") — the frame
       is NEVER held on RSSI alone.
If both roster sources are absent/empty (dev PC!) the identity factor is skipped
and eligibility degrades to dwell-only — ONE warning is logged at startup,
because without the roster cross-vehicle protection is much weaker
(presence-based only). An already-paired unit is trusted WITHOUT
re-qualification: it proved its identity when it was learned.

MSGQ SINGLE-PUBLISHER WARNING: msgq allows exactly ONE publisher per
service. When BluetoothRadarEnabled is set, THIS module owns `radarCornerTracks`.
Any other corner-radar daemon (e.g. a WiFi/UDP point-cloud receiver)
MUST NOT publish `radarCornerTracks` at the same time or msgq will reject one of them.
"""
from __future__ import annotations

import base64
import json
import logging
import math
import re
import struct
import threading
import time
import zlib

try:
    import dbus
    import dbus.mainloop.glib
    from gi.repository import GLib
    DBUS_AVAILABLE = True
except ImportError:
    dbus = None
    GLib = None
    DBUS_AVAILABLE = False

try:
    import cereal.messaging as messaging
    from openpilot.common.params import Params
except ImportError:
    messaging = None
    Params = None

try:
    from hal.drivers.radar.radar_ble import CORNER_UNKNOWN, decode_object_datagram
    HAL_RADAR2D_AVAILABLE = True
except ImportError:
    HAL_RADAR2D_AVAILABLE = False
    CORNER_UNKNOWN = 0xFF

    def decode_object_datagram(_data: bytes) -> dict | None:
        return None

logger = logging.getLogger('bluetoothd.ble_central')

# ── GATT contract UUIDs (see module docstring — cross-repo contract) ──────────
RADAR_SERVICE_UUID = '7dc4d9a1-e436-4a4f-a191-e7361e7c5f23'
RADAR_OBJECTS_CHAR_UUID = 'd907c96a-e0de-400f-a0a3-b665e72d120f'
RADAR_VEHICLE_STATE_CHAR_UUID = '35b582cd-d335-444b-8f38-715dcc5afe85'
# CornerPilot IWR6843AOP + EFR32MG26 gateway characteristics (CornerPilotGateway/gatt_configuration.btconf)
RADAR_LINK_STATUS_CHAR_UUID = '353c5cd0-928a-4b5b-add6-b4590a7eda55'  # read-only 36 B Link Status v3
RADAR_COMMISSION_CHAR_UUID = '5b2c6c9e-4b5a-4e0b-9e6d-2c1d8b7a0f43'   # write-only 64 B parked-only CPG1 NVM3 blob
RADAR_POINTS_CHAR_UUID = '8a4e2f10-6c3b-4d8e-9a51-7f2e1c4b8d90'       # optional notify: compact 4D point dots (<=172 B)

# ── CornerPilot Compact 4D Point-Dot BLE wire codec (corner_points.h/.c) ────
POINTS_HEADER_STRUCT = struct.Struct('<BBBBHIH')  # 12 B: corner_id, count, dropped, flags, seq, capture_us, reserved
POINTS_RECORD_STRUCT = struct.Struct('<HhbbBB')   # 8 B: range_cm, az_x10(+left), el_deg(+up), vel_x2, snr_db, pt_flags
POINTS_FLAG_VALID = 0x01
PT_FLAG_STATIC = 0x01
PT_FLAG_TRACKED = 0x02
MAX_POINTS_PER_DATAGRAM = 20
POINTS_STALE_S = 0.35           # 3.5 periods at 10 Hz staggered point rate (<= CORNER_STALE_S)

# ── CornerPilot Link Status v3 & CPG1 Commissioning wire codecs ──────────────
LINK_STATUS_V1_STRUCT = struct.Struct('<BBHHHIII')              # 20 B (legacy v1)
LINK_STATUS_V3_STRUCT = struct.Struct('<BBHHHIIIIBBBBII')       # 36 B (CornerPilot v3)
CPG1_MAGIC = b'CPG1'
CPG1_SIZE = 64
CPG1_BODY_STRUCT = struct.Struct('<4sBBBB' + 'hhhhhh' * 2 + 'HHH' * 2 + 'HHHHHH' + 'I')
COMMISSION_REQ_PARAM = 'BLERadarCommissionReq'

# ── Host → node vehicle state (see module docstring) ─────────────────────────
VEHICLE_STATE_STRUCT = struct.Struct('<BBhhI')  # seq, flags, speed x100, yaw mrad/s, t_us
VEHICLE_STATE_FLAG_VALID = 0x01
VEHICLE_STATE_HZ = 10.0         # node staleness gate is ~250 ms → 2.5 periods

# ── BlueZ / D-Bus interfaces ──────────────────────────────────────────────────
BLUEZ_SVC       = 'org.bluez'
ADAPTER_IFACE   = 'org.bluez.Adapter1'
DEVICE_IFACE    = 'org.bluez.Device1'
GATT_CHAR_IFACE = 'org.bluez.GattCharacteristic1'
PROPS_IFACE     = 'org.freedesktop.DBus.Properties'
OBJMGR_IFACE    = 'org.freedesktop.DBus.ObjectManager'
ADAPTER_PATH    = '/org/bluez/hci0'

# ── Wire format ─────────────────────────────────────────────────────────────
# Struct layout + decode_object_datagram() live in hal.drivers.radar.radar_ble
# (pure wire decode, no D-Bus/Params — shared-hal ownership pattern, same as
# radar3d.py/radar4d.py in that package). CORNER_UNKNOWN imported above.

CORNER_NAMES = {0: 'FL', 1: 'FR', 2: 'RL', 3: 'RR'}
SNR_UNAVAILABLE_DB = -3276.8   # wire value -32768 / 10 = "SNR not reported"

# BlueZ characteristic paths embed the sender's address:
# /org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF/service000c/char000f
_CHAR_PATH_ADDR_RE = re.compile(r'dev_((?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2})')

# ── Cross-vehicle learn eligibility (see docstring CROSS-VEHICLE section) ────
ESPRESSIF_COMPANY_ID = 0x02E5   # BLE mfg-data company id; nodes append their
                                # 6-byte WiFi STA MAC as the payload
WIFI_PAIR_ROSTER_PATH = '/etc/hostapd/ap0.accept'  # radio-level WiFi MAC ACL
PAIR_DWELL_S = 10.0    # candidate must be continuously observed this long —
                       # with the WiFi-roster identity check, this is the whole
                       # eligibility decision (constants, NOT params: tune in code)
PAIR_RSSI_DBM = -70    # ADVISORY anomaly threshold only — never gates learning:
                       # BLE RSSI error is 1-10 m, so RSSI is not distance

_MAC_RE = re.compile(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}')


def address_from_char_path(path: str | None) -> str | None:
    """Extract the sender BLE address ('AA:BB:CC:DD:EE:FF') from a BlueZ
    characteristic object path, or None if the path doesn't carry one."""
    if not path:
        return None
    m = _CHAR_PATH_ADDR_RE.search(str(path))
    return m.group(1).replace('_', ':').upper() if m else None


def parse_wifi_mac_from_mfg_data(mfg_data) -> str | None:
    """Extract the claimed WiFi STA MAC from BlueZ Device1 ManufacturerData
    (dict of u16 company id → bytes; BlueZ merges advertisement + scan
    response). ESP32 nodes broadcast their 6-byte WiFi STA MAC under
    ESPRESSIF_COMPANY_ID as cross-vehicle identity proof. Pure, D-Bus-free."""
    if not mfg_data:
        return None
    payload = None
    for key, value in mfg_data.items():
        if int(key) == ESPRESSIF_COMPANY_ID:
            payload = bytes(bytearray(value))
            break
    if payload is None or len(payload) < 6:
        return None
    return ':'.join(f'{b:02X}' for b in payload[:6])


def load_wifi_roster(path: str = WIFI_PAIR_ROSTER_PATH) -> set[str] | None:
    """Load our vehicle's paired WiFi MAC roster — one MAC per line, '#'
    comments and blank lines tolerated. Returns None when the file is absent
    or unreadable (dev PC!): the caller logs ONE warning and degrades to
    dwell+RSSI-only eligibility (weaker, proximity-based protection)."""
    try:
        roster: set[str] = set()
        with open(path) as f:
            for line in f:
                line = line.split('#', 1)[0].strip()
                if not line:
                    continue
                mac = line.split()[0].upper()  # tolerate trailing tokens
                if _MAC_RE.fullmatch(mac):
                    roster.add(mac)
        return roster
    except OSError:
        return None


def parse_roster_param(raw) -> set[str]:
    """Parse the BLERadarRoster param: a JSON list of MACs, or MACs separated
    by whitespace/commas ('#' comments allowed). Invalid entries are ignored.
    Pure, D-Bus-free."""
    if not raw:
        return set()
    text = raw.decode() if isinstance(raw, bytes) else str(raw)
    try:
        items = json.loads(text)
        if not isinstance(items, list):
            items = []
    except ValueError:
        items = re.split(r'[\s,]+', '\n'.join(l.split('#', 1)[0] for l in text.splitlines()))
    return {str(m).strip().upper() for m in items if _MAC_RE.fullmatch(str(m).strip().upper())}


def merge_rosters(file_roster: set[str] | None, param_roster: set[str]) -> set[str] | None:
    """Effective identity roster = WiFi MAC ACL ∪ BLERadarRoster. None (degraded,
    dwell-only) only when the file is unreadable AND the param is empty."""
    if file_roster is None and not param_roster:
        return None
    return (file_roster or set()) | param_roster


def encode_vehicle_state(seq: int, speed_mps: float, yaw_rate_radps: float,
                         capture_time_us: int, valid: bool) -> bytes:
    """Host → node vehicle-state record (module docstring). Values are
    clamped to the wire's integer ranges; NaN/inf are encoded as 0 with the
    valid flag cleared. Pure."""
    if not (math.isfinite(speed_mps) and math.isfinite(yaw_rate_radps)):
        speed_mps, yaw_rate_radps, valid = 0.0, 0.0, False
    speed = max(0, min(32767, round(speed_mps * 100.0)))
    yaw = max(-32768, min(32767, round(yaw_rate_radps * 1000.0)))
    return VEHICLE_STATE_STRUCT.pack(seq & 0xFF, VEHICLE_STATE_FLAG_VALID if valid else 0,
                                     speed, yaw, capture_time_us & 0xFFFFFFFF)


def vehicle_state_inputs(car_state_ok: bool, v_ego: float,
                         pose_ok: bool, ang_vel_device_z: float) -> tuple[float, float, bool]:
    """(speed_mps, yaw_rate_radps, valid) from carState + livePose. openpilot's
    device frame is x forward, y right, z DOWN, so vehicle yaw rate
    (+ = turning left) is the NEGATED device-frame z angular velocity. Valid
    only when both inputs are trustworthy — the node then prefers them over
    its own IMU; otherwise flags=0 tells it to fall back. Pure."""
    valid = bool(car_state_ok and pose_ok)
    return (max(0.0, v_ego) if valid else 0.0,
            -ang_vel_device_z if valid else 0.0,
            valid)


def decode_point_datagram(data: bytes | bytearray) -> dict | None:
    """Decode a CornerPilot compact 4D point-dot BLE notification (char 8A4E2F10).

    Wire layout (little-endian, matches CornerPilotGateway/60_presentation/corner_points.c):
        Header (12 B, <BBBBHIH): corner_id, count (0..20), dropped, flags (bit0=valid),
                                 seq, capture_us, reserved
        Point   (8 B, <HhbbBB) x count: range_cm (u16), azimuth_deg_x10 (i16, +left),
                                 elevation_deg (i8, +up), vel_mps_x2 (i8, -64..+63.5 m/s),
                                 snr_db (u8), pt_flags (bit0=static, bit1=tracked).
    Pure, D-Bus-free.
    """
    raw = bytes(data)
    if len(raw) < POINTS_HEADER_STRUCT.size:
        return None
    corner_id, count, dropped, flags, seq, capture_time_us, _reserved = POINTS_HEADER_STRUCT.unpack_from(raw, 0)
    if count > MAX_POINTS_PER_DATAGRAM or (flags & POINTS_FLAG_VALID) == 0:
        return None
    if len(raw) != POINTS_HEADER_STRUCT.size + count * POINTS_RECORD_STRUCT.size:
        return None
    points = []
    offset = POINTS_HEADER_STRUCT.size
    for _ in range(count):
        range_cm, az_x10, el_deg, vel_x2, snr_db, pt_flags = POINTS_RECORD_STRUCT.unpack_from(raw, offset)
        offset += POINTS_RECORD_STRUCT.size
        if range_cm == 0 or abs(az_x10) > 1800 or abs(el_deg) > 90:
            return None
        points.append({
            'rangM': range_cm / 100.0,
            'azimuthDeg': az_x10 / 10.0,
            'elevationDeg': float(el_deg),
            'vRel': vel_x2 * 0.5,
            'snrDb': float(snr_db),
            'isStatic': bool(pt_flags & PT_FLAG_STATIC),
            'tracked': bool(pt_flags & PT_FLAG_TRACKED),
        })
    return {
        'corner_id': int(corner_id),
        'count': int(count),
        'dropped': int(dropped),
        'flags': int(flags),
        'seq': int(seq),
        'capture_time_us': int(capture_time_us),
        'points': points,
    }


def decode_link_status_v3(data: bytes | bytearray) -> dict | None:
    """Decode CornerPilot EFR32MG26 36-byte Link Status v3 (characteristic 353C5CD0)
    or legacy 20-byte v1 into a JSON-ready diagnostic snapshot matching NavPilot's
    `RadarLinkStatus.fromJson` contract. Pure, D-Bus-free."""
    raw = bytes(data)
    if len(raw) == LINK_STATUS_V3_STRUCT.size:
        (version, phy, interval, pdu, mtu,
         notified, dropped_idle, dropped_busy, dropped_unhealthy,
         h0, h1, cfg_flags, corners_packed, fe0, fe1) = LINK_STATUS_V3_STRUCT.unpack(raw)
        if version < 2:
            return None
        c0 = corners_packed & 0x0F
        c1 = (corners_packed >> 4) & 0x0F
        corners = [c for c in (c0, c1) if c in CORNER_NAMES]
        return {
            'version': int(version),
            'phy': int(phy),
            'intervalMs': round(interval * 1.25, 2),
            'pdu': int(pdu),
            'mtu': int(mtu),
            'notified': int(notified),
            'droppedIdle': int(dropped_idle),
            'droppedBusy': int(dropped_busy),
            'droppedUnhealthy': int(dropped_unhealthy),
            'slotHealth': [int(h0), int(h1)],
            'faultEdges': [int(fe0), int(fe1)],
            'calibrated': bool(cfg_flags & 0x01),
            'upsideDown': bool(cfg_flags & 0x02),
            'fromBlob': bool(cfg_flags & 0x04),
            'corners': corners,
        }
    if len(raw) == LINK_STATUS_V1_STRUCT.size:
        version, phy, interval, pdu, mtu, notified, dropped_idle, dropped_busy = LINK_STATUS_V1_STRUCT.unpack(raw)
        if version != 1:
            return None
        return {
            'version': 1,
            'phy': int(phy),
            'intervalMs': round(interval * 1.25, 2),
            'pdu': int(pdu),
            'mtu': int(mtu),
            'notified': int(notified),
            'droppedIdle': int(dropped_idle),
            'droppedBusy': int(dropped_busy),
            'droppedUnhealthy': 0,
            'slotHealth': [],
            'faultEdges': [],
            'calibrated': False,
            'upsideDown': False,
            'fromBlob': False,
            'corners': [],
        }
    return None


def validate_cpg1_blob(blob: bytes | bytearray) -> bool:
    """Validate a 64-byte CornerPilot `CPG1` commissioning blob (magic, version, flags,
    slot roles, reserved zero, and zlib CRC32 over bytes 0..59). Pure, D-Bus-free."""
    raw = bytes(blob)
    if len(raw) != CPG1_SIZE or raw[:4] != CPG1_MAGIC or raw[4] != 1:
        return False
    if (raw[5] & ~0x03) != 0:
        return False
    if (raw[6], raw[7]) not in ((255, 255), (0, 2), (1, 3)):
        return False
    if struct.unpack('<I', raw[56:60])[0] != 0:
        return False
    expected_crc = zlib.crc32(raw[:60]) & 0xFFFFFFFF
    actual_crc = struct.unpack('<I', raw[60:64])[0]
    return expected_crc == actual_crc


DEFAULT_FRONT_TILT_DEG = 30.0


def build_cpg1_commissioning_blob(
    *,
    side: str | None = None,
    corners: tuple[int, ...] | list[int] | None = (),
    separation_deg: float = 90.0,
    yaw_offset_deg: float = 0.0,
    front_deg: float = DEFAULT_FRONT_TILT_DEG,
    vehicle_frame: bool = True,
    calibrated: bool = True,
    upside_down: bool = False,
    mount_x_m: float = 0.0,
    mount_y_m: float = 0.0,
    mount_z_m: float = 0.0,
) -> bytes:
    """Build a CRC32-signed 64-byte `CPG1` commissioning blob matching
    `CornerPilotGateway/70_application/75_core/gateway_config.h`.

    Defaults to vehicle-frame yaws (`vehicle_frame=True`, nominal `front_deg=30.0`
    so left is `+30°/+120°` and right is `-30°/-120°`, plus `yaw_offset_deg` trim),
    matching `corner_commission.py vehicle` and enabling BOTH pair fusion AND EFR32
    BLE `35B582CD` host v_ego forwarding to both IWR6843 radars. Pass
    `vehicle_frame=False` for legacy pair-frame (`0°/±90°`) commissioning."""
    if side is None:
        cset = set(corners or ())
        if cset == {0, 2}:
            side = 'left'
        elif cset == {1, 3}:
            side = 'right'
    if side == 'left':
        c0, c1, sign = 0, 2, 1.0
    elif side == 'right':
        c0, c1, sign = 1, 3, -1.0
    else:
        raise ValueError("CPG1 commissioning requires side='left'|'right' or corners [0,2]/[1,3]")

    def _clamp_i16(val: float, scale: float, lo: int, hi: int, name: str) -> int:
        if not math.isfinite(val):
            raise ValueError(f'{name} must be finite')
        n = round(val * scale)
        if not lo <= n <= hi:
            raise ValueError(f'{name} out of range')
        return n

    flags = (1 if calibrated else 0) | (2 if upside_down else 0)
    base_yaw0 = (sign * front_deg) if vehicle_frame else 0.0
    yaw0 = _clamp_i16(base_yaw0 + yaw_offset_deg, 100.0, -18000, 18000, 'yaw0')
    yaw1 = _clamp_i16(base_yaw0 + yaw_offset_deg + sign * separation_deg, 100.0, -18000, 18000, 'yaw1')
    xm = _clamp_i16(mount_x_m, 1000.0, -5000, 5000, 'mount_x_m')
    ym = _clamp_i16(mount_y_m, 1000.0, -5000, 5000, 'mount_y_m')
    zm = _clamp_i16(mount_z_m, 1000.0, -5000, 5000, 'mount_z_m')
    poses = [yaw0, 0, 0, xm, ym, zm, yaw1, 0, 0, xm, ym, zm]
    fov = [0, 0, 0, 0, 0, 0]
    gates = [150, 300, 1000, 1500, 300, 0]  # default gateway fusion gates
    body = CPG1_BODY_STRUCT.pack(CPG1_MAGIC, 1, flags, c0, c1, *poses, *fov, *gates, 0)
    return body + struct.pack('<I', zlib.crc32(body) & 0xFFFFFFFF)


def check_learn_eligibility(candidate: dict | None, roster: set[str] | None,
                            now: float) -> tuple[bool, str]:
    """Eligibility for LEARNING a new unit (cross-vehicle protection — module
    docstring): dwell >= PAIR_DWELL_S AND unit identity in the roster — either
    the CornerPilot EFR32MG26 public BLE MAC (`candidate['address']`) OR the
    legacy ESP32 Espressif mfg-data WiFi STA MAC (`candidate['wifi_mac']`).
    (Identity factor skipped in degraded no-roster mode.) RSSI is advisory-only.
    Returns (eligible, reason)."""
    if candidate is None:
        return False, 'not yet observed advertising'
    dwell = now - candidate['first_seen']
    if dwell < PAIR_DWELL_S:
        return False, f'dwell {dwell:.0f}s < {PAIR_DWELL_S:.0f}s'
    if roster is not None:
        ble_addr = (candidate.get('address') or '').upper()
        wifi_mac = (candidate.get('wifi_mac') or '').upper()
        if ble_addr not in roster and wifi_mac not in roster:
            claimed = ble_addr or wifi_mac or None
            return False, f"claimed BLE/WiFi MAC {claimed} not in roster"
    return True, 'ok'

# ESP32 corner IDs (wire): 0=FL, 1=FR, 2=RL, 3=RR
# Radar2DReturn.side (cereal custom.capnp): 0=LF, 1=LR, 2=RF, 3=RR
# The two enums number the four corners DIFFERENTLY (ESP32 groups fronts
# first, cereal groups lefts first) — this table is the ONLY place the
# translation happens. Do not "simplify" it away.
CORNER_TO_SIDE = {
    0: 0,  # FL → LF
    2: 1,  # RL → LR
    1: 2,  # FR → RF
    3: 3,  # RR → RR
}

PUBLISH_HZ = 20.0               # matches cereal services.py radarCornerTracks rate
CORNER_STALE_S = 0.5            # corner with no frame this long drops out of returns
RECONNECT_SCAN_S = 5.0          # discovery/connect sweep period
BACKOFF_INITIAL_S = 1.0         # per-node reconnect backoff…
BACKOFF_MAX_S = 60.0            # …capped here (doubling)

ROSTER_PARAM = 'BLERadarRoster'  # extra roster MACs for BLE-only nodes (docstring)
PAIRING_OPEN_PARAM = 'BLERadarPairingOpen'  # pairing window — NOT the phone's
                                            # BluetoothPairWindow (docstring)
PAIRING_OPEN_TTL_S = 2.0        # param re-read interval — toggles take effect
                                # without restarting bluetoothd
UNAUTH_LOG_INTERVAL_S = 60.0    # rate-limit unauthorized warnings per address


def corner_to_side(corner_id: int) -> int | None:
    """Translate ESP32 corner ID (0=FL,1=FR,2=RL,3=RR) to Radar2DReturn.side
    (0=LF,1=LR,2=RF,3=RR). Returns None for unknown/strap-unresolved IDs."""
    return CORNER_TO_SIDE.get(corner_id)


# ── Persistent pair set (BLE address → corner_id) ────────────────────────────

class CornerPairTable:
    """Learns and persists which BLE address serves which corner.

    Pure python (no D-Bus) so it is unit-testable on a dev PC. Conflict
    semantics are documented in the module docstring's PAIR SET section:
    strap corner_id is authoritative (update + warn on change); duplicate
    corner claims warn but keep both addresses.
    """

    PARAM_KEY = 'BLECornerPairs'

    def __init__(self, params=None):
        self._params = params
        # address -> corner ids in learn order (last = most recently learned).
        # A paired-radar gateway (CornerPilot) serves two corners from ONE
        # address, so an address may own more than one corner.
        self._table: dict[str, list[int]] = self._load()

    def _load(self) -> dict[str, list[int]]:
        if self._params is None:
            return {}
        raw = self._params.get(self.PARAM_KEY)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
            out: dict[str, list[int]] = {}
            for a, c in data.items():
                # stored as int (one corner, the original format) or list
                ids = c if isinstance(c, list) else [c]
                kept = []
                for i in ids:
                    i = int(i)
                    if i in CORNER_NAMES and i not in kept:
                        kept.append(i)
                if kept:
                    out[str(a).upper()] = kept
            return out
        except (ValueError, TypeError, AttributeError) as e:
            logger.warning('BLE central: corrupt %s param (%s) — starting with empty pair set',
                           self.PARAM_KEY, e)
            return {}

    def _save(self) -> None:
        """Persist the table — only called when it actually changed. One
        corner is written as a bare int (original format, older readers
        still work); several corners as a list."""
        if self._params is None:
            return
        try:
            data = {a: (c[0] if len(c) == 1 else list(c)) for a, c in self._table.items()}
            self._params.put(self.PARAM_KEY, json.dumps(data, sort_keys=True))
        except Exception as e:
            logger.warning('BLE central: could not save %s: %s', self.PARAM_KEY, e)

    def learn(self, address: str | None, corner_id: int) -> None:
        """Record address → corner_id from a valid datagram. No-op (and no
        param write) when the mapping is already known. An address that
        reports an additional corner KEEPS the earlier one: a paired-radar
        gateway legitimately serves two corners. (A unit that was physically
        moved leaves its old corner in the set; clear BLECornerPairs to
        re-learn — per-corner liveness decides whose frames are published.)"""
        if not address or corner_id not in CORNER_NAMES:
            return
        address = address.upper()
        known = self._table.get(address)
        if known is not None and corner_id in known:
            return
        if known is None:
            logger.info('BLE central: paired %s → corner %s', address, CORNER_NAMES[corner_id])
        else:
            logger.warning('BLE central: %s now also reports corner %s (had %s) — kept '
                           'as a multi-corner unit', address, CORNER_NAMES[corner_id],
                           ','.join(CORNER_NAMES[c] for c in known))
        for other, cs in self._table.items():
            if corner_id in cs and other != address:
                logger.warning('BLE central: %s also claims corner %s — both kept, ' +
                               'liveness arbitrates', other, CORNER_NAMES[corner_id])
        self._table.setdefault(address, []).append(corner_id)
        self._save()

    def as_dict(self) -> dict[str, int]:
        """address → most recently learned corner (single-corner view)."""
        return {a: c[-1] for a, c in self._table.items()}

    def corners_of(self, address: str | None) -> list[int]:
        """Every corner this address has reported, in learn order."""
        return list(self._table.get(address.upper(), [])) if address else []

    def all_pairs(self) -> list[tuple[str, int]]:
        """Every (address, corner) pair, sorted."""
        return sorted((a, c) for a, cs in self._table.items() for c in cs)

    def is_paired(self, address: str | None) -> bool:
        """True if this address is already a known/paired unit."""
        return bool(address) and address.upper() in self._table

    def is_allowed(self, address: str | None, pairing_open: bool = False) -> bool:
        """THE authorization predicate — all admission decisions go through here.
        Allowed if the address is paired, OR the pair set is empty (first-run
        bootstrap), OR the operator opened the pairing window. An address we
        cannot identify at all is never allowed."""
        if not address:
            return False
        if address.upper() in self._table:
            return True
        if not self._table:
            return True  # bootstrap — see module docstring AUTHORIZATION
        return pairing_open

    def describe(self) -> str:
        """One-line 'AA:BB…→FL, …' summary for startup logging."""
        if not self._table:
            return '(empty)'
        return ', '.join(f'{a}→{"+".join(CORNER_NAMES.get(c, str(c)) for c in cs)}'
                         for a, cs in sorted(self._table.items()))


class BLECentral:
    """BLE central for up to 4 ESP32-S3 corner radar peripherals.

    Lifecycle mirrors GATTD: __init__ (reads params) → setup(bus) → start()
    → stop(). No-ops entirely when the BluetoothRadarEnabled param is off.
    """

    def __init__(self, params: Params | None = None):
        self.params = params or (Params() if Params else None)
        self.enabled = bool(self.params and self.params.get_bool('BluetoothRadarEnabled'))

        self._bus = None
        self._running = False
        self._pm = None  # created in start() — never a publisher while disabled

        # corner_id → {'objects': [...], 'last_rx': monotonic, 'seq': int}
        self._corners: dict[int, dict] = {}
        # corner_id → {'points': [...], 'dropped': int, 'last_rx': monotonic, 'seq': int}
        self._corner_points: dict[int, dict] = {}
        self._points_char_paths: set[str] = set()
        self._lock = threading.Lock()

        # device path → {'connected': bool, 'backoff_s': float, 'next_try': monotonic}
        self._devices: dict[str, dict] = {}
        self._signals_subscribed = False

        # Persistent BLE address → corner pair set (loaded once at startup)
        self._pairs = CornerPairTable(self.params)
        logger.info('BLE central: pair set: %s', self._pairs.describe())

        # Pairing-window param cache + rate-limit state for unauthorized warnings
        self._pairing_open_cache: tuple[bool, float] = (False, 0.0)  # (value, monotonic expiry)
        self._unauth_log: dict[str, float] = {}  # key → last warning monotonic

        # Cross-vehicle learn eligibility: WiFi ACL ∪ BLERadarRoster (None = degraded
        # mode, dwell-only — logged once here, not per candidate) + per-address
        # advertising observation state: {'address','first_seen','last_seen','rssi','wifi_mac'}
        self._file_roster = load_wifi_roster()
        self._roster_param_raw = self.params.get(ROSTER_PARAM) if self.params else None
        self._roster_expiry = time.monotonic() + PAIRING_OPEN_TTL_S
        self._wifi_roster = merge_rosters(
            self._file_roster,
            parse_roster_param(self._roster_param_raw))
        if self._wifi_roster is None:
            logger.warning('BLE central: %s unreadable and %s empty — cross-vehicle ' +
                           'protection degraded to dwell-only (no identity check)',
                           WIFI_PAIR_ROSTER_PATH, ROSTER_PARAM)
        self._candidates: dict[str, dict] = {}
        # address -> decoded 36 B CornerPilot Link Status v3 snapshot
        self._link_status: dict[str, dict] = {}
        self._parked: bool = True

        self._has_objects_field: bool | None = None  # detected on first publish
        self._has_points_field: bool | None = None   # detected on first publish

        # Host → node vehicle state (start() creates the SubMaster)
        self._sm = None
        self._vs_seq = 0

    # ── Authorization (paired / bootstrap / pairing window — see docstring) ───

    def _pairing_open(self) -> bool:
        """BLERadarPairingOpen, re-read at most every PAIRING_OPEN_TTL_S so
        toggling it takes effect without restarting bluetoothd."""
        value, expiry = self._pairing_open_cache
        now = time.monotonic()
        if now >= expiry:
            value = bool(self.params and self.params.get_bool(PAIRING_OPEN_PARAM))
            self._pairing_open_cache = (value, now + PAIRING_OPEN_TTL_S)
        return value

    def _is_authorized(self, address: str | None) -> bool:
        return self._pairs.is_allowed(address, self._pairing_open())

    def _log_limited(self, key: str, message: str, *args) -> None:
        """Rate-limited warning — once per key per UNAUTH_LOG_INTERVAL_S,
        not on every 5 s sweep / 20 Hz frame."""
        now = time.monotonic()
        if now - self._unauth_log.get(key, -UNAUTH_LOG_INTERVAL_S) >= UNAUTH_LOG_INTERVAL_S:
            self._unauth_log[key] = now
            logger.warning(message, *args)

    def _warn_unauthorized(self, address: str | None, where: str) -> None:
        self._log_limited(f'unauth:{address or "?"}',
                          'BLE central: unauthorized unit %s %s — not paired and ' +
                          'pairing window closed (%s=0)',
                          address or '?', where, PAIRING_OPEN_PARAM)

    def invalidate_roster_cache(self) -> None:
        """Force immediate reload of `BLERadarRoster` on the next eligibility check."""
        self._roster_expiry = 0.0

    def _effective_roster(self) -> set[str] | None:
        """Return effective identity roster, dynamically reloading `BLERadarRoster` on TTL
        when the param actually changes (without clobbering direct test overrides)."""
        if self.params is not None:
            now = time.monotonic()
            if now >= self._roster_expiry:
                self._roster_expiry = now + PAIRING_OPEN_TTL_S
                raw = self.params.get(ROSTER_PARAM)
                if raw != self._roster_param_raw:
                    self._roster_param_raw = raw
                    self._wifi_roster = merge_rosters(self._file_roster, parse_roster_param(raw))
        return self._wifi_roster

    def _update_candidates(self, observed: dict[str, dict], now: float) -> None:
        """Track advertising dwell per address (discovery path). Disappearing
        resets the dwell timer — the entry is dropped entirely."""
        for gone in set(self._candidates) - set(observed):
            del self._candidates[gone]
        for address, info in observed.items():
            addr_u = address.upper()
            cand = self._candidates.get(addr_u)
            if cand is None:
                cand = self._candidates[addr_u] = {'address': addr_u, 'first_seen': now}
            cand['address'] = addr_u
            cand['last_seen'] = now
            cand['rssi'] = info.get('rssi')
            cand['wifi_mac'] = info.get('wifi_mac')

    def _learn_eligible(self, address: str | None) -> tuple[bool, str]:
        """Eligibility gate for LEARNING a new unit — dwell + BLE/WiFi-roster
        identity (RSSI advisory only). Paired units never come through here."""
        key = (address or '?').upper()
        cand = self._candidates.get(key)
        ok, reason = check_learn_eligibility(cand, self._effective_roster(), time.monotonic())
        if ok:
            # Advisory anomaly: eligible by dwell+roster but weak signal —
            # likely obstructed host antenna or bad node placement. Rate-
            # limited, and NEVER holds the frame (RSSI is not distance).
            rssi = cand.get('rssi')
            if rssi is not None and rssi < PAIR_RSSI_DBM:
                self._log_limited(f'rssi:{key}',
                                  'BLE central: %s eligible but weak signal ' +
                                  '(RSSI %d < %d dBm) — check antenna/placement',
                                  key, rssi, PAIR_RSSI_DBM)
        return ok, reason

    # ── Pairing & Commissioning service-tool surface (PLP v5 perception 5.3..5.6) ──
    # D-Bus-free accessors — plp_session & plp_gatt build status payloads from these.

    def pairing_window_open(self) -> bool:
        """Current pairing-window state (TTL-cached param read)."""
        return self._pairing_open()

    def is_parked(self) -> bool:
        """True when vehicle is stationary / parked (commissioning gate)."""
        return bool(self._parked)

    def reporting_corner_count(self, now: float | None = None) -> int:
        """Number of corners that sent a fresh datagram within CORNER_STALE_S."""
        t = time.monotonic() if now is None else now
        with self._lock:
            return sum(1 for s in self._corners.values() if t - s['last_rx'] <= CORNER_STALE_S)

    def roster_dump(self) -> list[str]:
        """Sorted list of authorized BLE/WiFi MACs in the active roster."""
        roster = self._effective_roster()
        return sorted(roster) if roster else []

    def _hardware_for(self, address: str, corners: list[int], wifi_mac: str | None = None) -> str:
        if address in self._link_status or len(corners) > 1 or wifi_mac is None:
            return 'efr32_iwr6843'
        return 'tr13'

    def pairs_dump(self, *, extended: bool = False) -> list[dict]:
        """Pair table. Default (`extended=False`) keeps the pinned 2-key core wire
        image `[{'address', 'corner'}]`. `extended=True` (PLP v5 `5.3`) groups
        multi-corner EFR32 gateways with `corners`, `hardware`, and `linkStatus`."""
        if not extended:
            return [{'address': a, 'corner': c} for a, c in self._pairs.all_pairs()]
        grouped: dict[str, list[int]] = {}
        for a, c in self._pairs.all_pairs():
            grouped.setdefault(a, []).append(c)
        out = []
        for address in sorted(grouped):
            corners = grouped[address]
            link = self._link_status.get(address)
            cand = self._candidates.get(address, {})
            entry: dict = {
                'address': address,
                'corner': corners[0],
                'corners': list(corners),
                'hardware': self._hardware_for(address, corners, cand.get('wifi_mac')),
            }
            if link is not None:
                entry['linkStatus'] = dict(link)
            out.append(entry)
        return out

    def candidates_dump(self, now: float | None = None, *, extended: bool = False) -> list[dict]:
        """Discovery-stage candidates. Default (`extended=False`) keeps the core
        PLP pair-status keys; `extended=True` adds `corners`, `hardware`, and `linkStatus`."""
        now = time.monotonic() if now is None else now
        roster = self._effective_roster()
        pairs = self._pairs.as_dict()
        out = []
        for address in sorted(self._candidates):
            cand = self._candidates[address]
            eligible, reason = check_learn_eligibility(cand, roster, now)
            item: dict = {
                'address': address,
                'wifiMac': cand.get('wifi_mac'),
                'corner': pairs.get(address),
                'dwellS': round(now - cand['first_seen'], 1),
                'eligible': eligible,
                'reason': reason,
            }
            if extended:
                corners = self._pairs.corners_of(address)
                link = self._link_status.get(address)
                if not corners and link and link.get('corners'):
                    corners = list(link['corners'])
                item['corners'] = corners
                item['hardware'] = self._hardware_for(address, corners, cand.get('wifi_mac'))
                if link is not None:
                    item['linkStatus'] = dict(link)
            out.append(item)
        return out

    def write_commissioning_blob(self, address: str, blob: bytes, *, parked: bool | None = None) -> dict:
        """Write a validated 64-byte `CPG1` commissioning blob to characteristic
        `5B2C6C9E` on a connected CornerPilot EFR32 gateway. Strictly parked-only."""
        is_parked = self.is_parked() if parked is None else bool(parked)
        if not is_parked:
            raise ValueError('commissioning is permitted only when parked')
        if not validate_cpg1_blob(blob):
            raise ValueError('invalid 64-byte CPG1 commissioning blob (magic/roles/CRC32 check failed)')
        target_mac = address.strip().upper()
        comm_char = None
        with self._lock:
            for state in self._devices.values():
                if state.get('address') == target_mac and state.get('connected') and state.get('commission_char') is not None:
                    comm_char = state['commission_char']
                    break
        if comm_char is None:
            return {'ok': True, 'queued': True, 'written': False, 'mac': target_mac}
        if DBUS_AVAILABLE and dbus is not None:
            comm_char.WriteValue(dbus.Array(list(blob), signature='y'), dbus.Dictionary({}, signature='sv'))
        else:
            comm_char.WriteValue(blob, {})
        logger.info('BLE central: wrote 64 B CPG1 commissioning blob to %s', target_mac)
        return {'ok': True, 'queued': False, 'written': True, 'mac': target_mac}

    def _read_link_status(self, address: str, link_char) -> dict | None:
        if link_char is None:
            return None
        try:
            raw = bytes(bytearray(link_char.ReadValue(dbus.Dictionary({}, signature='sv') if DBUS_AVAILABLE else {})))
            decoded = decode_link_status_v3(raw)
            if decoded is not None:
                self._link_status[address.upper()] = decoded
                return decoded
        except Exception as e:
            self._log_limited(f'ls:{address}', 'BLE central: link status read for %s failed: %s', address, e)
        return None

    # ── D-Bus / BlueZ setup ───────────────────────────────────────────────────

    def setup(self, bus) -> bool:
        """Subscribe to BlueZ signals and kick off the connect loop."""
        if not DBUS_AVAILABLE:
            logger.warning('dbus-python / gi not available — BLE central disabled')
            return False
        try:
            self._bus = bus
            bus.add_signal_receiver(
                self._on_properties_changed,
                signal_name='PropertiesChanged',
                dbus_interface=PROPS_IFACE,
                path_keyword='path',
            )
            self._signals_subscribed = True
            logger.info('BLE central: subscribed to BlueZ property signals')
            return True
        except Exception:
            logger.exception('BLE central setup failed')
            return False

    # ── Connect / discovery loop ──────────────────────────────────────────────

    def _find_radar_devices(self) -> dict[str, dict]:
        """BlueZ objects for peripherals advertising our service UUID.
        Returns device_path → {'proxy', 'address', 'connected'}."""
        found: dict[str, dict] = {}
        try:
            mgr = dbus.Interface(
                self._bus.get_object(BLUEZ_SVC, '/'), OBJMGR_IFACE)
            objects = mgr.GetManagedObjects()
            for path, ifaces in objects.items():
                dev = ifaces.get(DEVICE_IFACE)
                if dev is None:
                    continue
                uuids = [str(u).lower() for u in dev.get('UUIDs', [])]
                if RADAR_SERVICE_UUID not in uuids:
                    continue
                found[str(path)] = {
                    'proxy': self._bus.get_object(BLUEZ_SVC, path),
                    'address': str(dev.get('Address', '?')),
                    'connected': bool(dev.get('Connected', False)),
                    # Learn-eligibility evidence (cross-vehicle protection):
                    'rssi': int(dev['RSSI']) if 'RSSI' in dev else None,
                    'wifi_mac': parse_wifi_mac_from_mfg_data(dev.get('ManufacturerData', {})),
                }
        except Exception as e:
            logger.warning('BLE central: device enumeration failed: %s', e)
        return found

    def _start_discovery(self) -> None:
        try:
            adapter = dbus.Interface(
                self._bus.get_object(BLUEZ_SVC, ADAPTER_PATH), ADAPTER_IFACE)
            adapter.SetDiscoveryFilter(dbus.Dictionary({
                'UUIDs': dbus.Array([RADAR_SERVICE_UUID], signature='s'),
                'Transport': dbus.String('le'),
            }, signature='sv'))
            adapter.StartDiscovery()
        except Exception as e:
            logger.debug('BLE central: StartDiscovery: %s', e)

    def _connect_device(self, path: str, proxy) -> None:
        """Connect one peripheral and subscribe to its objects characteristic."""
        dev = dbus.Interface(proxy, DEVICE_IFACE)
        dev.Connect()
        logger.info('BLE central: connected %s', path)

        # Wait briefly for GATT service resolution
        props = dbus.Interface(proxy, PROPS_IFACE)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if bool(props.Get(DEVICE_IFACE, 'ServicesResolved')):
                break
            time.sleep(0.1)
        else:
            logger.warning('BLE central: %s services never resolved', path)
            return

        # Locate the notify characteristic and subscribe
        mgr = dbus.Interface(self._bus.get_object(BLUEZ_SVC, '/'), OBJMGR_IFACE)
        for cpath, ifaces in mgr.GetManagedObjects().items():
            char = ifaces.get(GATT_CHAR_IFACE)
            if char is None or str(char.get('UUID', '')).lower() != RADAR_OBJECTS_CHAR_UUID:
                continue
            if not str(cpath).startswith(path):
                continue
            char_proxy = self._bus.get_object(BLUEZ_SVC, cpath)
            dbus.Interface(char_proxy, GATT_CHAR_IFACE).StartNotify()
            vs_char = self._find_char(path, RADAR_VEHICLE_STATE_CHAR_UUID)
            link_char = self._find_char(path, RADAR_LINK_STATUS_CHAR_UUID)
            comm_char = self._find_char(path, RADAR_COMMISSION_CHAR_UUID)
            pts_path, pts_char = self._find_char_entry(path, RADAR_POINTS_CHAR_UUID)
            dev_prefix = path.rstrip('/') + '/'
            with self._lock:
                # Evict any prior points char path for this device (e.g. post-OTA GATT handle renumbering)
                self._points_char_paths = {p for p in self._points_char_paths if not p.startswith(dev_prefix)}
                if pts_char is not None and pts_path is not None:
                    self._points_char_paths.add(pts_path)
            if pts_char is not None and pts_path is not None:
                try:
                    pts_char.StartNotify()
                except Exception as e:
                    with self._lock:
                        self._points_char_paths.discard(pts_path)
                    logger.warning('BLE central: optional points subscribe %s failed: %s', pts_path, e)
                    pts_char = None
                    pts_path = None
            addr = address_from_char_path(cpath) or ''
            with self._lock:
                self._devices[path]['connected'] = True
                self._devices[path]['backoff_s'] = BACKOFF_INITIAL_S
                self._devices[path]['address'] = addr
                self._devices[path]['vs_char'] = vs_char
                self._devices[path]['link_char'] = link_char
                self._devices[path]['commission_char'] = comm_char
                self._devices[path]['points_char'] = pts_char
                self._devices[path]['points_path'] = pts_path
            if addr and link_char is not None:
                self._read_link_status(addr, link_char)
            logger.info('BLE central: subscribed to %s%s%s', cpath,
                        '' if vs_char is not None else ' (node has no vehicle-state characteristic)',
                        ' (+points)' if pts_char is not None else '')
            return
        logger.warning('BLE central: %s has no objects characteristic', path)

    def _find_char_entry(self, device_path: str, uuid: str):
        """(char_path, GattCharacteristic1) for `uuid` under device_path, or (None, None)."""
        prefix = device_path.rstrip('/') + '/'
        mgr = dbus.Interface(self._bus.get_object(BLUEZ_SVC, '/'), OBJMGR_IFACE)
        for cpath, ifaces in mgr.GetManagedObjects().items():
            char = ifaces.get(GATT_CHAR_IFACE)
            if (char is not None and str(char.get('UUID', '')).lower() == uuid
                    and str(cpath).startswith(prefix)):
                return str(cpath), dbus.Interface(self._bus.get_object(BLUEZ_SVC, cpath), GATT_CHAR_IFACE)
        return None, None

    def _find_char(self, device_path: str, uuid: str):
        """GattCharacteristic1 interface for `uuid` under device_path, or None."""
        _, char = self._find_char_entry(device_path, uuid)
        return char

    def _connect_sweep(self) -> bool:
        """GLib timeout: discover radar nodes, (re)connect with per-node backoff."""
        if not self._running:
            return False
        try:
            self._start_discovery()
            devices = self._find_radar_devices()
            # Feed dwell tracking (learn eligibility) before any gating
            self._update_candidates(
                {d['address'].upper(): d for d in devices.values()}, time.monotonic())
            for path, dev in devices.items():
                if not self._is_authorized(dev['address']):
                    self._warn_unauthorized(dev['address'], '(connect skipped)')
                    continue
                with self._lock:
                    state = self._devices.setdefault(path, {
                        'connected': False,
                        'backoff_s': BACKOFF_INITIAL_S,
                        'next_try': 0.0,
                    })
                if dev['connected'] and state['connected']:
                    if state.get('link_char') is not None:
                        self._read_link_status(dev['address'].upper(), state['link_char'])
                    continue
                now = time.monotonic()
                if now < state['next_try']:
                    continue
                try:
                    self._connect_device(path, dev['proxy'])
                except Exception as e:
                    with self._lock:
                        state['backoff_s'] = min(state['backoff_s'] * 2, BACKOFF_MAX_S)
                        state['next_try'] = now + state['backoff_s']
                        state['connected'] = False
                    logger.warning('BLE central: connect %s failed (%s) — retry in %.0fs',
                                   dev['address'], e, state['backoff_s'])
        except Exception:
            logger.exception('BLE central: sweep error')
        return True  # keep the GLib timeout alive

    # ── Notification receive path ─────────────────────────────────────────────

    def _authorize_and_learn(self, path: str | None, corner: int) -> bool:
        """Defense-in-depth authorization & cross-vehicle learn eligibility gate
        shared by both tracked-object (D907C96A) and compact-point (8A4E2F10) streams."""
        address = address_from_char_path(path)
        if self._pairs.is_paired(address):
            pass  # paired unit — trusted without re-qualification
        elif self._pairs.is_allowed(address, self._pairing_open()):
            ok, reason = self._learn_eligible(address)
            if not ok:
                self._log_limited(f'elig:{(address or "?").upper()}',
                                  'BLE central: %s not learn-eligible (%s) — frame held',
                                  address or '?', reason)
                return False
        else:
            self._warn_unauthorized(address, '(frame dropped)')
            return False
        self._pairs.learn(address, corner)
        return True

    def _on_points_datagram(self, raw: bytes, path: str | None = None) -> bool:
        """Handle one compact 4D point-dot notification (char 8A4E2F10)."""
        frame = decode_point_datagram(raw)
        if frame is None:
            logger.debug('BLE central: malformed points datagram from %s', path)
            return False
        corner = frame['corner_id']
        if corner_to_side(corner) is None:
            logger.debug('BLE central: points datagram with unknown corner_id 0x%02X', corner)
            return False
        if not self._authorize_and_learn(path, corner):
            return False
        with self._lock:
            pts_map = getattr(self, '_corner_points', None)
            if pts_map is None:
                pts_map = self._corner_points = {}
            state = pts_map.setdefault(corner, {'points': [], 'dropped': 0, 'last_rx': 0.0, 'seq': -1})
            state['points'] = frame['points']
            state['dropped'] = frame['dropped']
            state['last_rx'] = time.monotonic()
            state['seq'] = frame['seq']
        return True

    def _on_properties_changed(self, interface, changed, _invalidated, path=None):
        if interface != GATT_CHAR_IFACE or 'Value' not in changed:
            return
        raw = bytes(bytearray(changed['Value']))
        with self._lock:
            is_points = bool(path) and str(path) in getattr(self, '_points_char_paths', ())
        if is_points:
            try:
                self._on_points_datagram(raw, path=path)
            except Exception as e:
                logger.debug('BLE central: points decode error: %s', e)
            return
        try:
            frame = decode_object_datagram(raw)
        except Exception as e:
            logger.debug('BLE central: decode error: %s', e)
            return
        if frame is not None:
            for obj in frame['objects']:
                # CornerPilot gateway: snr_db_x10 == -32768 means the radar did
                # not report SNR. Never present it as -3276.8 dB.
                if obj['snrDb'] <= SNR_UNAVAILABLE_DB:
                    obj['snrDb'] = math.nan
        if frame is None:
            logger.debug('BLE central: malformed datagram from %s', path)
            return
        corner = frame['corner_id']
        if corner_to_side(corner) is None:
            logger.debug('BLE central: datagram with unknown corner_id 0x%02X', corner)
            return
        if not self._authorize_and_learn(path, corner):
            return
        with self._lock:
            state = self._corners.setdefault(corner, {'objects': [], 'last_rx': 0.0, 'seq': -1})
            state['objects'] = frame['objects']
            state['last_rx'] = time.monotonic()
            state['seq'] = frame['seq']

    # ── radarCornerTracks publish ───────────────────────────────────────────────────────

    def _fill_objects(self, r2d, entries: list[tuple[int, dict]]) -> None:
        """Fill the extended objects list. The `objects` field is being added
        to custom.Radar2D in parallel — detect it once and degrade silently to
        legacy returns-only publishing until that schema lands."""
        if self._has_objects_field is False:
            return
        try:
            objects = r2d.init('objects', len(entries))
            self._has_objects_field = True
        except AttributeError:
            self._has_objects_field = False
            logger.warning('BLE central: custom.Radar2D has no objects field yet — ' +
                           'publishing legacy returns only until schema lands')
            return
        for i, (corner, obj) in enumerate(entries):
            objects[i].trackId = obj['trackId']
            objects[i].corner = corner
            objects[i].rangM = obj['rangM']
            objects[i].azimuthDeg = obj['azimuthDeg']
            objects[i].elevationDeg = obj['elevationDeg']  # NEW 2026-09-16 --
                 # always real now, was previously dropped here even when the
                 # (then-optional) wire field existed. See custom.capnp's
                 # elevationDeg comment.
            objects[i].vRel = obj['vRel']
            objects[i].aRel = math.nan          # not carried on the BLE datagram
            objects[i].snrDb = obj['snrDb']
            # existenceProb/measured/dynProp/ttcS/ttcValid all lost their wire
            # source 2026-09-16: the BLE record was simplified to strictly
            # match the real NanoRadarCore Radar3D vendor protocol (id/range/
            # velocity/azimuth/elevation/SNR only — see hal's radarCornerTracks.py
            # header comment) with existence-probability/measured-vs-coasted/
            # TTC removed as tracker-derived value-adds no vendor sensor
            # carries. The on-node Kalman tracker + occlusion coasting still
            # produces confirmed, quality-filtered tracks (unchanged) — only
            # these five DERIVED fields are now unavailable. Defaults below
            # are the most honest "we don't know" values this Bool/UInt8
            # schema can represent (Float32 fields use NaN like aRel above;
            # measured/dynProp can't be NaN, so default toward NOT
            # suppressing the safety zone rather than silently going blind —
            # see _publish()'s matching change below).
            objects[i].existenceProb = math.nan
            objects[i].measured = True
            objects[i].dynProp = 1  # ARS-style: assume moving (safer default
                                     # for a proximity gate than stationary)
            objects[i].lengthM = 0.0            # unknown — not carried on the datagram
            objects[i].widthM = 0.0
            objects[i].ttcS = math.nan
            objects[i].ttcValid = False

    def _fill_points(self, r2d, entries: list[tuple[int, dict]]) -> None:
        """Fill the optional sensor-frame BLE compact 4D point list on radarCornerTracks."""
        if getattr(self, '_has_points_field', None) is False:
            return
        try:
            points = r2d.init('points', len(entries))
            self._has_points_field = True
        except AttributeError:
            self._has_points_field = False
            logger.warning('BLE central: custom.Radar2D has no points field — skipping BLE points')
            return
        for i, (corner, pt) in enumerate(entries):
            p = points[i]
            p.trackId = 1 if pt['tracked'] else 0
            p.rangM = pt['rangM']
            p.azimuth = pt['azimuthDeg']
            p.elevation = pt['elevationDeg']
            p.vRel = pt['vRel']
            p.snrDb = pt['snrDb']
            p.existenceProb = 1.0 if pt['tracked'] else 0.0
            p.isStatic = pt['isStatic']
            p.dynProp = 0 if pt['isStatic'] else 1
            p.aRel = math.nan
            p.corner = corner
            p.source = 1

    def _publish(self) -> bool:
        """GLib timeout: publish merged radarCornerTracks at PUBLISH_HZ from latest frames."""
        if not self._running:
            return False
        now = time.monotonic()
        with self._lock:
            live = {c: s for c, s in self._corners.items()
                    if now - s['last_rx'] <= CORNER_STALE_S}
            corner_points = getattr(self, '_corner_points', {})
            live_points = {
                c: s for c, s in corner_points.items()
                if now - s['last_rx'] <= POINTS_STALE_S
                and not (c in self._corners and c not in live)
            }

        msg = messaging.new_message('radarCornerTracks')
        r2d = msg.radarCornerTracks

        # Extended objects list (parallel schema work — see _fill_objects)
        entries = [(c, o) for c in sorted(live) for o in live[c]['objects']]
        self._fill_objects(r2d, entries)

        # Compact 4D BLE points (CornerPilot 8A4E2F10, sensor frame)
        pt_entries = [(c, p) for c in sorted(live_points) for p in live_points[c]['points']]
        self._fill_points(r2d, pt_entries)

        # Legacy returns: one per cereal side, derived from live corners.
        # present = any confirmed tracked object from that corner;
        # vRel = strongest approaching (most negative vRel) object.
        #
        # Previously filtered to `measured` objects only (fresh detection,
        # not coasted) -- that distinction no longer exists on the wire
        # (2026-09-16, see _fill_objects()'s comment above): every object
        # in `objects` is now an on-node Kalman-confirmed track, whether
        # freshly re-detected or currently coasting through a brief
        # occlusion, with no way to tell which host-side. Using the full
        # set errs toward NOT going blind (a coasted object still counts
        # as present) rather than the alternative of filtering on an
        # always-True/False placeholder, which would make this either a
        # no-op filter or silence the zone entirely.
        returns = r2d.init('returns', len(CORNER_TO_SIDE))
        for corner, side in sorted(CORNER_TO_SIDE.items(), key=lambda kv: kv[1]):
            ret = returns[side]
            ret.side = side
            corner_objects = live.get(corner, {}).get('objects', [])
            ret.present = bool(corner_objects)
            # A corner with no recent frame (failed radar, withheld by the gateway fail-safe, or never
            # connected) is UNKNOWN, not clear: present=False alone cannot say that.
            ret.stale = corner not in live
            approaching = [o['vRel'] for o in corner_objects if o['vRel'] < 0.0]
            ret.vRel = min(approaching) if approaching else math.nan
        self._pm.send('radarCornerTracks', msg)
        return True

    # ── Host → node vehicle state ─────────────────────────────────────────────

    def _vehicle_state_record(self) -> bytes:
        """Build the next record from the latest carState/livePose."""
        sm = self._sm
        sm.update(0)
        car_ok = sm.alive['carState'] and sm.valid['carState']
        lp = sm['livePose']
        pose_ok = (sm.alive['livePose'] and sm.valid['livePose'] and lp.inputsOK and
                   lp.sensorsOK and lp.angularVelocityDevice.valid)
        speed, yaw, valid = vehicle_state_inputs(car_ok, sm['carState'].vEgo,
                                                 pose_ok, lp.angularVelocityDevice.z)
        if car_ok:
            cs = sm['carState']
            gear = str(getattr(cs, 'gearShifter', 'park')).lower()
            self._parked = bool(getattr(cs, 'standstill', speed < 0.05)) and gear in ('park', 'neutral', 'unknown')
        rec = encode_vehicle_state(self._vs_seq, speed, yaw,
                                   int(time.monotonic() * 1e6), valid)
        self._vs_seq = (self._vs_seq + 1) & 0xFF
        return rec

    def _send_vehicle_state(self) -> bool:
        """GLib timeout: write the vehicle-state record to every connected node.
        Asynchronous (reply/error handlers) so a slow link never blocks the
        main loop; write-without-response ('command') since the data is
        perishable. The first write on a fresh connection triggers BlueZ's
        Just-Works pairing (the node requires encryption) — errors until then
        are expected and rate-limited."""
        if not self._running:
            return False
        try:
            value = dbus.Array(self._vehicle_state_record(), signature='y')
        except Exception:
            logger.exception('BLE central: vehicle-state build failed')
            return True
        with self._lock:
            targets = [(p, d['vs_char']) for p, d in self._devices.items()
                       if d.get('connected') and d.get('vs_char') is not None]
        for path, char in targets:
            char.WriteValue(value, dbus.Dictionary({'type': 'command'}, signature='sv'),
                            reply_handler=lambda: None,
                            error_handler=lambda e, p=path: self._log_limited(
                                f'vs:{p}', 'BLE central: vehicle-state write to %s failed: %s', p, e))
        return True

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        if not self.enabled:
            logger.info('BLE central: disabled (BluetoothRadarEnabled off)')
            return
        if messaging is None:
            logger.error('BLE central: cereal.messaging not available — disabled')
            return
        if not DBUS_AVAILABLE or self._bus is None:
            logger.warning('BLE central: no D-Bus — disabled')
            return
        # Single radarCornerTracks publisher for this process — see module docstring warning
        self._pm = messaging.PubMaster(['radarCornerTracks'])
        self._sm = messaging.SubMaster(['carState', 'livePose'])
        self._running = True
        GLib.timeout_add(int(1000 / PUBLISH_HZ), self._publish)
        GLib.timeout_add(int(1000 / VEHICLE_STATE_HZ), self._send_vehicle_state)
        GLib.timeout_add(int(RECONNECT_SCAN_S * 1000), self._connect_sweep)
        GLib.idle_add(self._connect_sweep)  # first sweep immediately
        logger.info('BLE central started (%.0f Hz publish, %.0f s rescan)',
                    PUBLISH_HZ, RECONNECT_SCAN_S)

    def stop(self) -> None:
        self._running = False  # GLib timeouts self-terminate on False return
        if self._bus and self._signals_subscribed:
            try:
                adapter = dbus.Interface(
                    self._bus.get_object(BLUEZ_SVC, ADAPTER_PATH), ADAPTER_IFACE)
                adapter.StopDiscovery()
            except Exception:
                pass
        logger.info('BLE central stopped')

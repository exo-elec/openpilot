"""ESP32_RADAR corner point cloud -> vehicle-frame radar4d points.

Pure helpers (no cereal/messaging import) shared by the `radar4d` producer
daemon (selfdrive/controls/radar4d.py) and gridd's `_fuse_radar4d()`.

Input: `hal.drivers.radar.radar4d.CornerFrame`s from `RadarCornerReceiver`
(ESP32_RADAR dev/ATR24 Radar4D chunks over WiFi UDP 47000, 02M only). Each
frame holds one corner's points in that corner's own sensor frame
(`RadarDetection`: range, azimuth +left, elevation +up, radial velocity,
relative SNR dB). Output: points in the vehicle frame, placed with the same
confirmed corner-pose registry the BLE Radar2D path uses
(radar_corner_geometry.load_corner_poses()).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from openpilot.selfdrive.controls.radar_corner_geometry import corner_local_to_vehicle_frame

CORNER_IDS = (0, 1, 2, 3)          # 0xFF (unresolved strap) is never placed
STALE_S = 0.25                     # drop a corner's cloud this long after its last frame
MAX_POINTS = 512                   # strongest points kept per publish (all corners)
STATIC_TOL_MPS = 0.5               # |measured - expected static Doppler| below this = static
BLE_STATIC_TOL_MPS = 0.75          # BLE points use 0.5 m/s vel_mps_x2 quantization
BLE_BEARING_TOL_GAIN = 0.04        # ~2.3 deg az/mount tolerance scaling with v_ego*sin(bearing)
SOURCE_BLE_POINT = 1               # CornerPilot compact 4D BLE point (8A4E2F10)
SOURCE_WIFI_POINT = 2              # ESP32_RADAR WiFi raw point cloud


@dataclass(frozen=True)
class VehiclePoint:
  corner: int
  range_m: float        # horizontal distance from the vehicle origin
  azimuth_deg: float    # vehicle frame, 0 = forward, +left
  elevation_deg: float  # sensor frame (mounting roll/pitch not applied)
  v_rel: float          # radial Doppler seen by the corner, negative = approaching
  snr_db: float         # relative (the Radar4D SNR is relative, not calibrated)
  is_static: bool
  x_m: float            # vehicle frame, forward
  y_m: float            # vehicle frame, left
  source: int = SOURCE_WIFI_POINT
  track_id: int = 0


def _pose_xy_yaw(pose) -> tuple[float, float, float]:
  """Extract `(x_m, y_m, yaw_deg)` from either a `CornerPose` or `(x, y, yaw_deg)` tuple."""
  if hasattr(pose, 'x_m'):
    return float(pose.x_m), float(pose.y_m), float(pose.yaw_deg)
  return float(pose[0]), float(pose[1]), float(pose[2])


def _pose_yaw_deg(pose) -> float:
  return pose.yaw_deg if hasattr(pose, 'yaw_deg') else float(pose[2])


def expected_static_vrel(
  bearing_deg: float,
  v_ego: float,
  yaw_rate: float = 0.0,
  sensor_x_m: float = 0.0,
  sensor_y_m: float = 0.0,
  elevation_deg: float = 0.0,
) -> float:
  """Radial velocity a stationary target shows to a corner radar mounted at
  `(sensor_x_m, sensor_y_m)` on a vehicle moving at `(v_ego, yaw_rate)` (+left
  ISO 8855), along vehicle-frame bearing `bearing_deg` (negative = closing).

  Follows Autoware Universe `autoware_radar_static_pointcloud_filter`:
    v_sensor = v_ego_vec + omega x r_mount = (v_ego - yaw_rate * y_s, yaw_rate * x_s)
    v_rel_static = -(v_sensor . u_bearing) * cos(elevation)
  """
  v_sx = v_ego - yaw_rate * sensor_y_m
  v_sy = yaw_rate * sensor_x_m
  b_rad = math.radians(bearing_deg)
  el_cos = math.cos(math.radians(elevation_deg)) if elevation_deg != 0.0 else 1.0
  return -(v_sx * math.cos(b_rad) + v_sy * math.sin(b_rad)) * el_cos


def is_doppler_static(
  v_rel: float,
  bearing_deg: float,
  v_ego: float,
  tol_mps: float = STATIC_TOL_MPS,
  v_unamb_mps: float | None = None,
  yaw_rate: float = 0.0,
  sensor_x_m: float = 0.0,
  sensor_y_m: float = 0.0,
  elevation_deg: float = 0.0,
) -> bool:
  """True when measured radial Doppler matches a stationary world point at
  vehicle-frame bearing `bearing_deg`, optionally modulo `2 * v_unamb_mps`
  for high-speed (e.g. 130 km/h) wrapped-Doppler profiles."""
  if not (math.isfinite(v_rel) and math.isfinite(bearing_deg) and math.isfinite(v_ego) and math.isfinite(yaw_rate)):
    return False
  expected = expected_static_vrel(bearing_deg, v_ego, yaw_rate, sensor_x_m, sensor_y_m, elevation_deg)
  if abs(v_rel - expected) < tol_mps:
    return True
  if v_unamb_mps is not None and v_unamb_mps > 0.0:
    period = 2.0 * v_unamb_mps
    wrapped_err = ((v_rel - expected + v_unamb_mps) % period) - v_unamb_mps
    if abs(wrapped_err) < tol_mps:
      return True
  return False


def ble_points_to_vehicle(
  raw_points,
  poses: dict | None,
  v_ego: float | None,
  v_unamb_mps: float | None = None,
  yaw_rate: float = 0.0,
) -> list[VehiclePoint]:
  """Place sensor-frame BLE compact 4D points (from `radarCornerTracks.points`)
  into the vehicle frame using confirmed corner poses.

  Static classification (after Autoware `autoware_radar_static_pointcloud_filter`):
  - A point associated with an on-node moving track (`trackId != 0`) is never
    treated as static (prevents moving/pacing vehicles leaking into the static
    boundary map).
  - When authoritative host `v_ego` is valid (not None), cross-checks radial
    Doppler against `expected_static_vrel` using full sensor lever-arm motion
    `v_ego + yaw_rate x r_mount` (with speed-scaled bearing tolerance and
    optional `v_unamb_mps` wrap awareness for 130 km/h highway chirps).
  - When `v_ego` is None (CAN carState unavailable), falls back to the radar's
    own `isStatic` flag.
  """
  if not raw_points or not poses:
    return []
  v_valid = v_ego is not None and math.isfinite(v_ego)
  w_use = float(yaw_rate) if math.isfinite(yaw_rate) else 0.0
  out: list[VehiclePoint] = []
  for pt in raw_points:
    corner = int(getattr(pt, 'corner', 0xFF))
    pose = poses.get(corner)
    if pose is None:
      continue
    rng = float(getattr(pt, 'rangM', 0.0))
    az = float(getattr(pt, 'azimuth', 0.0))
    el = float(getattr(pt, 'elevation', 0.0))
    v_rel = float(getattr(pt, 'vRel', 0.0))
    snr_db = float(getattr(pt, 'snrDb', 0.0))
    if not (math.isfinite(rng) and rng > 0.0 and math.isfinite(az) and math.isfinite(el) and math.isfinite(v_rel)):
      continue
    horizontal = rng * math.cos(math.radians(el))
    if horizontal <= 0.0:
      continue
    sx, sy, syaw = _pose_xy_yaw(pose)
    x_m, y_m = corner_local_to_vehicle_frame(horizontal, az, pose)
    bearing = az + syaw
    track_id = int(getattr(pt, 'trackId', 0))
    if track_id != 0:
      static = False
    elif v_valid:
      v_sx = float(v_ego) - w_use * sy
      v_sy = w_use * sx
      b_rad = math.radians(bearing)
      # Tangential sensor speed perpendicular to ray drives bearing-error Doppler sensitivity
      v_perp = abs(-v_sx * math.sin(b_rad) + v_sy * math.cos(b_rad))
      tol = max(BLE_STATIC_TOL_MPS, BLE_BEARING_TOL_GAIN * v_perp)
      static = is_doppler_static(
        v_rel, bearing, float(v_ego), tol_mps=tol, v_unamb_mps=v_unamb_mps,
        yaw_rate=w_use, sensor_x_m=sx, sensor_y_m=sy, elevation_deg=el,
      )
    else:
      static = bool(getattr(pt, 'isStatic', False))
    out.append(VehiclePoint(
      corner=corner,
      range_m=math.hypot(x_m, y_m),
      azimuth_deg=math.degrees(math.atan2(y_m, x_m)),
      elevation_deg=el,
      v_rel=v_rel,
      snr_db=snr_db if math.isfinite(snr_db) else 0.0,
      is_static=static,
      x_m=x_m,
      y_m=y_m,
      source=SOURCE_BLE_POINT,
      track_id=track_id,
    ))
  return out


def merge_vehicle_points(wifi_points: list[VehiclePoint], ble_points: list[VehiclePoint]) -> list[VehiclePoint]:
  """Combine WiFi raw points and BLE compact 4D points, keeping all BLE points
  (already bounded <= 80 across 4 corners) and filling remaining capacity with
  strongest WiFi points up to MAX_POINTS."""
  if not ble_points:
    return wifi_points[:MAX_POINTS]
  if not wifi_points:
    return ble_points[:MAX_POINTS]
  ble_kept = ble_points[:MAX_POINTS]
  rem = MAX_POINTS - len(ble_kept)
  return ble_kept + wifi_points[:rem]


def detection_to_vehicle(det, corner: int, pose, v_ego: float, yaw_rate: float = 0.0) -> VehiclePoint:
  """One corner-local RadarDetection -> VehiclePoint."""
  horizontal = det.range_m * math.cos(math.radians(det.elevation_deg))
  sx, sy, syaw = _pose_xy_yaw(pose)
  x_m, y_m = corner_local_to_vehicle_frame(horizontal, det.azimuth_deg, pose)
  bearing = det.azimuth_deg + syaw   # sensor line of sight, vehicle frame
  w_use = float(yaw_rate) if math.isfinite(yaw_rate) else 0.0
  expected = expected_static_vrel(bearing, v_ego, w_use, sx, sy, float(det.elevation_deg))
  static = abs(det.vel_mps - expected) < STATIC_TOL_MPS
  return VehiclePoint(
    corner=corner, range_m=math.hypot(x_m, y_m),
    azimuth_deg=math.degrees(math.atan2(y_m, x_m)),
    elevation_deg=float(det.elevation_deg), v_rel=float(det.vel_mps),
    snr_db=float(det.snr_db), is_static=static, x_m=x_m, y_m=y_m,
  )


class CornerCloudCache:
  """Latest point cloud per corner, with staleness."""

  def __init__(self) -> None:
    self._latest: dict[int, tuple[float, list]] = {}

  def update(self, frames, now: float) -> None:
    for f in frames:
      if f.corner_id in CORNER_IDS:
        self._latest[f.corner_id] = (now, list(f.detections))

  def fresh_corners(self, now: float) -> list[int]:
    return sorted(c for c, (t, _d) in self._latest.items() if now - t <= STALE_S)

  def points(self, poses: dict | None, v_ego: float, now: float, yaw_rate: float = 0.0) -> list[VehiclePoint]:
    """Fresh corners with a confirmed pose, strongest MAX_POINTS first."""
    out: list[VehiclePoint] = []
    for corner in self.fresh_corners(now):
      pose = (poses or {}).get(corner)
      if pose is None:
        continue
      out.extend(detection_to_vehicle(d, corner, pose, v_ego, yaw_rate=yaw_rate) for d in self._latest[corner][1])
    out.sort(key=lambda p: p.snr_db, reverse=True)
    return out[:MAX_POINTS]


# --- gridd fusion -------------------------------------------------------------

FUSE_MAX_POINTS = 256        # costmap stamps per gridd cycle
FUSE_MAX_RANGE_M = 30.0      # Radar4D points are int16 mm: +-32.767 m reach
FUSE_RADIUS_M = 0.3
FUSE_COST_MOVING = 0.9
FUSE_COST_STATIC = 0.7


def points_to_obstacles(points) -> list[tuple[float, float, float, float]]:
  """radar4d points (capnp Radar4DPoint or VehiclePoint-like) -> costmap
  stamps (dRel, yRel, radius_m, cost), strongest first, capped."""
  pts = sorted(points, key=lambda p: _get(p, 'snrDb', 'snr_db'), reverse=True)
  out = []
  for p in pts:
    rng = _get(p, 'rangM', 'range_m')
    if not 0.0 < rng <= FUSE_MAX_RANGE_M:
      continue
    az = math.radians(_get(p, 'azimuth', 'azimuth_deg'))
    static = bool(_get(p, 'isStatic', 'is_static'))
    out.append((rng * math.cos(az), rng * math.sin(az), FUSE_RADIUS_M,
                FUSE_COST_STATIC if static else FUSE_COST_MOVING))
    if len(out) >= FUSE_MAX_POINTS:
      break
  return out


def _get(p, capnp_name: str, py_name: str):
  return getattr(p, capnp_name) if hasattr(p, capnp_name) else getattr(p, py_name)

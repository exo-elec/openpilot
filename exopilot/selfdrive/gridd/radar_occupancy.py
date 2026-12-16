"""Temporal static-obstacle BEV grid & 2D radar shadow occlusion for corner radars.

Consumes vehicle-frame 4D radar points (`radar4d.points`, from CornerPilot BLE
compact 4D points `source=1` and/or WiFi raw point clouds `source=2`) alongside
confirmed moving tracks (`radar4d.objects`) on `BEV_GRID` (0.5 m cells, rows
forward -20..+55 m, cols lateral -15..+15 m, +left).

Design invariants for ADAS up to 130 km/h (36.1 m/s):
  1. Unified representation: curbs, guardrails, walls, and parked cars all stamp
     persistent occupancy (`COST_OBSTACLE`) via point dots — never brittle line
     formulas.
  2. Lossless odometry-aligned rolling local grid with exact SE(2) arc
     integration `(v_forward, yaw_rate)` + `age_s` latency compensation:
     persistent evidence lives in an axis-aligned local odometry frame shifted
     only by exact integer cells (ZERO compounding bilinear diffusion across
     frames even on 130 km/h curves) and is read out into ego `BEV_GRID` in a
     single vectorized pass.
  3. Speed-scaled exponential decay (`tau = 1.2 s` highway, `2.0 s` slow/stopped)
     retains guardrails behind brief passing occluders while clearing stale
     evidence promptly at highway speed.
  4. Rate-normalized confirmation (`EVIDENCE_RATE_PER_S = 6.0`, threshold `0.70`)
     rejects single-frame 10 Hz CFAR speckle even when republished across two
     20 Hz `radar4d` frames, and confirms persistent boundaries within ~150 ms.
  5. Moving-track footprint suppression prevents pacing vehicles from leaking
     into the static wall map.
  6. Empty radar rays NEVER mark free road (`COST_ROAD`): cliffs and drop-offs
     with zero returns stay `COST_UNKNOWN`.
  7. Multi-corner 2D polar shadow casting marks space behind moving vehicles,
     parked cars, and walls as occluded (`FusionCostmap.mark_occluded` ->
     reverts semantic `COST_ROAD` to `COST_UNKNOWN` while keeping remembered
     obstacles behind the occluder as `COST_OBSTACLE`).
"""
from __future__ import annotations

import math

import numpy as np

from exopilot.selfdrive.gridd.lazy_bev import BEV_GRID, BEVGridSpec
from exopilot.system.radar4d.radar4d_points import FUSE_COST_MOVING, FUSE_RADIUS_M

# Evidence accumulation & confirmation
EVIDENCE_MAX = 6.0
EVIDENCE_THRESHOLD = 0.70      # confirmed static obstacle threshold
EVIDENCE_RATE_PER_S = 6.0      # 0.05 s -> 0.30 (2 ticks = 0.59 < 0.70); 0.15 s -> 0.86 >= 0.70
EVIDENCE_GAIN_CAP = 0.55       # single-call cap so 1 stray frame can never confirm alone
NEIGHBOR_GAIN_RATIO = 0.45     # 4-neighbor support prevents 1-cell curve jitter dropouts
DEFAULT_DIRECT_DT_S = 0.10     # fallback dt when update() is called without step()

# Speed-scaled persistence (seconds)
TAU_SLOW_S = 2.0               # <= 5 m/s (city / parked / slow occlusion memory)
TAU_HIGHWAY_S = 1.2            # >= 20 m/s (survives 0.5 s passing occlusion, clears promptly)
TAU_V_LOW_MPS = 5.0
TAU_V_HIGH_MPS = 20.0
MAX_STEP_DT_S = 1.0            # gap longer than this clears grid (stale pose/pause)
MAX_AGE_COMP_S = 0.25          # clamp incoming radar latency compensation

# Odometry-aligned rolling grid geometry (strictly contains BEV_GRID at any yaw)
ODOM_MARGIN_M = 4.0            # hysteresis margin before integer rolling shift
ODOM_ROLL_HYSTERESIS_CELLS = 4

# Point & track bounds
MAX_POINT_RANGE_M = 60.0
TRACK_SUPPRESS_MIN_HALF_LEN_M = 2.2
TRACK_SUPPRESS_MIN_HALF_WID_M = 0.9
TRACK_SUPPRESS_PAD_LON_M = 0.40
TRACK_SUPPRESS_PAD_LAT_M = 0.35

# 2D polar shadow casting
RADAR_HALF_FOV_DEG = 60.0
RADAR_BIN_DEG = 2.0
RADAR_NUM_BINS = int(round((2.0 * RADAR_HALF_FOV_DEG) / RADAR_BIN_DEG))
RADAR_SHADOW_MAX_RANGE_M = 35.0
RADAR_SHADOW_MARGIN_M = 0.75
RADAR_TRACK_MIN_SHADOW_WIDTH_M = 2.0


def _se2_step_displacement(v_forward: float, yaw_rate: float, dt: float) -> tuple[float, float, float]:
  """Exact constant-curvature arc displacement `(dx_old, dy_old, dtheta)` of the
  new vehicle origin expressed in the previous vehicle frame (+x forward, +y left,
  +yaw_rate turning left)."""
  ds = v_forward * dt
  dtheta = yaw_rate * dt
  if abs(dtheta) < 1e-6:
    return ds, 0.0, dtheta
  return ds * (math.sin(dtheta) / dtheta), ds * ((1.0 - math.cos(dtheta)) / dtheta), dtheta


def _pose_xy_yaw(pose) -> tuple[float, float, float]:
  """Extract `(x_m, y_m, yaw_deg)` from either a `CornerPose` or `(x, y, yaw_deg)` tuple."""
  if hasattr(pose, 'x_m'):
    return float(pose.x_m), float(pose.y_m), float(pose.yaw_deg)
  return float(pose[0]), float(pose[1]), float(pose[2])


def _get(obj, capnp_name: str, py_name: str, default=0.0):
  if hasattr(obj, capnp_name):
    return getattr(obj, capnp_name)
  if hasattr(obj, py_name):
    return getattr(obj, py_name)
  return default


def _tau_for_speed(v_forward: float) -> float:
  speed = abs(v_forward)
  if speed <= TAU_V_LOW_MPS:
    return TAU_SLOW_S
  if speed >= TAU_V_HIGH_MPS:
    return TAU_HIGHWAY_S
  alpha = (speed - TAU_V_LOW_MPS) / (TAU_V_HIGH_MPS - TAU_V_LOW_MPS)
  return TAU_SLOW_S + alpha * (TAU_HIGHWAY_S - TAU_SLOW_S)


class RadarStaticGrid:
  """Persistent SE(2)-compensated radar static occupancy grid + shadow occlusion."""

  def __init__(self, spec: BEVGridSpec = BEV_GRID) -> None:
    self.spec = spec
    shape = (spec.rows, spec.cols)
    self.evidence = np.zeros(shape, dtype=np.float32)

    rows, cols = np.indices(shape)
    gx, gy = spec.center(rows, cols)
    self._grid_x = gx.astype(np.float32)
    self._grid_y = gy.astype(np.float32)

    # Size odom grid to cover the furthest corner of BEV_GRID at any yaw + roll margin
    max_x = max(abs(spec.origin_forward), abs(spec.forward_max))
    max_y = max(abs(spec.origin_left), abs(spec.origin_left + spec.cols * spec.resolution))
    half_extent = math.ceil((math.hypot(max_x, max_y) + ODOM_MARGIN_M) / spec.resolution) * spec.resolution
    self._odom_half_m = float(half_extent)
    self._odom_n = int(round((2.0 * self._odom_half_m) / spec.resolution))
    self._odom = np.zeros((self._odom_n, self._odom_n), dtype=np.float32)
    self._odom_ox = -self._odom_half_m
    self._odom_oy = -self._odom_half_m

    self._ego_x = 0.0
    self._ego_y = 0.0
    self._ego_yaw = 0.0
    self._t: float | None = None
    self._pending_dt = 0.0

  def reset(self) -> None:
    self._odom.fill(0.0)
    self.evidence.fill(0.0)
    self._odom_ox = -self._odom_half_m
    self._odom_oy = -self._odom_half_m
    self._ego_x = 0.0
    self._ego_y = 0.0
    self._ego_yaw = 0.0
    self._pending_dt = 0.0

  def occupied_mask(self) -> np.ndarray:
    """Boolean `(rows, cols)` mask of confirmed static radar obstacles."""
    return self.evidence >= EVIDENCE_THRESHOLD

  def _roll_odom(self, shift_r: int, shift_c: int) -> None:
    """Lossless integer-cell shift of `_odom` to keep ego centered."""
    n = self._odom_n
    if abs(shift_r) >= n or abs(shift_c) >= n:
      self._odom.fill(0.0)
    else:
      src_r0 = max(0, shift_r)
      src_r1 = min(n, n + shift_r)
      dst_r0 = max(0, -shift_r)
      dst_r1 = dst_r0 + (src_r1 - src_r0)

      src_c0 = max(0, shift_c)
      src_c1 = min(n, n + shift_c)
      dst_c0 = max(0, -shift_c)
      dst_c1 = dst_c0 + (src_c1 - src_c0)

      shifted = np.zeros_like(self._odom)
      shifted[dst_r0:dst_r1, dst_c0:dst_c1] = self._odom[src_r0:src_r1, src_c0:src_c1]
      self._odom = shifted
    self._odom_ox += shift_r * self.spec.resolution
    self._odom_oy += shift_c * self.spec.resolution

  def _refresh_ego_evidence(self) -> None:
    """Single-pass vectorized readout of `_odom` into ego-frame `BEV_GRID`."""
    c = float(math.cos(self._ego_yaw))
    s = float(math.sin(self._ego_yaw))
    wx = self._ego_x + c * self._grid_x - s * self._grid_y
    wy = self._ego_y + s * self._grid_x + c * self._grid_y

    inv_res = 1.0 / self.spec.resolution
    ro = np.floor((wx - self._odom_ox) * inv_res).astype(np.int32)
    co = np.floor((wy - self._odom_oy) * inv_res).astype(np.int32)
    n = self._odom_n
    inside = (ro >= 0) & (ro < n) & (co >= 0) & (co < n)
    ro_c = np.clip(ro, 0, n - 1)
    co_c = np.clip(co, 0, n - 1)
    self.evidence = np.where(inside, self._odom[ro_c, co_c], 0.0).astype(np.float32, copy=False)

  def step(self, now: float, v_forward: float = 0.0, yaw_rate: float = 0.0) -> None:
    """Advance ego SE(2) pose in the rolling odometry grid + speed-scaled decay."""
    if not (math.isfinite(now) and math.isfinite(v_forward) and math.isfinite(yaw_rate)):
      self.reset()
      self._t = now if math.isfinite(now) else None
      return

    if self._t is None:
      self._t = now
      self._pending_dt = 0.05
      return

    dt = now - self._t
    self._t = now
    if dt <= 0.0:
      return
    if dt > MAX_STEP_DT_S:
      self.reset()
      self._pending_dt = 0.05
      return

    self._pending_dt = min(self._pending_dt + dt, MAX_AGE_COMP_S)

    # Exact SE(2) ego-pose integration in local odom frame
    inc_x, inc_y, inc_th = _se2_step_displacement(v_forward, yaw_rate, dt)
    c = math.cos(self._ego_yaw)
    s = math.sin(self._ego_yaw)
    self._ego_x += c * inc_x - s * inc_y
    self._ego_y += s * inc_x + c * inc_y
    self._ego_yaw = (self._ego_yaw + inc_th + math.pi) % (2.0 * math.pi) - math.pi

    # Roll odom window in whole cells only (zero diffusion)
    center_x = self._odom_ox + self._odom_half_m
    center_y = self._odom_oy + self._odom_half_m
    shift_r = int(round((self._ego_x - center_x) / self.spec.resolution))
    shift_c = int(round((self._ego_y - center_y) / self.spec.resolution))
    if abs(shift_r) >= ODOM_ROLL_HYSTERESIS_CELLS or abs(shift_c) >= ODOM_ROLL_HYSTERESIS_CELLS:
      self._roll_odom(shift_r, shift_c)

    # Speed-scaled exponential decay toward 0 (unknown)
    tau = _tau_for_speed(v_forward)
    self._odom *= float(math.exp(-dt / tau))
    self._refresh_ego_evidence()

  def _compensate_age(
    self,
    x_m: float,
    y_m: float,
    age_s: float,
    v_forward: float,
    yaw_rate: float,
  ) -> tuple[float, float]:
    """Shift a static measurement captured `age_s` ago into the current vehicle frame."""
    if age_s <= 1e-4:
      return x_m, y_m
    dx_o, dy_o, dtheta = _se2_step_displacement(v_forward, yaw_rate, age_s)
    dx = x_m - dx_o
    dy = y_m - dy_o
    c = math.cos(dtheta)
    s = math.sin(dtheta)
    return c * dx + s * dy, -s * dx + c * dy

  def compute_radar_occluded(
    self,
    poses: dict | None,
    active_corners,
    tracks,
    static_xy: list[tuple[float, float]],
    occupied_mask: np.ndarray,
  ) -> np.ndarray:
    """Compute `(rows, cols)` boolean mask of cells shadowed from ALL active corner
    radars by moving tracks, current static returns, or confirmed static obstacles."""
    shape = self.evidence.shape
    if not poses or not active_corners:
      return np.zeros(shape, dtype=bool)

    any_occluded = np.zeros(shape, dtype=bool)
    any_clear_seen = np.zeros(shape, dtype=bool)
    static_arr = np.asarray(static_xy, dtype=np.float32) if static_xy else None
    has_occ = bool(np.any(occupied_mask))

    for corner in active_corners:
      pose = poses.get(corner)
      if pose is None:
        continue
      sx, sy, syaw = _pose_xy_yaw(pose)

      dx = self._grid_x - sx
      dy = self._grid_y - sy
      cell_r = np.hypot(dx, dy)
      rel_ang = (np.degrees(np.arctan2(dy, dx)) - syaw + 180.0) % 360.0 - 180.0
      in_fov = ((cell_r > 0.5) & (cell_r <= RADAR_SHADOW_MAX_RANGE_M) &
                (rel_ang >= -RADAR_HALF_FOV_DEG) & (rel_ang < RADAR_HALF_FOV_DEG))
      if not np.any(in_fov):
        continue

      cell_bin = np.clip(((rel_ang + RADAR_HALF_FOV_DEG) / RADAR_BIN_DEG).astype(np.int32),
                         0, RADAR_NUM_BINS - 1)
      nearest_occ = np.full(RADAR_NUM_BINS, np.inf, dtype=np.float32)

      # 1. Moving tracks (wide angular shadow based on physical vehicle width)
      for trk in tracks:
        tx = float(trk['dRel'])
        ty = float(trk['yRel'])
        if not (math.isfinite(tx) and math.isfinite(ty)):
          continue
        tr = math.hypot(tx - sx, ty - sy)
        if not 0.5 < tr <= RADAR_SHADOW_MAX_RANGE_M:
          continue
        tang = ((math.degrees(math.atan2(ty - sy, tx - sx)) - syaw + 180.0) % 360.0) - 180.0
        t_wid = float(trk.get('width', 0.0))
        half_span = 0.5 * max(t_wid if math.isfinite(t_wid) and t_wid > 0.0 else 0.0,
                              RADAR_TRACK_MIN_SHADOW_WIDTH_M)
        d_ang = math.degrees(math.atan2(half_span, tr))
        lo_ang = max(-RADAR_HALF_FOV_DEG, tang - d_ang)
        hi_ang = min(RADAR_HALF_FOV_DEG - 1e-4, tang + d_ang)
        if lo_ang > hi_ang:
          continue
        b0 = max(0, min(RADAR_NUM_BINS - 1, int((lo_ang + RADAR_HALF_FOV_DEG) / RADAR_BIN_DEG)))
        b1 = max(0, min(RADAR_NUM_BINS - 1, int((hi_ang + RADAR_HALF_FOV_DEG) / RADAR_BIN_DEG)))
        nearest_occ[b0:b1 + 1] = np.minimum(nearest_occ[b0:b1 + 1], tr)

      # 2. Current-frame static radar dots
      if static_arr is not None and len(static_arr) > 0:
        pdx = static_arr[:, 0] - sx
        pdy = static_arr[:, 1] - sy
        pr = np.hypot(pdx, pdy)
        pang = (np.degrees(np.arctan2(pdy, pdx)) - syaw + 180.0) % 360.0 - 180.0
        pfov = ((pr > 0.5) & (pr <= RADAR_SHADOW_MAX_RANGE_M) &
                (pang >= -RADAR_HALF_FOV_DEG) & (pang < RADAR_HALF_FOV_DEG))
        if np.any(pfov):
          pbin = np.clip(((pang[pfov] + RADAR_HALF_FOV_DEG) / RADAR_BIN_DEG).astype(np.int32),
                         0, RADAR_NUM_BINS - 1)
          np.minimum.at(nearest_occ, pbin, pr[pfov])

      # 3. Confirmed static occupied cells (keeps parked cars & walls occluding between 10 Hz ticks)
      if has_occ:
        occ_fov = occupied_mask & in_fov
        if np.any(occ_fov):
          np.minimum.at(nearest_occ, cell_bin[occ_fov], cell_r[occ_fov])

      occ_r = nearest_occ[cell_bin]
      behind = in_fov & (cell_r > occ_r + RADAR_SHADOW_MARGIN_M)
      clear = in_fov & ~behind
      any_occluded |= behind
      any_clear_seen |= clear

    return any_occluded & ~any_clear_seen

  def update(
    self,
    points,
    tracks=(),
    poses: dict | None = None,
    active_corners=(),
    *,
    age_s: float = 0.0,
    v_forward: float = 0.0,
    yaw_rate: float = 0.0,
    dt_override: float | None = None,
  ) -> tuple[np.ndarray, list[tuple[float, float, float, float]], np.ndarray]:
    """Ingest one cycle of vehicle-frame `radar4d.points` + `tracks`.

    Returns:
      occupied_mask: `(rows, cols)` bool of confirmed persistent static obstacles
      moving_stamps: ephemeral `(dRel, yRel, radius_m, cost_0_to_1)` stamps for
                     un-tracked non-static detections (not stored in static evidence)
      occluded_mask: `(rows, cols)` bool of 2D radar shadow cells
    """
    if dt_override is not None:
      dt_eff = max(0.0, float(dt_override))
    elif self._t is None:
      dt_eff = DEFAULT_DIRECT_DT_S
    else:
      dt_eff = self._pending_dt if self._pending_dt > 0.0 else 0.05
      self._pending_dt = 0.0

    age = min(MAX_AGE_COMP_S, max(0.0, float(age_s))) if math.isfinite(age_s) else 0.0
    v_use = float(v_forward) if math.isfinite(v_forward) else 0.0
    w_use = float(yaw_rate) if math.isfinite(yaw_rate) else 0.0

    # Moving-track footprints for pacing-car suppression
    track_boxes: list[tuple[float, float, float, float]] = []
    for trk in tracks:
      tx = float(trk['dRel'])
      ty = float(trk['yRel'])
      if not (math.isfinite(tx) and math.isfinite(ty)):
        continue
      t_len = float(trk.get('length', 0.0))
      t_wid = float(trk.get('width', 0.0))
      half_len = max(0.5 * t_len if math.isfinite(t_len) and t_len > 0.0 else 0.0,
                     TRACK_SUPPRESS_MIN_HALF_LEN_M) + TRACK_SUPPRESS_PAD_LON_M
      half_wid = max(0.5 * t_wid if math.isfinite(t_wid) and t_wid > 0.0 else 0.0,
                     TRACK_SUPPRESS_MIN_HALF_WID_M) + TRACK_SUPPRESS_PAD_LAT_M
      track_boxes.append((tx, ty, half_len, half_wid))

    gain = min(EVIDENCE_GAIN_CAP, EVIDENCE_RATE_PER_S * dt_eff)
    nbr_gain = gain * NEIGHBOR_GAIN_RATIO

    c_yaw = math.cos(self._ego_yaw)
    s_yaw = math.sin(self._ego_yaw)
    inv_res = 1.0 / self.spec.resolution
    odom_n = self._odom_n

    # Per-frame max gain per odom cell (multiple returns on one cell count once per frame)
    cell_gains: dict[tuple[int, int], float] = {}
    static_xy: list[tuple[float, float]] = []
    moving_stamps: list[tuple[float, float, float, float]] = []

    for pt in (points or ()):
      rng = float(_get(pt, 'rangM', 'range_m', 0.0))
      az_deg = float(_get(pt, 'azimuth', 'azimuth_deg', 0.0))
      if not (math.isfinite(rng) and 0.0 < rng <= MAX_POINT_RANGE_M and math.isfinite(az_deg)):
        continue
      az = math.radians(az_deg)
      x_m = rng * math.cos(az)
      y_m = rng * math.sin(az)

      track_id = int(_get(pt, 'trackId', 'track_id', 0))
      is_static = bool(_get(pt, 'isStatic', 'is_static', False)) and (track_id == 0)

      if is_static:
        x_now, y_now = self._compensate_age(x_m, y_m, age, v_use, w_use)
        # Check BOTH same-frame raw coords (catches broadside pacing cars even under high-speed age_s)
        # and age-compensated coords against active moving track footprints.
        in_moving_track = any(
          (abs(x_m - tx) <= hlen and abs(y_m - ty) <= hwid)
          or (abs(x_now - tx) <= hlen and abs(y_now - ty) <= hwid)
          for tx, ty, hlen, hwid in track_boxes
        )
        if in_moving_track:
          moving_stamps.append((x_m, y_m, FUSE_RADIUS_M, FUSE_COST_MOVING))
          continue
        static_xy.append((x_now, y_now))
        wx = self._ego_x + c_yaw * x_now - s_yaw * y_now
        wy = self._ego_y + s_yaw * x_now + c_yaw * y_now
        ro = int(math.floor((wx - self._odom_ox) * inv_res))
        co = int(math.floor((wy - self._odom_oy) * inv_res))
        if 0 <= ro < odom_n and 0 <= co < odom_n:
          key = (ro, co)
          if gain > cell_gains.get(key, 0.0):
            cell_gains[key] = gain
          for nr, nc in ((ro - 1, co), (ro + 1, co), (ro, co - 1), (ro, co + 1)):
            if 0 <= nr < odom_n and 0 <= nc < odom_n:
              nkey = (nr, nc)
              if nbr_gain > cell_gains.get(nkey, 0.0):
                cell_gains[nkey] = nbr_gain
      else:
        moving_stamps.append((x_m, y_m, FUSE_RADIUS_M, FUSE_COST_MOVING))

    if cell_gains:
      for (ro, co), g in cell_gains.items():
        val = self._odom[ro, co] + g
        self._odom[ro, co] = EVIDENCE_MAX if val > EVIDENCE_MAX else val
      self._refresh_ego_evidence()

    occupied = self.occupied_mask()
    occluded = self.compute_radar_occluded(poses, active_corners, tracks, static_xy, occupied)
    return occupied, moving_stamps, occluded

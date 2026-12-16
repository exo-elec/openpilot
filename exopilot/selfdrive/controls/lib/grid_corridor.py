"""Physical BEV corridor room & occlusion-spot caution from gridd's `gridObjects`.

Pure rule-based helpers (no cereal, no Params, no ROS2) adapted from two proven
Autoware Universe modules:
  1. `behavior_path_planner` drivable-corridor obstacle clamping ->
     `grid_corridor_room()` tightens `arbiter.lane_room()` using measured
     physical obstacles (`COST_OBSTACLE`) and radar/stereo occlusion shadows
     (`COST_UNKNOWN` punching into observed road). Never widens beyond vision
     lane lines.
  2. `behavior_velocity_occlusion_spot_module` ->
     `occlusion_spot_speed_factor()` returns a gentle, bounded defensive speed
     cap (`[OCCLUSION_SPEED_FACTOR_MIN, 1.0]`) at urban/suburban speeds when a
     physical occluder (parked van/wall) AND an adjacent occluded blind pocket
     sit right beside the ego corridor ahead.

Frame contract:
  - `path.y_at(x)` and returned `(room_left, room_right)` are REP-103 (`+left`).
  - `grid_view.cost_at(forward, lateral_right)` / `occupancy_at(...)` accept
    pathd's `y right positive` convention (and negate internally), so queries
    pass `-y_left` once at the boundary.
"""
from __future__ import annotations

import math

import numpy as np

from exopilot.selfdrive.controls.lib.arbiter import EGO_HALF_WIDTH_M

# Cost/occupancy thresholds matching FusionCostmap (0 lane, 10 road, 25 uncertain, 50 unknown, 100 obstacle)
GRID_OBSTACLE_COST = 80.0
GRID_OBSTACLE_OCC = 0.70
GRID_UNKNOWN_COST = 45.0
GRID_ROAD_MAX_COST = 30.0

# Corridor room scanning geometry
CORRIDOR_MIN_X_M = 2.0
CORRIDOR_MIN_LOOKAHEAD_M = 12.0
CORRIDOR_MAX_LOOKAHEAD_M = 25.0
CORRIDOR_LOOKAHEAD_S = 1.2
CORRIDOR_X_STEP_M = 1.0
CORRIDOR_Y_STEP_M = 0.25
CORRIDOR_MAX_SEARCH_M = 3.5
CORRIDOR_OBSTACLE_MARGIN_M = 0.25

# Autoware occlusion_spot defensive city-speed caution
OCCLUSION_MIN_V_MPS = 3.0            # ~11 km/h: no trigger while creeping/stopped
OCCLUSION_MAX_CITY_V_MPS = 20.0      # ~72 km/h: never phantom-slow on 130 km/h highway
OCCLUSION_LOOKAHEAD_S = 1.5
OCCLUSION_MAX_DIST_M = 20.0
OCCLUSION_MIN_DIST_M = 3.0
OCCLUSION_OCCLUDER_LAT_MIN_M = 1.1   # inner edge of adjacent parked car / wall
OCCLUSION_OCCLUDER_LAT_MAX_M = 3.5
OCCLUSION_SHADOW_LAT_MIN_M = 1.2     # blind pocket immediately beside corridor
OCCLUSION_SHADOW_LAT_MAX_M = 3.2
OCCLUSION_SPEED_FACTOR_MIN = 0.85    # gentle defensive trim (stays above PathSelector 0.80 floor)


class GridView:
  """Minimal cereal-free BEV grid view matching `OccupancyGridView`'s query API."""

  def __init__(
    self,
    resolution: float,
    width: int,
    height: int,
    origin_x: float,
    origin_y: float,
    occupancy: np.ndarray,
    cost: np.ndarray,
  ) -> None:
    self.resolution = resolution
    self.width = width
    self.height = height
    self.origin_x = origin_x
    self.origin_y = origin_y
    self.occupancy = occupancy
    self.cost = cost

  @property
  def forward_max(self) -> float:
    return self.origin_y + self.height * self.resolution

  def _cell_indices(self, forward: float, lateral: float) -> tuple[int, int] | None:
    row = int(math.floor((forward - self.origin_y) / self.resolution))
    col = int(math.floor((-lateral - self.origin_x) / self.resolution))
    if row < 0 or row >= self.height or col < 0 or col >= self.width:
      return None
    return row, col

  def occupancy_at(self, forward: float, lateral: float) -> float | None:
    idx = self._cell_indices(forward, lateral)
    return None if idx is None else float(self.occupancy[idx])

  def cost_at(self, forward: float, lateral: float) -> float | None:
    idx = self._cell_indices(forward, lateral)
    return None if idx is None else float(self.cost[idx])


def grid_view_from_message(grid_msg) -> GridView | None:
  """Decode a cereal `gridObjects` message into a lightweight `GridView`, or None."""
  if grid_msg is None:
    return None
  width = int(getattr(grid_msg, 'width', 0))
  height = int(getattr(grid_msg, 'height', 0))
  resolution = float(getattr(grid_msg, 'resolution', 0.0) or 0.0)
  if width <= 0 or height <= 0 or resolution <= 0.0:
    return None
  occ_layer = None
  cost_layer = None
  for layer in getattr(grid_msg, 'layers', ()):
    if layer.name == 'occupancy':
      occ_layer = layer
    elif layer.name == 'cost':
      cost_layer = layer
  if occ_layer is None or not occ_layer.data:
    return None
  count = width * height
  occ_raw = np.frombuffer(occ_layer.data, dtype=np.uint8, count=count)
  if occ_raw.size != count:
    return None
  occ_scale = occ_layer.scale if occ_layer.scale != 0.0 else (1.0 / 255.0)
  occ = occ_raw.reshape((height, width)).astype(np.float32) * occ_scale + float(getattr(occ_layer, 'offset', 0.0))
  if cost_layer is not None and cost_layer.data:
    cost_raw = np.frombuffer(cost_layer.data, dtype=np.uint16, count=count)
    if cost_raw.size == count:
      cost_scale = cost_layer.scale if cost_layer.scale != 0.0 else 1.0
      cost = cost_raw.reshape((height, width)).astype(np.float32) * cost_scale + float(getattr(cost_layer, 'offset', 0.0))
    else:
      cost = np.zeros((height, width), dtype=np.float32)
  else:
    cost = np.zeros((height, width), dtype=np.float32)
  return GridView(resolution, width, height, float(grid_msg.originX), float(grid_msg.originY), occ, cost)


def _is_obstacle_cell(grid_view, x_fwd: float, y_left: float) -> bool:
  cost = grid_view.cost_at(x_fwd, -y_left)
  if cost is not None and cost >= GRID_OBSTACLE_COST:
    return True
  occ = grid_view.occupancy_at(x_fwd, -y_left)
  return occ is not None and occ >= GRID_OBSTACLE_OCC


def _is_unknown_cell(grid_view, x_fwd: float, y_left: float) -> bool:
  cost = grid_view.cost_at(x_fwd, -y_left)
  return cost is not None and GRID_UNKNOWN_COST <= cost < GRID_OBSTACLE_COST


def grid_corridor_room(
  grid_view,
  path,
  v_ego: float = 0.0,
  *,
  ego_half_width_m: float = EGO_HALF_WIDTH_M,
  obstacle_margin_m: float = CORRIDOR_OBSTACLE_MARGIN_M,
) -> tuple[float, float]:
  """Available lateral room `(room_left, room_right)` in metres permitted by
  measured physical obstacles and occlusion shadows in `grid_view`.

  Returns `(inf, inf)` when `grid_view` is None (caller's `min(lane_room, ...)`
  is then an exact no-op).

  Occlusion handling: when the ego centerline itself is confirmed drivable road
  (`cost <= GRID_ROAD_MAX_COST`), an adjacent `COST_UNKNOWN` cell represents an
  occlusion shadow punched by radar/stereo and also caps lateral nudge room so
  ego never nudges blind into a hidden pocket. When segmentation is degraded
  (entire road is unknown), only measured obstacles (`COST_OBSTACLE`) clamp room.
  """
  if grid_view is None:
    return math.inf, math.inf

  v_use = max(0.0, float(v_ego)) if math.isfinite(v_ego) else 0.0
  x_end = min(
    float(grid_view.forward_max) - float(grid_view.resolution),
    min(CORRIDOR_MAX_LOOKAHEAD_M, max(CORRIDOR_MIN_LOOKAHEAD_M, v_use * CORRIDOR_LOOKAHEAD_S)),
  )
  if x_end < CORRIDOR_MIN_X_M:
    return math.inf, math.inf

  room_left = math.inf
  room_right = math.inf
  n_x = int(math.floor((x_end - CORRIDOR_MIN_X_M) / CORRIDOR_X_STEP_M)) + 1
  n_y = int(math.floor(CORRIDOR_MAX_SEARCH_M / CORRIDOR_Y_STEP_M)) + 1

  for ix in range(n_x):
    x = CORRIDOR_MIN_X_M + ix * CORRIDOR_X_STEP_M
    y_c = float(path.y_at(x)) if path is not None else 0.0
    if not math.isfinite(y_c):
      continue
    center_cost = grid_view.cost_at(x, -y_c)
    road_observed = center_cost is not None and center_cost <= GRID_ROAD_MAX_COST

    # March outward on left (+1) and right (-1)
    for side in (1, -1):
      for iy in range(n_y):
        d_lat = ego_half_width_m + iy * CORRIDOR_Y_STEP_M
        y_q = y_c + side * d_lat
        blocked = _is_obstacle_cell(grid_view, x, y_q) or (road_observed and _is_unknown_cell(grid_view, x, y_q))
        if blocked:
          avail = max(0.0, d_lat - ego_half_width_m - obstacle_margin_m)
          if side > 0:
            room_left = min(room_left, avail)
          else:
            room_right = min(room_right, avail)
          break

  return room_left, room_right


def occlusion_spot_speed_factor(grid_view, path, v_ego: float) -> float:
  """Autoware `behavior_velocity_occlusion_spot` defensive speed trim `[0.85, 1.0]`.

  Triggers ONLY at urban/suburban speeds (`3..20 m/s`) when:
    1. Ego centerline ahead is observed road (`cost <= 30`, so `segd` off -> 1.0),
    2. A physical occluder (`COST_OBSTACLE`, e.g., parked van/bus) sits
       adjacent at `(x_obs, d_obs)` in `[1.1, 3.5] m` laterally, AND
    3. Ahead of the occluder's front edge (`x in (x_obs, x_obs + 4 m]`), the
       obstacle ENDS (not a continuous guardrail/wall!) and a blind shadow
       pocket (`COST_UNKNOWN` in `[45, 80)`) opens at or inside `d_obs + 0.5 m`.
       Off-road grass behind a continuous guardrail therefore never triggers.
  """
  if grid_view is None or not math.isfinite(v_ego):
    return 1.0
  if v_ego < OCCLUSION_MIN_V_MPS or v_ego > OCCLUSION_MAX_CITY_V_MPS:
    return 1.0

  x_end = min(
    float(grid_view.forward_max) - float(grid_view.resolution),
    min(OCCLUSION_MAX_DIST_M, max(8.0, v_ego * OCCLUSION_LOOKAHEAD_S)),
  )
  if x_end < OCCLUSION_MIN_DIST_M:
    return 1.0

  nearest_hazard_x: float | None = None
  n_x = int(math.floor((x_end - OCCLUSION_MIN_DIST_M) / CORRIDOR_X_STEP_M)) + 1

  for side in (1, -1):
    last_obs: tuple[float, float] | None = None  # (x_obs, inner_d_obs)
    for ix in range(n_x):
      x = OCCLUSION_MIN_DIST_M + ix * CORRIDOR_X_STEP_M
      y_c = float(path.y_at(x)) if path is not None else 0.0
      if not math.isfinite(y_c):
        continue
      center_cost = grid_view.cost_at(x, -y_c)
      if center_cost is None or center_cost > GRID_ROAD_MAX_COST:
        continue

      # Find nearest adjacent physical occluder on this slice
      obs_d: float | None = None
      d = OCCLUSION_OCCLUDER_LAT_MIN_M
      while d <= OCCLUSION_OCCLUDER_LAT_MAX_M + 1e-6:
        if _is_obstacle_cell(grid_view, x, y_c + side * d):
          obs_d = d
          break
        d += 0.5

      if obs_d is not None:
        last_obs = (x, obs_d)
        continue

      # Obstacle ended before this slice: check if a blind shadow opens at/inside its lateral band
      if last_obs is not None and 0.0 < (x - last_obs[0]) <= 4.0:
        d_lim = min(OCCLUSION_SHADOW_LAT_MAX_M, last_obs[1] + 0.5)
        has_shadow = False
        d = OCCLUSION_SHADOW_LAT_MIN_M
        while d <= d_lim + 1e-6:
          if _is_unknown_cell(grid_view, x, y_c + side * d):
            has_shadow = True
            break
          d += 0.5
        if has_shadow:
          nearest_hazard_x = x if nearest_hazard_x is None else min(nearest_hazard_x, x)
          break

  if nearest_hazard_x is None:
    return 1.0
  # Gentle proximity ramp: 1.0 at x_end down to OCCLUSION_SPEED_FACTOR_MIN (0.85) at 3 m
  frac = max(0.0, min(1.0, (x_end - nearest_hazard_x) / max(x_end - OCCLUSION_MIN_DIST_M, 1.0)))
  return 1.0 - (1.0 - OCCLUSION_SPEED_FACTOR_MIN) * frac

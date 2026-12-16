"""Tests for Autoware-aligned BEV footprint sweep, physical corridor tightening,
and occlusion-spot caution (`grid_corridor.py`, `avoidance.py`, `pathd.py`)."""
from __future__ import annotations

import math
from types import SimpleNamespace as NS

import numpy as np

import cereal.messaging as messaging
from exopilot.selfdrive.controls.lib.cutin_speed import PlannedPath
from exopilot.selfdrive.controls.lib.grid_corridor import (
  OCCLUSION_SPEED_FACTOR_MIN,
  grid_corridor_room,
  grid_view_from_message,
  occlusion_spot_speed_factor,
)
from exopilot.selfdrive.controls.lib.path_selector import PObj
from exopilot.selfdrive.gridd.fusion_costmap import COST_OBSTACLE, COST_ROAD, FusionCostmap
from exopilot.selfdrive.gridd.lazy_bev import BEV_GRID
from exopilot.selfdrive.gridd.occupancy import fill_grid_objects
from exopilot.selfdrive.pathd.avoidance import OccupancyGridView
from exopilot.selfdrive.pathd.pathd import PathD


def _make_grid_msg(cm: FusionCostmap):
  occ = np.full((BEV_GRID.rows, BEV_GRID.cols), 0.5, dtype=np.float32)
  msg = messaging.new_message('gridObjects')
  fill_grid_objects(msg.gridObjects, 0, occ, cm.costmap)
  return msg.gridObjects


def test_swept_ego_footprint_catches_protruding_side_obstacle():
  """Autoware costmap_generator footprint check: an obstacle at y=+0.75 m left
  leaves the centerline cell [0.0, 0.5) clear (y=0.0) but strikes our 0.90 m ego half-width."""
  cm = FusionCostmap()
  cm.add_obstacle(12.0, 0.75, 0.4, 0.4, COST_OBSTACLE)  # 12 m ahead, [0.55, 0.95] m LEFT
  view = OccupancyGridView.from_message(_make_grid_msg(cm))

  path_x = [float(x) for x in range(25)]
  path_y = [0.0] * len(path_x)  # straight centerline

  # Swept ego footprint catches it; centerline-only misses it
  hit = view.first_high_score_along_path(path_x, path_y)
  assert hit is not None and math.isclose(hit[0], 12.0, abs_tol=1.0)
  assert view.first_high_score_along_path(path_x, path_y, half_width_m=0.0) is None

  # Obstacle safely in the adjacent lane (2.2 m left) must NOT trigger ego path hit
  cm_adj = FusionCostmap()
  cm_adj.add_obstacle(12.0, 2.2, 0.5, 0.5, COST_OBSTACLE)
  view_adj = OccupancyGridView.from_message(_make_grid_msg(cm_adj))
  assert view_adj.first_high_score_along_path(path_x, path_y) is None


def test_grid_corridor_room_tightens_for_physical_barrier_and_occlusion_shadow():
  """Physical barriers clamp room_left/room_right; occlusion shadows also clamp
  when ego lane is confirmed road, while degraded-segmentation all-unknown grids
  do NOT falsely zero out nudge room."""
  # 1. Degraded segmentation (entire grid COST_UNKNOWN) + physical wall at y = +1.7 m left
  cm_deg = FusionCostmap()
  cm_deg.add_obstacle(10.0, 1.7, 1.0, 0.5, COST_OBSTACLE)  # inner edge at y=+1.45 m
  gv_deg = grid_view_from_message(_make_grid_msg(cm_deg))
  r_left, r_right = grid_corridor_room(gv_deg, PlannedPath.straight(), v_ego=15.0)
  assert 0.0 <= r_left <= 0.35
  assert math.isinf(r_right)  # all-unknown right side does NOT collapse to 0 when road unseen

  # 2. Observed drivable road + radar occlusion shadow punched into left adjacent strip at y=+1.5 m
  cm_occ = FusionCostmap()
  cm_occ.apply_drivable(np.full((BEV_GRID.rows, BEV_GRID.cols), COST_ROAD, dtype=np.uint16))
  shadow = np.zeros((BEV_GRID.rows, BEV_GRID.cols), dtype=bool)
  r0, c0, _ = BEV_GRID.cells(10.0, 1.45)
  shadow[int(r0):int(r0) + 4, int(c0):int(c0) + 4] = True
  cm_occ.mark_occluded(shadow)
  gv_occ = grid_view_from_message(_make_grid_msg(cm_occ))
  ol, oright = grid_corridor_room(gv_occ, PlannedPath.straight(), v_ego=15.0)
  assert ol <= 0.35          # blind shadow blocks nudging left
  assert math.isinf(oright)  # clear road on right stays unrestricted


def test_occlusion_spot_speed_factor_city_only_and_requires_occluder_plus_shadow():
  """Autoware occlusion_spot: trims city speed [0.85, 1.0] when a parked van +
  blind shadow sit beside the corridor, stays 1.0 on highway or without shadow."""
  cm = FusionCostmap()
  cm.apply_drivable(np.full((BEV_GRID.rows, BEV_GRID.cols), COST_ROAD, dtype=np.uint16))
  # Parked van on the right at (8 m, -2.0 m)
  cm.add_obstacle(8.0, -2.0, 2.0, 1.5, COST_OBSTACLE)
  gv_no_shadow = grid_view_from_message(_make_grid_msg(cm))
  assert occlusion_spot_speed_factor(gv_no_shadow, PlannedPath.straight(), 10.0) == 1.0

  # Add radar/stereo blind shadow right past the parked van at (10 m, -2.0 m)
  shadow = np.zeros((BEV_GRID.rows, BEV_GRID.cols), dtype=bool)
  rs, cs, _ = BEV_GRID.cells(10.0, -2.0)
  shadow[int(rs):int(rs) + 4, int(cs) - 1:int(cs) + 2] = True
  cm.mark_occluded(shadow)
  gv_shadow = grid_view_from_message(_make_grid_msg(cm))

  # City speed (10 m/s = 36 km/h): triggers gentle bounded caution
  f_city = occlusion_spot_speed_factor(gv_shadow, PlannedPath.straight(), 10.0)
  assert OCCLUSION_SPEED_FACTOR_MIN <= f_city < 1.0

  # Highway speed (36.1 m/s = 130 km/h): never phantom-brakes
  assert occlusion_spot_speed_factor(gv_shadow, PlannedPath.straight(), 36.1) == 1.0

  # Degraded segmentation (all COST_UNKNOWN): no false trigger
  cm_deg = FusionCostmap()
  cm_deg.add_obstacle(8.0, -2.0, 2.0, 1.5, COST_OBSTACLE)
  gv_deg = grid_view_from_message(_make_grid_msg(cm_deg))
  assert occlusion_spot_speed_factor(gv_deg, PlannedPath.straight(), 10.0) == 1.0

  # Continuous roadside guardrail with off-road grass (COST_UNKNOWN) behind it: NO false trigger!
  cm_guard = FusionCostmap()
  cm_guard.apply_drivable(np.full((BEV_GRID.rows, BEV_GRID.cols), COST_ROAD, dtype=np.uint16))
  cm_guard.add_obstacle(12.0, -2.0, 22.0, 0.5, COST_OBSTACLE)  # continuous barrier x in [1, 23] m
  grass = np.zeros((BEV_GRID.rows, BEV_GRID.cols), dtype=bool)
  _, c_grass, _ = BEV_GRID.cells(10.0, -2.5)
  grass[:, :int(c_grass) + 1] = True  # grass/off-road outside the guardrail
  cm_guard.mark_occluded(grass)
  gv_guard = grid_view_from_message(_make_grid_msg(cm_guard))
  assert occlusion_spot_speed_factor(gv_guard, PlannedPath.straight(), 10.0) == 1.0


def test_pathd_step_clamps_lateral_nudge_against_grid_guardrail():
  """End-to-end PathD.step(): a vehicle encroaching from the right asks to nudge
  left, but a physical radar guardrail on the left in gridObjects clamps
  room_left to 0 so PathSelector refuses to nudge into the wall and slows instead."""
  class _Source:
    def objects(self, _sm):
      # Car close on our RIGHT (y = -2.2 m, car half-width + ego half-width = 1.85 m,
      # gap = 0.35 m < 0.8 m wanted -> wants to nudge LEFT +0.45 m)
      return [PObj(1, 'car', 4.0, -2.2, 0.0, 0.0, 0.9)], True

  class _SM(dict):
    def __init__(self, data, valid, alive):
      super().__init__(data)
      self.valid = valid
      self.alive = alive

  # Wide painted lane lines (+2.0 m left, -2.0 m right in REP-103 -> y-RIGHT in modelV2: -2.0, +2.0)
  model_v2 = NS(
    laneLines=[
      NS(y=[-5.0] * 10),
      NS(y=[-2.0] * 10),  # left line -> plenty of vision room_left (~0.9 m)
      NS(y=[2.0] * 10),   # right line
      NS(y=[5.0] * 10),
    ],
    laneLineProbs=[0.9, 0.9, 0.9, 0.9],
    position=NS(x=[float(i) for i in range(10)], y=[0.0] * 10),
  )

  # Without gridObjects: PathSelector nudges LEFT (+offset_m > 0)
  sm_open = _SM({'modelV2': model_v2}, {'modelV2': True, 'gridObjects': False}, {'gridObjects': False})
  pd_open = PathD(_Source())
  sel_open, room_open, _ = pd_open.step(sm_open, v_ego=15.0)
  assert room_open[0] > 0.5
  assert sel_open.offset_m > 0.2 and sel_open.reason == 'nudge'

  # With a physical radar guardrail right along the left side (y = +1.15 m) in gridObjects:
  cm = FusionCostmap()
  cm.add_obstacle(8.0, 1.15, 10.0, 0.5, COST_OBSTACLE)
  grid_msg = _make_grid_msg(cm)
  sm_wall = _SM(
    {'modelV2': model_v2, 'gridObjects': grid_msg},
    {'modelV2': True, 'gridObjects': True},
    {'gridObjects': True},
  )
  pd_wall = PathD(_Source())
  sel_wall, room_wall, _ = pd_wall.step(sm_wall, v_ego=15.0)
  assert room_wall[0] == 0.0
  assert sel_wall.offset_m <= 0.0
  assert sel_wall.speed_factor < 1.0 and sel_wall.reason == 'slow'

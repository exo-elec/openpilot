"""Tests for RadarStaticGrid (SE(2) highway warp, latency compensation, speckle
rejection, passing-car occlusion memory, parked-car shadow, cliff safety, and
pacing-car suppression)."""
from __future__ import annotations

import math
from types import SimpleNamespace as NS

import numpy as np

import cereal.messaging as messaging
from exopilot.selfdrive.gridd.fusion_costmap import (
  COST_OBSTACLE, COST_ROAD, COST_UNKNOWN, FusionCostmap,
)
from exopilot.selfdrive.gridd.lazy_bev import BEV_GRID
from exopilot.selfdrive.gridd.occupancy import GridD
from exopilot.selfdrive.gridd.radar_occupancy import EVIDENCE_THRESHOLD, RadarStaticGrid
from openpilot.selfdrive.controls.radar_corner_geometry import CornerPose


POSES = {
  0: CornerPose(3.5, 0.8, 0.5, 0.0, 0.0, 45.0, True),    # FL
  1: CornerPose(3.5, -0.8, 0.5, 0.0, 0.0, -45.0, True),  # FR
  2: CornerPose(-0.5, 0.8, 0.5, 0.0, 0.0, 135.0, True),  # RL
  3: CornerPose(-0.5, -0.8, 0.5, 0.0, 0.0, -135.0, True),  # RR
}


def _pt(x_m: float, y_m: float, *, static: bool = True, corner: int = 0, track_id: int = 0):
  return NS(
    rangM=math.hypot(x_m, y_m),
    azimuth=math.degrees(math.atan2(y_m, x_m)),
    snrDb=22.0,
    isStatic=static,
    corner=corner,
    trackId=track_id,
  )


def test_130kmh_highway_curve_se2_warp_keeps_guardrail_locked_without_lane_smear():
  """At 130 km/h (36.1 m/s) on a 300 m radius left curve, a continuous curved
  guardrail at y = +4.0 m (radius 296 m around (0, 300)) must stay locked to
  the guardrail arc after 0.5 s of travel and never smear into the ego lane."""
  grid = RadarStaticGrid()
  v = 36.1
  radius = 300.0
  yaw_rate = v / radius  # +left

  # Sample guardrail arc along r_guard = 296 m for forward x in [0, 40] m
  arc_pts = []
  for x in np.linspace(0.0, 40.0, 41):
    y = radius - math.sqrt(max(0.0, (radius - 4.0) ** 2 - x * x))
    arc_pts.append(_pt(x, y, static=True, corner=0))

  # Establish guardrail over 8 ticks (0.40 s = 4 BLE 10 Hz frames) at 20 Hz
  t = 0.0
  for _ in range(8):
    grid.step(t, v_forward=v, yaw_rate=yaw_rate)
    grid.update(arc_pts, [], POSES, [0], v_forward=v, yaw_rate=yaw_rate)
    t += 0.05
  peak_before_coast = float(grid.evidence.max())

  # Now warp forward 0.50 s (18.05 m along the curve) with NO new detections
  for _ in range(10):
    grid.step(t, v_forward=v, yaw_rate=yaw_rate)
    t += 0.05
  # Lossless rolling odom grid: peak decays purely by exp(-0.5/1.2), zero bilinear blur
  assert math.isclose(float(grid.evidence.max()), peak_before_coast * math.exp(-0.5 / 1.2), rel_tol=1e-2)

  occ = grid.occupied_mask()
  # Check points along the remaining curved guardrail at x = 10 m and x = 15 m
  for x_check in (10.0, 15.0):
    y_guard = radius - math.sqrt((radius - 4.0) ** 2 - x_check * x_check)
    r, c, inside = BEV_GRID.cells(x_check, y_guard)
    assert inside
    assert bool(np.any(occ[max(0, int(r) - 1):int(r) + 2, max(0, int(c) - 1):int(c) + 2]))
    # Ego lane center (along r = 300 m curve) must remain completely clean!
    y_ego = radius - math.sqrt(radius ** 2 - x_check * x_check)
    re, ce, _ = BEV_GRID.cells(x_check, y_ego)
    assert not occ[int(re), int(ce)]


def test_130kmh_latency_compensation_shifts_points_to_current_frame():
  """At 130 km/h (36.1 m/s) with 150 ms end-to-end age, a guardrail point
  measured at x=20.0 m must land at x=20.0 - 5.415 = 14.585 m."""
  grid = RadarStaticGrid()
  v = 36.1
  age = 0.15
  pts = [_pt(20.0, 4.0, static=True, corner=0)]
  # Two direct updates (simulating 2 consistent frames at the shifted position)
  grid.update(pts, [], POSES, [0], age_s=age, v_forward=v, yaw_rate=0.0, dt_override=0.10)
  occ, _, _ = grid.update(pts, [], POSES, [0], age_s=age, v_forward=v, yaw_rate=0.0, dt_override=0.10)

  r_comp, c_comp, _ = BEV_GRID.cells(20.0 - v * age, 4.0)
  r_raw, c_raw, _ = BEV_GRID.cells(20.0, 4.0)
  assert occ[int(r_comp), int(c_comp)]
  assert not occ[int(r_raw), int(c_raw)]


def test_single_cfar_blip_rejected_even_when_repeated_across_two_20hz_ticks():
  """A single stray 10 Hz CFAR blip on a stationary world point (moving closer
  by v_ego*dt each tick) held across two 20 Hz radar4d cycles (0.10 s) must stay
  below confirmation threshold; a persistent 2-frame (0.15 s) boundary must
  confirm; a phantom point stuck at fixed ego x while moving at 25 m/s never
  accumulates into a static obstacle."""
  grid = RadarStaticGrid()
  v = 25.0

  # Real stationary world point at world x = 15.0 m (ego-frame x = 15.0 - v*t)
  # Tick 1 & Tick 2 (100 ms total = one 10 Hz BLE point frame repeated at 20 Hz)
  grid.step(0.0, v_forward=v)
  occ1, _, _ = grid.update([_pt(15.0, 4.0, static=True, corner=0)], [], POSES, [0])
  r1, c1, _ = BEV_GRID.cells(15.0, 4.0)
  assert not occ1[int(r1), int(c1)]

  grid.step(0.05, v_forward=v)
  occ2, _, _ = grid.update([_pt(15.0 - v * 0.05, 4.0, static=True, corner=0)], [], POSES, [0])
  r2, c2, _ = BEV_GRID.cells(15.0 - v * 0.05, 4.0)
  assert not occ2[int(r2), int(c2)]
  assert grid.evidence[int(r2), int(c2)] < EVIDENCE_THRESHOLD

  # Tick 3 (second consecutive 10 Hz frame arrives -> 150 ms total): confirms!
  grid.step(0.10, v_forward=v)
  occ3, _, _ = grid.update([_pt(15.0 - v * 0.10, 4.0, static=True, corner=0)], [], POSES, [0])
  r3, c3, _ = BEV_GRID.cells(15.0 - v * 0.10, 4.0)
  assert occ3[int(r3), int(c3)]

  # Moving phantom point staying fixed at ego x=10.0 while v=25 m/s never confirms
  grid2 = RadarStaticGrid()
  fixed_ego = [_pt(10.0, 4.0, static=True, corner=0)]
  rf, cf, _ = BEV_GRID.cells(10.0, 4.0)
  for k in range(6):
    grid2.step(k * 0.05, v_forward=v)
    occ_f, _, _ = grid2.update(fixed_ego, [], POSES, [0])
    assert not occ_f[int(rf), int(cf)]


def test_passing_car_occludes_road_while_remembering_guardrail_behind_it():
  """When a passing car moves between FL radar and a previously observed
  guardrail:
  1. The remembered guardrail stays COST_OBSTACLE (not erased).
  2. Semantic COST_ROAD in the passing car's shadow becomes COST_UNKNOWN (50).
  3. Empty space without radar returns never becomes COST_ROAD."""
  grid = RadarStaticGrid()
  # Guardrail on the left at y = +7.5 m, x = 8..16 m (well inside FL FOV from (3.5, 0.8, +45 deg))
  guardrail = [_pt(x, 7.5, static=True, corner=0) for x in (10.0, 11.0, 12.0, 13.0, 14.0)]
  t = 0.0
  for _ in range(5):
    grid.step(t, v_forward=0.0)
    grid.update(guardrail, [], POSES, [0])
    t += 0.05

  # Now a passing car pulls alongside at (7.5, 4.0) blocking FL's view of (12.0, 7.5)
  passing_track = [{'dRel': 7.5, 'yRel': 4.0, 'length': 4.5, 'width': 2.0}]
  grid.step(t, v_forward=0.0)
  occ, _, occluded = grid.update([], passing_track, POSES, [0])

  cm = FusionCostmap()
  cm.apply_drivable(np.full((BEV_GRID.rows, BEV_GRID.cols), COST_ROAD, dtype=np.uint16))
  cm.mark_occupied(occ)
  cm.mark_occluded(occluded)

  # Guardrail behind the passing car is remembered as COST_OBSTACLE (100)!
  assert cm.get_cost_at(12.0, 7.5) == COST_OBSTACLE
  # Semantic road directly behind the passing car (between car and guardrail, e.g. (10.5, 6.2)) is now COST_UNKNOWN (50)
  assert cm.get_cost_at(10.5, 6.2) == COST_UNKNOWN
  # Unoccluded semantic road in front of the passing car remains COST_ROAD (10)
  assert cm.get_cost_at(5.5, 2.2) == COST_ROAD


def test_parked_car_becomes_obstacle_and_casts_shadow_behind_itself():
  """A parked car (static radar dots, no moving track) stamps COST_OBSTACLE
  and shadows hidden space behind it to COST_UNKNOWN."""
  grid = RadarStaticGrid()
  parked = [_pt(7.5, 4.0, static=True, corner=0), _pt(8.0, 4.0, static=True, corner=0)]
  t = 0.0
  for _ in range(4):
    grid.step(t, v_forward=0.0)
    occ, _, occluded = grid.update(parked, [], POSES, [0])
    t += 0.05

  cm = FusionCostmap()
  cm.apply_drivable(np.full((BEV_GRID.rows, BEV_GRID.cols), COST_ROAD, dtype=np.uint16))
  cm.mark_occupied(occ)
  cm.mark_occluded(occluded)

  assert cm.get_cost_at(7.5, 4.0) == COST_OBSTACLE
  # Behind the parked car along ray from FL (3.5, 0.8) through (7.5, 4.0) -> (11.5, 7.2)
  assert cm.get_cost_at(11.5, 7.2) == COST_UNKNOWN


def test_empty_radar_rays_never_mark_cliff_as_drivable_road():
  """A cliff / drop-off produces zero radar returns; FusionCostmap must stay
  COST_UNKNOWN (50), never COST_ROAD (10)."""
  grid = RadarStaticGrid()
  grid.step(0.0, v_forward=15.0)
  occ, moving, occluded = grid.update([], [], POSES, [0, 1])

  cm = FusionCostmap()
  cm.mark_occupied(occ)
  cm.mark_occluded(occluded)
  assert not np.any(occ)
  assert moving == []
  assert not np.any(occluded)
  assert cm.get_cost_at(10.0, 5.0) == COST_UNKNOWN


def test_multi_corner_cross_coverage_clears_occlusion_seen_by_other_radar():
  """A cell shadowed from FL (0) by a car at (7.5, 4.0) is NOT occluded if
  RL (2) at (-0.5, 0.8) has a clear line of sight to a cell in its FOV."""
  grid = RadarStaticGrid()
  # Put an occluder along FL's ray toward (-2.0, 6.0)? Use a cell in BOTH FL and RL FOVs:
  # FL at (3.5, 0.8, +45 deg) sees (1.5, 8.0) at angle ~105 deg? No, use a cell at (3.5, 8.0):
  # From FL (3.5, 0.8, yaw=45): dx=0, dy=7.2 -> world ang=90, rel=+45 (IN FL FOV!).
  # From RL (-0.5, 0.8, yaw=135): dx=4.0, dy=7.2 -> world ang=60.9, rel=-74.1 (outside -60).
  # Let's check (2.0, 8.0):
  # From FL (3.5, 0.8, yaw=45): dx=-1.5, dy=7.2 -> world ang=101.8, rel=+56.8 (IN FL FOV!).
  # From RL (-0.5, 0.8, yaw=135): dx=2.5, dy=7.2 -> world ang=70.9 -> rel=-64.1 (just outside).
  # Check (1.5, 8.0):
  # From FL (3.5, 0.8, yaw=45): dx=-2.0, dy=7.2 -> world ang=105.5, rel=+60.5 (just outside).
  # Use custom two-corner overlap poses directly facing +left (+90 deg):
  overlap_poses = {
    0: CornerPose(3.0, 0.8, 0.5, 0.0, 0.0, 90.0, True),
    2: CornerPose(-1.0, 0.8, 0.5, 0.0, 0.0, 90.0, True),
  }
  # Car right in front of corner 0 at (3.0, 3.8) shadows (3.0, 8.0) from corner 0,
  # while corner 2 at (-1.0, 0.8) sees (3.0, 8.0) cleanly at rel = -29 deg!
  car = [{'dRel': 3.0, 'yRel': 3.8, 'length': 2.0, 'width': 2.0}]
  _, _, occ_single = grid.update([], car, overlap_poses, [0])
  _, _, occ_dual = grid.update([], car, overlap_poses, [0, 2])

  r, c, _ = BEV_GRID.cells(3.0, 8.0)
  assert occ_single[int(r), int(c)]
  assert not occ_dual[int(r), int(c)]


def test_pacing_car_static_dots_suppressed_from_static_evidence():
  """Static-flagged dots inside an active moving track footprint (even at 130 km/h
  with 150 ms age_s latency compensation!) must be routed to ephemeral moving
  stamps instead of polluting RadarStaticGrid."""
  grid = RadarStaticGrid()
  pacing_track = [{'dRel': 5.0, 'yRel': 3.5, 'length': 4.5, 'width': 1.8}]
  # Dot right on the pacing car + dot on the real guardrail 3 m further left
  pts = [
    _pt(5.2, 3.6, static=True, corner=0),
    _pt(5.2, 6.5, static=True, corner=0),
  ]
  for _ in range(3):
    occ, moving, _ = grid.update(
      pts, pacing_track, POSES, [0], age_s=0.15, v_forward=36.1, dt_override=0.10,
    )

  # Neither the car's raw cell nor its age-shifted cell may accumulate static evidence!
  r_car, c_car, _ = BEV_GRID.cells(5.2, 3.6)
  r_shift, c_shift, _ = BEV_GRID.cells(5.2 - 36.1 * 0.15, 3.6)
  r_wall, c_wall, _ = BEV_GRID.cells(5.2 - 36.1 * 0.15, 6.5)
  assert not occ[int(r_car), int(c_car)] and grid.evidence[int(r_car), int(c_car)] == 0.0
  assert not occ[int(r_shift), int(c_shift)] and grid.evidence[int(r_shift), int(c_shift)] == 0.0
  assert len(moving) == 1
  assert occ[int(r_wall), int(c_wall)]


def test_gridd_fuse_radar4d_integrates_static_grid_and_respects_stereo_ground():
  """End-to-end GridD._fuse_radar4d with RadarStaticGrid: stereo-observed ground
  is not occluded by a side-radar shadow, while blind-spot semantic road IS."""
  class _Host:
    _fuse_radar4d = GridD._fuse_radar4d

  host = _Host()
  host._radar_static_grid = RadarStaticGrid()
  host._r2d_corner_pose = POSES
  host._active_costmap = FusionCostmap()
  host._active_costmap.apply_drivable(np.full((BEV_GRID.rows, BEV_GRID.cols), COST_ROAD, dtype=np.uint16))

  # Stereo sees flat ground at (10.5, 6.2), NOT at (12.0, 7.5)
  stereo_ground = np.zeros((BEV_GRID.rows, BEV_GRID.cols), dtype=bool)
  rs, cs, _ = BEV_GRID.cells(10.5, 6.2)
  stereo_ground[int(rs), int(cs)] = True
  host._stereo_observation = NS(ground=stereo_ground)

  msg = messaging.new_message('radar4d')
  r4 = msg.radar4d
  r4.bleCorners = [0]
  objs = r4.init('objects', 1)
  objs[0].trackId = 10
  objs[0].corner = 0
  objs[0].rangM = math.hypot(7.5, 4.0)
  objs[0].azimuth = math.degrees(math.atan2(4.0, 7.5))
  objs[0].elevation = 0.0
  objs[0].vRel = -2.0
  objs[0].aRel = 0.0
  objs[0].lengthM = 4.5
  objs[0].widthM = 2.0
  objs[0].dynProp = 1

  host._fuse_radar4d(r4, [])
  # Stereo-measured ground cell stayed COST_ROAD despite radar shadow
  assert host._active_costmap.get_cost_at(10.5, 6.2) == COST_ROAD
  # Non-stereo cell deeper in the radar shadow became COST_UNKNOWN
  assert host._active_costmap.get_cost_at(12.0, 7.5) == COST_UNKNOWN

"""Faults of the pathd process (avoidance.PathD) that the simulation work found, on real cereal messages."""
import time

import numpy as np
import pytest

from exopilot.tests.test_pathd_process import commanded, feed, pathd, road, speed  # noqa: F401  (pathd is a fixture)

V = 20.0


def grid(distance=None):
  """gridObjects as gridd fills it: open road, or a 1.8 m wide car's rear `distance` m ahead in our lane."""
  from exopilot.selfdrive.gridd.occupancy import BEV_GRID, fill_grid_objects
  occ = np.full((BEV_GRID.rows, BEV_GRID.cols), 0.05)
  if distance is not None:
    r0 = int((distance - BEV_GRID.origin_forward) / BEV_GRID.resolution)
    c0 = int((-0.9 - BEV_GRID.origin_left) / BEV_GRID.resolution)
    n = lambda metres: max(1, round(metres / BEV_GRID.resolution))  # noqa: E731
    occ[r0:r0 + n(2.0), c0:c0 + n(1.8)] = 0.95
  return lambda g: fill_grid_objects(g, 0, occ, None)


def drive(d, **extra):
  return feed(d, carState=speed(V), modelV2=road(1.8, lambda x: 0.0), drivingModelData=commanded(0.0), **extra)


def nav_limit(n):
  n.speedLimit = 10.0


def test_the_same_frame_without_a_grid_or_nav_limit_publishes(pathd):  # noqa: F811
  assert drive(pathd).trajectoryAlertLevel == 'none'


def test_a_valid_grid_does_not_crash_pathd(pathd):  # noqa: F811
  drive(pathd, gridObjects=grid())


def test_a_lower_speed_limit_does_not_crash_pathd(pathd):  # noqa: F811
  drive(pathd, navInstruction=nav_limit)


def test_a_tracked_lead_does_not_crash_the_speed_reduction():
  from exopilot.selfdrive.pathd.avoidance import compute_speed_reduction, predict_clusters
  from exopilot.selfdrive.pathd.track import TrackedCluster
  lead = [TrackedCluster(track_id=1, x=0.0, z=30.0, vz=-5.0)]
  compute_speed_reduction(lead, predict_clusters(lead), V)


def final_level(d, monkeypatch, distance, closing):
  """Alert level when the car ahead, closing at this speed, has come to `distance` m, after 2 s on the grid at 20 Hz."""
  now = [1000.0]
  monkeypatch.setattr(time, 'monotonic', lambda: now[0])
  for i in range(40, -1, -1):
    level = drive(d, gridObjects=grid(distance + closing * 0.05 * i)).trajectoryAlertLevel
    now[0] += 0.05
  return level


@pytest.mark.parametrize('distance', (36.0, 53.0))
def test_a_lead_at_a_normal_headway_is_not_critical(pathd, monkeypatch, distance):  # noqa: F811
  """A lead driving at our own speed, 1.8 s and 2.7 s ahead at 20 m/s."""
  assert final_level(pathd, monkeypatch, distance, 0.0) != 'critical'


@pytest.mark.parametrize('distance', (22.0, 24.0))           # on the 22.7 m model point, and between 22.7 m and 27.0 m
def test_an_obstacle_between_two_path_points_is_seen(pathd, monkeypatch, distance):  # noqa: F811
  assert final_level(pathd, monkeypatch, distance, 15.0) == 'critical'

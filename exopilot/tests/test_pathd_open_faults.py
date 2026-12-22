"""Open faults of the pathd process (avoidance.PathD), on real cereal messages. All reproducers, all xfail(strict)."""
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


@pytest.mark.xfail(strict=True, raises=ValueError,
                   reason='avoidance.first_high_score_along_path: `not distances` on a numpy path; pathd exits on the first valid grid')
def test_a_valid_grid_does_not_crash_pathd(pathd):  # noqa: F811
  drive(pathd, gridObjects=grid())


@pytest.mark.xfail(strict=True, raises=ValueError,
                   reason='avoidance.PathD.update: `if path_x` on a numpy path; pathd exits whenever a speed reduction is finite')
def test_a_lower_speed_limit_does_not_crash_pathd(pathd):  # noqa: F811
  drive(pathd, navInstruction=nav_limit)


@pytest.mark.xfail(strict=True, raises=AttributeError, reason='track.TrackedCluster and predict.PredictedCluster have track_id, the consumer reads trackId')
def test_a_tracked_lead_does_not_crash_the_speed_reduction():
  from exopilot.selfdrive.pathd.avoidance import compute_speed_reduction, predict_clusters
  from exopilot.selfdrive.pathd.track import TrackedCluster
  lead = [TrackedCluster(track_id=1, x=0.0, z=30.0, vz=-5.0)]
  compute_speed_reduction(lead, predict_clusters(lead), V)


def grid_level(d, distance):
  """Alert level for a car `distance` m ahead on a straight path. Lists instead of arrays step around the numpy crash above."""
  from cereal import messaging
  from exopilot.selfdrive.pathd.avoidance import OccupancyGridView
  from openpilot.selfdrive.modeld.constants import ModelConstants
  m = messaging.new_message('gridObjects')
  grid(distance)(m.gridObjects)
  xs = list(ModelConstants.X_IDXS)
  return d._validate_trajectory_safety(xs, [0.0] * len(xs), None, OccupancyGridView.from_message(m.gridObjects))[2]


@pytest.mark.xfail(strict=True, reason='avoidance._check_grid_collision ignores speed: an occupied cell on the path is "critical" (-2.5 m/s^2)')
@pytest.mark.parametrize('distance', (36.0, 53.0))
def test_a_lead_at_a_normal_headway_is_not_critical(pathd, distance):  # noqa: F811
  """The grid holds no speed, so this is also what a lead driving at our own speed gives (1.8 s and 2.7 s at 20 m/s)."""
  assert grid_level(pathd, distance) != 'critical'


@pytest.mark.xfail(strict=True, reason='avoidance.first_high_score_along_path samples only the 33 model points, up to 6 m apart within the grid')
def test_an_obstacle_between_two_path_points_is_seen(pathd):  # noqa: F811
  assert grid_level(pathd, 22.0) == 'critical'             # on the 22.7 m point
  assert grid_level(pathd, 24.0) == 'critical'             # between 22.7 m and 27.0 m

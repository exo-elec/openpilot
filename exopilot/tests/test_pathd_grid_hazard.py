"""Obstacles on gridd's grid through the real pathd process: real cereal messages at 20 Hz on a virtual clock."""
import time

import numpy as np
import pytest

from cereal import messaging
from exopilot.selfdrive.gridd.lazy_bev import BEV_GRID
from exopilot.selfdrive.gridd.occupancy import fill_grid_objects
from exopilot.selfdrive.pathd.grid_hazard import ACTUATOR_S, BRAKE_MS2, FRONT_M, RAMP_S
from exopilot.tests.test_pathd_process import commanded, feed, pathd, road, speed  # noqa: F401
from openpilot.selfdrive.controls.controlsd import NORMAL_BRAKE_LIMIT_MS2

DT = 0.05


@pytest.fixture
def clock(monkeypatch):
  now = [1000.0]
  monkeypatch.setattr(time, 'monotonic', lambda: now[0])
  return now


def grid(*boxes, layer='occupancy'):
  """gridObjects as gridd fills it; a box is (near face m ahead, centre m left, length, width)."""
  occ = np.full((BEV_GRID.rows, BEV_GRID.cols), 0.5, np.float32)
  cost = np.full((BEV_GRID.rows, BEV_GRID.cols), 50, np.uint16)
  for near, left, length, width in boxes:
    rows = np.arange(BEV_GRID.rows)
    cols = np.arange(BEV_GRID.cols)
    forward, lat = BEV_GRID.center(rows, cols)
    hit = np.ix_((forward >= near) & (forward < near + length), np.abs(lat - left) <= width / 2.0)
    cost[hit] = 100
    if layer == 'occupancy':
      occ[hit] = 0.9

  def fill(g):
    fill_grid_objects(g, 1, occ, cost)
  return fill


STRAIGHT = road(1.8, lambda x: 0.0)


def drive(pathd, clock, boxes, frames=80, v=20.0, layer='occupancy', **msgs):  # noqa: F811
  """Constant ego speed; `boxes(t)` gives the grid. Returns the alert level and reason of every frame."""
  out = []
  for i in range(frames):
    et = feed(pathd, carState=speed(v), modelV2=msgs.get('model', STRAIGHT), drivingModelData=commanded(msgs.get('curvature', 0.0)),
              gridObjects=grid(*boxes(i * DT), layer=layer))
    out.append((et.trajectoryAlertLevel, et.trajectorySafetyReason))
    clock[0] += DT
  return out


def levels(out):
  return {level for level, _ in out}


def test_the_gate_uses_the_braking_that_critical_commands():
  assert BRAKE_MS2 == -NORMAL_BRAKE_LIMIT_MS2


def test_clear_grid_for_several_hundred_frames(pathd, clock):  # noqa: F811
  assert levels(drive(pathd, clock, lambda t: [], frames=600)) == {'none'}


@pytest.mark.parametrize('layer', ['occupancy', 'cost'])                 # stereo cells and radar footprints
@pytest.mark.parametrize('gap', [8.0, 20.0, 40.0, 53.0, 60.0])
def test_a_lead_at_our_speed_never_brakes(pathd, clock, gap, layer):  # noqa: F811
  out = drive(pathd, clock, lambda t: [(gap, 0.0, 4.5, 1.8)], frames=300, layer=layer)
  assert levels(out) == {'none'}, out


def test_a_lead_pulling_away_never_brakes(pathd, clock):  # noqa: F811
  assert levels(drive(pathd, clock, lambda t: [(10.0 + 3.0 * t, 0.0, 4.5, 1.8)], frames=300)) == {'none'}


def test_a_lead_between_guard_rails_or_beside_a_truck_at_our_speed_never_brakes(pathd, clock):  # noqa: F811
  rails = [(-20.0, 4.0, 75.0, 0.5), (-20.0, -4.0, 75.0, 0.5)]
  assert levels(drive(pathd, clock, lambda t: [(20.0, 0.0, 4.5, 1.8), *rails], frames=200)) == {'none'}
  truck = (-4.0, 3.5, 8.0, 8.0)                                           # gridd's square footprint of a truck beside us covers our lane
  assert levels(drive(pathd, clock, lambda t: [truck, (30.0, 0.0, 4.5, 1.8)], frames=200)) == {'none'}


def test_a_slower_lead_brakes_when_it_has_to_and_not_before(pathd, clock):  # noqa: F811
  out = drive(pathd, clock, lambda t: [(50.0 - 8.0 * t, 0.0, 4.5, 1.8)], frames=100)
  first = next(i for i, (level, _) in enumerate(out) if level == 'critical')
  gap = 50.0 - 8.0 * first * DT
  need = 8.0 ** 2 / (2 * BRAKE_MS2)
  assert need + FRONT_M < gap < need + FRONT_M + 8.0 * 1.5 + 1.0, out[first]


@pytest.mark.parametrize('v', [3.0, 6.0, 9.0, 12.0])
@pytest.mark.parametrize('v_obj', [0.0, 2.0])
def test_critical_comes_in_time_to_stop_at_the_normal_brake_limit(pathd, clock, v, v_obj):  # noqa: F811
  """Closed loop: the car brakes only on 'critical', after the actuator delay and brake ramp."""
  gap, v_ego, hist = 55.0, v, []
  for _ in range(1400):
    et = feed(pathd, carState=speed(v_ego), modelV2=STRAIGHT, drivingModelData=commanded(0.0), gridObjects=grid((gap, 0.0, 4.5, 1.8)))
    hist.append(et.trajectoryAlertLevel == 'critical')
    delayed = hist[-1 - int((ACTUATOR_S + RAMP_S) / DT)] if len(hist) > int((ACTUATOR_S + RAMP_S) / DT) else False
    v_ego = max(v_ego - BRAKE_MS2 * DT * delayed, 0.0)
    gap += (v_obj - v_ego) * DT
    clock[0] += DT
    assert gap > FRONT_M, (gap, v_ego)
    if v_ego <= v_obj:
      break
  assert v_ego <= max(v_obj + 0.5, 0.5) and any(hist)


def test_a_stopped_object_first_seen_too_close_brakes_within_the_measuring_time(pathd, clock):  # noqa: F811
  out = drive(pathd, clock, lambda t: [(45.0 - 20.0 * t, 0.0, 4.5, 1.8)], frames=40)
  first = next(i for i, (level, _) in enumerate(out) if level == 'critical')
  assert first * DT <= 0.75
  assert all(level == 'critical' for level, _ in out[first:first + 20])


def test_a_wall_across_the_path_and_an_unmeasurable_speed_count_as_stationary(pathd, clock):  # noqa: F811
  # a rail that runs into our path fills the grid: its cluster keeps our speed, but it is no vehicle
  rail = [(-20.0, 2.5, 50.0, 0.5), (29.5, 0.0, 1.0, 5.5)]
  out = drive(pathd, clock, lambda t: rail, frames=40)
  assert out[-1][0] == 'critical' and 'unknown speed' in out[-1][1]
  first = next(i for i, (level, _) in enumerate(out) if level == 'critical')
  assert first * DT <= 1.05


def test_a_crossing_object_brakes_while_it_is_on_the_path(pathd, clock):  # noqa: F811
  # walks from the left at 1.5 m/s, no forward speed; we do 10 m/s
  out = drive(pathd, clock, lambda t: [(40.0 - 10.0 * t, 4.0 - 1.5 * t, 1.0, 1.0)], frames=70, v=10.0)
  on_path = [abs(4.0 - 1.5 * i * DT) < 0.9 for i in range(70)]
  assert all(level == 'none' for (level, _), on in zip(out[:25], on_path, strict=False) if not on)
  assert any(level == 'critical' for (level, _), on in zip(out, on_path, strict=True) if on)
  # the same walker already past us on the other side
  assert levels(drive(pathd, clock, lambda t: [(25.0 - 10.0 * t, -3.0 - 1.5 * t, 1.0, 1.0)], frames=45, v=10.0)) == {'none'}


@pytest.mark.parametrize('v_rel, expect', [(0.0, False), (2.0, False), (-9.0, True)])
def test_a_cut_in_brakes_only_when_it_is_slower(pathd, clock, v_rel, expect):  # noqa: F811
  def car(t):
    return [(30.0 + v_rel * t, max(3.6 - 1.2 * t, 0.0), 4.5, 1.8)]
  out = drive(pathd, clock, car, frames=60)
  assert ('critical' in levels(out)) == expect, out


def test_a_guard_rail_outside_a_curve_is_not_on_the_path(pathd, clock):  # noqa: F811
  """Curve entry: the wheel is still straight, the plan follows the road, the rail crosses the straight extension."""
  def curve(x):
    return 0.004 if x > 15.0 else 0.0                                     # right-hand bend

  def rail(t):
    return [(d, 3.0 - 0.5 * curve(d) * d * d, 1.0, 0.5) for d in np.arange(0.0, 55.0, 1.0)]
  out = drive(pathd, clock, rail, frames=60, v=15.0, model=road(1.8, curve))
  assert levels(out) == {'none'}, out[-1]


def test_empty_and_nan_grids_are_no_evidence(pathd, clock):  # noqa: F811
  def broken(field, value):
    def fill(g):
      grid((20.0, 0.0, 4.5, 1.8))(g)
      if field in ('scale', 'offset'):
        setattr(g.layers[0], field, value)
      else:
        setattr(g, field, value)
    return fill
  nan = float('nan')
  cases = [lambda g: None, broken('scale', nan), broken('offset', nan), broken('resolution', nan), broken('resolution', -0.5),
           broken('originX', nan), broken('originY', nan), broken('width', 0), broken('height', 5000)]
  for fill in cases:
    for _ in range(3):
      et = feed(pathd, carState=speed(20.0), modelV2=STRAIGHT, drivingModelData=commanded(0.0), gridObjects=fill)
      clock[0] += DT
      assert et.trajectoryAlertLevel == 'none'
      assert np.isfinite(et.y).all() and np.isfinite(et.v).all()


def test_every_cell_of_the_path_is_checked():
  """The model's 33 points are up to 6 m apart inside the grid; an obstacle one cell deep must not fit between them."""
  from exopilot.selfdrive.pathd.avoidance import OccupancyGridView
  from exopilot.selfdrive.pathd.grid_hazard import UNKNOWN_HOLD_S, GridHazard
  from openpilot.selfdrive.modeld.constants import ModelConstants
  xs = np.array(ModelConstants.X_IDXS)
  for near in np.arange(1.0, 55.0, BEV_GRID.resolution):
    m = messaging.new_message('gridObjects')
    grid((near, 0.0, BEV_GRID.resolution, 1.8))(m.gridObjects)
    view, hazard = OccupancyGridView.from_message(m.gridObjects), GridHazard()
    assert hazard.check(view, xs, 0.0 * xs, 0.9, 20.0, 0.0) is None                     # its speed is unknown yet
    assert f'x={near:.1f}' in hazard.check(view, xs, 0.0 * xs, 0.9, 20.0, UNKNOWN_HOLD_S)

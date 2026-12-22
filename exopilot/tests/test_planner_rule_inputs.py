"""The longitudinal planner's boundary with pathd: a dead pathd stops acting, and the rule channel cannot undo a stop."""
from dataclasses import replace

import numpy as np
import pytest

from cereal import messaging
from exopilot.selfdrive.controls.lib.policy_arbiter import Mode
from exopilot.selfdrive.controls.lib.rule_channel import apply_accel
from exopilot.tests.test_eop10_closed_loop import _make_cp, _make_sm
from openpilot.selfdrive.controls.lib import longitudinal_planner
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner


def test_a_dead_pathd_releases_its_long_horizon_speed_cap():
  planner = LongitudinalPlanner(_make_cp(), init_v=20.0)
  sm = _make_sm(20.0)
  et = messaging.new_message('enhancedTrajectory').enhancedTrajectory
  et.lhlcActive, et.lhlcSpeeds, et.lhlcConfidences = True, [10.0] * 21, [0.9] * 21
  sm['enhancedTrajectory'] = et
  sm.valid['enhancedTrajectory'] = True
  planner.update(sm)
  assert planner.lhlc_v_target == pytest.approx(10.0)
  sm.alive['enhancedTrajectory'] = False
  planner.update(sm)
  assert planner.lhlc_v_target is None and not planner.lhlc_active


def _sm_with_rule(v_ego, rule_accel, force_decel=False):
  sm = _make_sm(v_ego)
  sm['controlsState'].forceDecel = force_decel
  pa = messaging.new_message('pathAdjust').pathAdjust
  pa.dppMode, pa.ruleValid, pa.ruleAccel = int(Mode.PRIMARY_LONG), True, rule_accel
  sm['pathAdjust'] = pa
  sm.valid['pathAdjust'] = sm.alive['pathAdjust'] = True
  return sm


@pytest.mark.parametrize('cause', ['driver monitoring', 'red light'])
def test_primary_long_cannot_cancel_a_deceleration_the_rule_channel_does_not_know_about(cause, monkeypatch):
  """The rule channel sees objects and lanes only: not driver inattention, not a red light."""
  planner = LongitudinalPlanner(_make_cp(), init_v=20.0)
  if cause == 'red light':
    update = planner.map_speed.update
    monkeypatch.setattr(planner.map_speed, 'update', lambda *a, **k: replace(update(*a, **k), tlsc_distance=45.0))
  policy = []

  def record(consumer, sm, accel, dt):
    policy.append(accel)
    return apply_accel(consumer, sm, accel, dt)

  monkeypatch.setattr(longitudinal_planner, 'apply_accel', record)
  released = []
  for _ in range(60):
    planner.update(_sm_with_rule(20.0, 0.4, force_decel=cause == 'driver monitoring'))
    released.append(planner.output_a_target - np.clip(policy[-1], *planner.prev_accel_clip))      # the clip the planner applied
  assert policy[-1] < -0.5
  assert max(released) <= 1e-6

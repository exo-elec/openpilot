"""The longitudinal planner's boundary with pathd: a dead pathd stops acting, and the rule channel cannot undo a stop."""
import pytest

from cereal import messaging
from exopilot.tests.test_eop10_closed_loop import _make_cp, _make_sm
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

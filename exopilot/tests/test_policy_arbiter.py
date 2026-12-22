import pytest

from exopilot.selfdrive.controls.lib.policy_arbiter import DISAGREE_TIME_S, MAX_JERK, Mode, PolicyArbiter
from exopilot.selfdrive.controls.lib.rule_planner import A_BRAKE_LIMIT, RuleCmd


def cmd(curv=0.0, accel=0.0, valid=True):
  return RuleCmd(valid, curv, accel, 25.0, 0.0, None, None, 'x')


def run(mode, rule, pc=0.0, pa=0.0, n=1, fresh=True, drv=False, dt=0.05, arb=None):
  arb = arb or PolicyArbiter()
  b = None
  for _ in range(n):
    b = arb.update(mode, pc, pa, rule, fresh, drv, dt)
  return b, arb


def test_off_and_shadow_never_change_the_policy_but_measure_disagreement():
  for m in (Mode.OFF, Mode.SHADOW):
    b, _ = run(m, cmd(0.01, -3.0), pc=0.0, pa=0.5)
    assert b.curvature == 0.0 and b.accel == 0.5 and b.source == 'policy'
  b, _ = run(Mode.SHADOW, cmd(0.01, -3.0), pc=0.002, pa=0.5)
  assert abs(b.d_curv - 0.008) < 1e-9 and abs(b.d_accel + 3.5) < 1e-9


def test_supervise_only_brakes_more():
  b, _ = run(Mode.SUPERVISE, cmd(0.02, -2.0), pc=0.001, pa=0.3)
  assert b.accel == -2.0 and b.curvature == 0.001 and b.source == 'min'
  b, _ = run(Mode.SUPERVISE, cmd(0.02, 1.0), pc=0.001, pa=0.3)
  assert b.accel == 0.3 and b.source == 'policy'
  b, _ = run(Mode.SUPERVISE, cmd(0.0, -9.0), pa=0.0)
  assert b.accel == A_BRAKE_LIMIT


def test_primary_long_adds_a_slewed_correction_and_leaves_curvature_alone():
  b, arb = run(Mode.PRIMARY_LONG, cmd(0.0, -2.0), pc=0.003, pa=0.0)
  assert b.curvature == 0.003 and abs(b.accel + 6.0 * 0.05) < 1e-9 and b.source == 'rule'      # more braking: fast slew
  b, _ = run(Mode.PRIMARY_LONG, cmd(0.0, -2.0), pc=0.003, pa=0.0, n=60, arb=arb)
  assert b.accel <= -1.9
  # the policy's own dynamics pass through: when the policy accel moves, the output moves with it plus the correction
  b2, _ = run(Mode.PRIMARY_LONG, cmd(0.0, -2.0), pc=0.003, pa=0.5, n=1, arb=arb)
  assert b2.accel > b.accel and b2.accel < 0.5


def test_primary_lat_adds_a_slewed_correction_and_leaves_accel_alone():
  b, arb = run(Mode.PRIMARY_LAT, cmd(0.01, 0.0), pc=0.0, pa=0.4)
  assert b.accel == 0.4 and abs(b.curvature - 0.004 * 0.05) < 1e-9
  b, _ = run(Mode.PRIMARY_LAT, cmd(0.003, 0.0), pc=0.0, pa=0.4, n=100, arb=arb)
  assert abs(b.curvature - 0.003) < 1e-6
  b, _ = run(Mode.PRIMARY_LAT, cmd(0.003, 0.0), pc=0.005, pa=0.4, n=100, arb=arb)     # policy moved a little: output still converges to the rule
  assert abs(b.curvature - 0.003) < 1e-6


@pytest.mark.parametrize('mode', [Mode.SUPERVISE, Mode.PRIMARY_LONG, Mode.PRIMARY_BOTH])
def test_added_braking_is_let_go_at_max_jerk_on_a_fault_and_at_once_for_the_driver(mode):
  nan = cmd(0.0, float('nan'))
  for fault in ({'rule': cmd(0.0, -3.0), 'fresh': False}, {'rule': cmd(0.0, -3.0, valid=False)}, {'rule': None}, {'rule': nan},
                {'mode': Mode.SHADOW, 'rule': nan}):
    b, arb = run(mode, cmd(0.0, -3.0), n=60)
    out = [b.accel]
    assert out[0] == pytest.approx(-3.0, abs=0.01)
    for _ in range(30):
      out.append(run(**{'mode': mode, **fault}, arb=arb)[0].accel)
    steps = [b - a for a, b in zip(out, out[1:], strict=False)]
    assert max(steps) <= MAX_JERK * 0.05 + 1e-9 and min(steps) >= 0.0 and out[-1] == 0.0
    b, arb = run(mode, cmd(0.0, -3.0), n=60)
    run(**{'mode': mode, **fault}, arb=arb)
    assert run(**{'mode': mode, **fault}, drv=True, arb=arb)[0].accel == 0.0


def test_the_policy_braking_harder_during_the_release_is_not_added_to_it():
  _, arb = run(Mode.SUPERVISE, cmd(0.0, -3.0), n=5)
  assert run(Mode.SUPERVISE, None, pa=-2.0, arb=arb)[0].accel == pytest.approx(-3.0 + MAX_JERK * 0.05)
  assert run(Mode.SUPERVISE, None, pa=-3.5, arb=arb)[0].accel == -3.5


def test_fallbacks_driver_stale_invalid_and_bad_mode():
  assert run(Mode.PRIMARY_BOTH, cmd(0.01, -2.0), drv=True)[0].fallback == 'driver'
  assert run(Mode.PRIMARY_BOTH, cmd(0.01, -2.0), fresh=False)[0].fallback == 'rule invalid or stale'
  assert run(Mode.PRIMARY_BOTH, cmd(valid=False))[0].fallback == 'rule invalid or stale'
  assert run(Mode.PRIMARY_BOTH, None)[0].source == 'policy'
  assert run(99, cmd(0.01, -2.0), pa=0.1)[0].accel == 0.1          # unknown mode -> OFF


def test_sustained_disagreement_hands_back_to_the_policy_keeping_the_safer_accel():
  arb = PolicyArbiter()
  n = int(DISAGREE_TIME_S / 0.05) + 2
  b, arb = run(Mode.PRIMARY_BOTH, cmd(0.02, -3.0), pc=0.0, pa=0.5, n=n, arb=arb)
  assert b.fallback == 'disagree' and b.accel == -3.0 and abs(b.curvature) <= 0.004      # more conservative accel wins; the curvature correction decays
  b, arb = run(Mode.PRIMARY_BOTH, cmd(0.02, -3.0), pc=0.0, pa=0.5, n=100, arb=arb)
  assert b.curvature == 0.0
  b, _ = run(Mode.PRIMARY_BOTH, cmd(0.02, 3.0), pc=0.0, pa=0.5, n=1, arb=arb)
  assert b.fallback == 'disagree' and b.accel == 0.5                               # rule would accelerate: policy accel kept


def test_braking_more_than_the_policy_is_never_a_disagreement_but_accelerating_more_is():
  arb = PolicyArbiter()
  b, arb = run(Mode.PRIMARY_LONG, cmd(0.0, -4.0), pc=0.0, pa=0.5, n=100, arb=arb)       # rule brakes hard for 5 s
  assert b.fallback is None and b.source == 'rule' and b.accel < 0.0
  arb = PolicyArbiter()
  b, arb = run(Mode.PRIMARY_LONG, cmd(0.0, 3.0), pc=0.0, pa=0.0, n=30, arb=arb)         # rule wants +3 m/s^2 over the policy
  assert b.fallback == 'disagree'

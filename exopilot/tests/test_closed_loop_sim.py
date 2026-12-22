"""Kinematic closed-loop simulation (exopilot/tools/closed_loop_sim.py): toy plant, production rule channel and message path.

The xfail(strict) tests are reproducers of production faults the simulation found. When production is fixed they turn into
failures ("XPASS(strict)"): remove the marker then.
"""
import math
import re
from pathlib import Path

import pytest

pytest.importorskip('msgq.ipc_pyx', reason='needs msgq (scons msgq_repo)')

from exopilot.selfdrive.controls.lib import rule_channel
from exopilot.selfdrive.controls.lib.policy_arbiter import Mode
from exopilot.selfdrive.controls.lib.rule_planner import RuleCmd
from exopilot.tools import sim_scenarios
from exopilot.tools.closed_loop_sim import CEILINGS, LIMITS, STEER_DELAY_S, Fault, Road, World, scenarios, simulate, sim_submaster, stand_in_policy, violations

BOTH, SUPERVISE = CEILINGS['primary_both'], CEILINGS['supervise']


def curvature_before_2707bd6c(self, mode, policy_curv, rule_valid, rule_curv, fresh, driver_override, dt):
  """RuleChannelConsumer.curvature as it was until 2026-12-20: it mixed a right-positive and a left-positive curvature."""
  if mode not in (Mode.PRIMARY_LAT, Mode.PRIMARY_BOTH) or not math.isfinite(rule_curv):
    self.lat.reset()
    return policy_curv, 'policy'
  b = self.lat.update(mode, policy_curv, 0.0, RuleCmd(bool(rule_valid), rule_curv, 0.0, 0.0, 0.0, None, None, 'msg'), fresh, driver_override, dt)
  return b.curvature, b.source


# --- the plant itself

def test_plant_turns_right_on_positive_openpilot_curvature_and_the_policy_holds_the_lane():
  w = World(scenarios()['adjacent_car_steady'])
  for k in range(100):
    w.step(0.002, 0.0, k * 0.01)
  assert w.e < -0.3 and STEER_DELAY_S > 0.0                      # d is left positive: a right turn is negative
  for kappa in (0.0025, -0.0025):
    r = simulate(scenarios(1, kappa)['adjacent_car_steady'], 0)
    assert r['max_offset'] < 0.05 and abs(r['lat_accel'] - 25.0 ** 2 * 0.0025) < 0.1


def test_submaster_uses_production_freshness():
  from cereal import messaging
  sm = sim_submaster(['pathAdjust'])
  sm.update_msgs(100.0, [messaging.new_message('pathAdjust', valid=True).as_reader()])
  assert sm.alive['pathAdjust'] and sm.valid['pathAdjust']
  sm.update_msgs(100.49, [])
  assert sm.alive['pathAdjust']                                  # 20 Hz service: alive for 10 periods
  sm.update_msgs(100.51, [])
  assert not sm.alive['pathAdjust']


# --- the reason this simulation exists

@pytest.mark.parametrize('side', (1, -1))
def test_wrong_curvature_sign_fails_the_scenario(side, monkeypatch):
  sc = scenarios(side)['truck_alongside']
  good = simulate(sc, BOTH)
  assert not violations(good) and good['final_offset'] * side < -0.2          # away from the truck
  monkeypatch.setattr(rule_channel.RuleChannelConsumer, 'curvature', curvature_before_2707bd6c)
  bad = simulate(sc, BOTH)
  assert bad['min_side'] < good['min_side'] - 0.2 and 'lane_departure' in violations(bad), bad


def test_the_older_offset_driven_mode_cannot_see_the_wrong_sign(monkeypatch):
  make = sim_scenarios.scenarios()['truck_alongside_right']
  before = sim_scenarios.run(make(), controller='dpp')
  assert sim_scenarios.run(make(), controller='bicycle')['final_offset'] > 0.2
  monkeypatch.setattr(rule_channel.RuleChannelConsumer, 'curvature', curvature_before_2707bd6c)
  assert sim_scenarios.run(make(), controller='dpp') == before
  assert sim_scenarios.run(make(), controller='bicycle')['final_offset'] < 0.0


# --- traffic

@pytest.mark.parametrize('kappa', (0.0, 0.0025))
@pytest.mark.parametrize('side', (1, -1))
def test_cut_in_gets_more_time_than_the_stand_in_policy(side, kappa):
  sc = scenarios(side, kappa)['cut_in']
  base = simulate(sc, 0)
  for ceiling in (SUPERVISE, BOTH):
    r = simulate(sc, ceiling)
    assert r['min_ttc'] > base['min_ttc'] + 1.0 and r['min_gap'] > base['min_gap'] + 3.0 and not violations(r)


@pytest.mark.parametrize('side', (1, -1))
def test_neighbours_on_a_curve_cause_no_braking_and_no_lane_departure(side):
  assert simulate(scenarios(side, 0.0025)['adjacent_car_steady'], BOTH)['min_speed'] > 24.9
  r = simulate(scenarios(side, 0.0025)['motorcycle_filtering'], BOTH)
  assert not violations(r) and r['min_side'] > 0.64


def test_longitudinal_answers_are_mirror_symmetric():
  sc = scenarios(1, 0.0025)['cut_in']
  a, b = simulate(sc, BOTH), simulate(sc.mirrored(), BOTH)
  assert a.pop('modes') == b.pop('modes') and a == pytest.approx(b, abs=0.011)


# --- faults: the rule channel must let go, and letting go must leave a safe car

@pytest.mark.parametrize('kind', ('pathd_stop', 'pathd_invalid', 'pathd_nan', 'objects_stop', 'model_nan'))
def test_lateral_release_after_a_fault_stays_inside_the_limits(kind):
  for side in (1, -1):
    r = simulate(scenarios(side)['truck_alongside'], BOTH, (Fault(kind, 3.0),))
    assert not violations(r) and abs(r['final_offset']) < 0.05 and r['fault_curv_step'] < 0.001, r


@pytest.mark.parametrize('kind,value', (('objects_dropout', 0.3), ('objects_latency', 0.3)))
def test_cut_in_with_poor_perception_is_still_better_than_the_policy(kind, value):
  sc = scenarios()['cut_in']
  r = simulate(sc, BOTH, (Fault(kind, 0.0, value=value),))
  assert r['min_ttc'] > simulate(sc, 0)['min_ttc'] and not violations(r)


# --- production faults found by the simulation

@pytest.mark.xfail(strict=True, reason='policy_arbiter.PolicyArbiter.policy(): the braking correction is dropped in one frame on a fault or driver input')
@pytest.mark.parametrize('kind', ('pathd_stop', 'pathd_invalid', 'pathd_nan', 'objects_stop', 'driver_steer'))
def test_braking_is_not_released_in_one_step_mid_cut_in(kind):
  r = simulate(scenarios()['cut_in'], SUPERVISE, (Fault(kind, 2.0, 3.0),))
  assert r['fault_accel_step'] <= LIMITS['accel_step']


@pytest.mark.xfail(strict=True, reason='pathd.PathD.step: a stale gridObjects reads as free room, so the car nudges toward an obstacle it had measured')
def test_a_stale_grid_does_not_open_the_side_it_had_closed():
  sc = scenarios()['bike_and_barrier']
  assert simulate(sc, BOTH)['min_barrier'] >= LIMITS['min_barrier']
  assert simulate(sc, BOTH, (Fault('grid_stop', 3.0),))['min_barrier'] >= LIMITS['min_barrier']


@pytest.mark.xfail(strict=True, reason='pathd does not read side radar health: a silent side is treated as empty (radar_zones treats it as unknown)')
def test_no_nudge_toward_a_side_whose_radar_is_silent():
  sc = scenarios()['between_bike_and_truck']
  base = simulate(sc, 0)
  # the clearance to both neighbours must not get worse than doing nothing
  assert simulate(sc, BOTH, (Fault('side_radar_silent', 0.0, value=-1.0),))['min_side'] >= base['min_side'] - 0.05


@pytest.mark.xfail(strict=True, reason='object_sources.GriddSource: NaN objects are dropped and the message still counts as fresh: an empty road')
def test_nan_objects_are_unhealthy_perception_not_an_empty_road():
  trace: list = []
  simulate(scenarios()['cut_in'], SUPERVISE, (Fault('objects_nan', 2.0),), trace=trace)
  assert {x['case'] for x in trace if 2.1 < x['t'] < 2.5} == {'degraded'}


@pytest.mark.xfail(strict=True, reason='path_selector.PathSelector.update: the offset grid starts at -room_right, so left and right nudges round differently')
def test_nudges_are_mirror_symmetric():
  sc = scenarios(1)['truck_alongside']
  assert simulate(sc, BOTH)['max_offset'] == pytest.approx(simulate(sc.mirrored(), BOTH)['max_offset'], abs=0.011)


@pytest.mark.xfail(strict=True, reason='dpp.classify has no closing-speed case: a hard-braking lead stays in SHADOW until the headway is under 1.2 s')
def test_hard_braking_lead_gets_the_rule_channels_earlier_braking():
  r = simulate(scenarios()['lead_brakes_6'], SUPERVISE)
  assert r['overlap_s'] == 0.0


@pytest.mark.xfail(strict=True, reason='controlsd.py: RED curvature_nudge() is left positive but is added to the right-positive desired curvature')
@pytest.mark.parametrize('side', (1, -1))
def test_road_edge_nudge_moves_away_from_the_edge(side):
  """RED's output through controlsd's own line (read from the source, so the test follows a fix on either side)."""
  from cereal import messaging
  from exopilot.selfdrive.controls.lib.red import RED, curvature_nudge
  source = (Path(__file__).resolve().parents[2] / 'selfdrive/controls/controlsd.py').read_text()
  op, minus = re.search(r'new_desired_curvature ([+-])= (-?)curvature_nudge\(red_output\)', source).groups()
  sign = (1.0 if op == '+' else -1.0) * (-1.0 if minus else 1.0)
  m = messaging.new_message('modelV2').modelV2
  xs = [float(i * 5) for i in range(33)]
  for edge, y in zip(m.init('roadEdges', 2), (-0.8, 6.0) if side > 0 else (-6.0, 0.8), strict=True):      # modelV2: y right
    edge.x, edge.y = xs, [y] * 33
  m.roadEdgeStds = [0.1, 0.1]
  red = RED(lambda key: True, clock=lambda: 1.0)
  w = World(scenarios(1)['adjacent_car_steady'])
  for k in range(200):
    nudge = curvature_nudge(red.update(m, (0.0, 0.0), w.v, [(x, 0.0) for x in xs], True))
    w.step(stand_in_policy(w, 25.0)[0] + sign * nudge, 0.0, k * 0.01)
  assert w.e * side < -0.005                                     # the edge is on `side`; d is left positive


# --- seeded sweep (python3 -m exopilot.tools.closed_loop_sim --sweep N for the wide one)

def test_seeded_sweep_the_rule_channel_adds_no_overlaps_and_no_false_braking():
  from exopilot.tools.closed_loop_sim import sweep
  r = sweep(9, seed=3)
  for name in ('supervise', 'primary_both'):
    assert r[name]['overlap_runs'] <= r['policy']['overlap_runs'] and r[name]['neighbour_slowdowns'] == 0
  assert r == sweep(9, seed=3) and Road().kappa == 0.0

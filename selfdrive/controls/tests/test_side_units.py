"""Side units: one side = side camera + front radar + rear radar (selfdrive/controls/lib/side_units.py)."""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.controls.lib.radar_zones import RadarZoneMonitor, ZoneAlertLevel
from openpilot.selfdrive.controls.lib.side_units import (
  CORNER_UNIT, RADAR2D_SIDE_UNIT, Role, Side, SideHealth, SideUnits, parse_corner_pairs, read_installed_pairs)
from openpilot.selfdrive.controls.radar_corner_geometry import (
  corner_id_from_track_id, encode_corner_track_id, is_corner_track_id)

GATEWAY_LEFT = {'AA:AA:AA:AA:AA:01': [0, 2]}                      # one address serves front and rear: a CornerPilot gateway
ESP32_LEFT = {'AA:AA:AA:AA:AA:01': 0, 'AA:AA:AA:AA:AA:02': 2}     # two nodes, independent id spaces
BOTH_GATEWAYS = {'L': [0, 2], 'R': [1, 3]}


def _ret(radar2d_side: int, stale: bool):
  return SimpleNamespace(side=radar2d_side, stale=stale)


def _all_reporting():
  return [_ret(s, False) for s in range(4)]


# -- mapping ------------------------------------------------------------------------------------------------------

def _ble_central_corner_to_side() -> dict[int, int]:
  """Read ble_central.CORNER_TO_SIDE from its source: importing the module needs the compiled cereal stack,
  and a guard that is skipped on a dev PC is no guard."""
  path = Path(__file__).resolve().parents[3] / 'system' / 'bluetoothd' / 'ble_central.py'
  for node in ast.parse(path.read_text()).body:
    if isinstance(node, ast.Assign) and any(getattr(t, 'id', None) == 'CORNER_TO_SIDE' for t in node.targets):
      return ast.literal_eval(node.value)
  raise AssertionError('CORNER_TO_SIDE not found in ble_central.py')


def test_mapping_agrees_with_ble_central_corner_to_side():
  """ble_central.CORNER_TO_SIDE is the wire-corner -> radar2d-side table; this module must agree with it."""
  table = _ble_central_corner_to_side()
  assert set(table) == set(CORNER_UNIT)
  for corner, radar2d_side in table.items():
    assert RADAR2D_SIDE_UNIT[radar2d_side] == CORNER_UNIT[corner]


def test_each_side_has_one_front_and_one_rear():
  for side in Side:
    assert sorted(role for s, role in CORNER_UNIT.values() if s == side) == [Role.FRONT, Role.REAR]


# -- pair set -----------------------------------------------------------------------------------------------------

def test_parse_corner_pairs_accepts_int_and_list_and_survives_garbage():
  assert parse_corner_pairs('{"a": 0, "b": [1, 3]}') == {'a': frozenset({0}), 'b': frozenset({1, 3})}
  assert parse_corner_pairs(b'{"a": [2]}') == {'a': frozenset({2})}
  assert parse_corner_pairs({'a': 1}) == {'a': frozenset({1})}
  for bad in (None, '', 'not json', '[1, 2]', '{"a": 9}', '{"a": true}', '{"a": []}', '{"a": "x"}', b'\xff', 5):
    assert parse_corner_pairs(bad) == {}


def test_gateway_side_needs_both_radars_under_one_address():
  assert SideUnits(parse_corner_pairs(GATEWAY_LEFT)).is_gateway(Side.LEFT)
  assert not SideUnits(parse_corner_pairs(GATEWAY_LEFT)).is_gateway(Side.RIGHT)
  assert not SideUnits(parse_corner_pairs(ESP32_LEFT)).is_gateway(Side.LEFT)             # two addresses
  assert not SideUnits(parse_corner_pairs({'a': [0]})).is_gateway(Side.LEFT)              # one radar only
  assert not SideUnits(parse_corner_pairs({'a': [0, 1]})).is_gateway(Side.LEFT)           # front-left + front-right
  assert SideUnits(parse_corner_pairs(ESP32_LEFT)).installed_roles(Side.LEFT) == {Role.FRONT, Role.REAR}


# -- health: unknown is never clear -------------------------------------------------------------------------------

def test_nothing_installed_is_absent_not_failed():
  health = SideUnits().health([_ret(s, True) for s in range(4)], fresh=True)
  assert health == {Side.LEFT: SideHealth.ABSENT, Side.RIGHT: SideHealth.ABSENT}


def test_all_installed_radars_reporting_is_ok():
  health = SideUnits(parse_corner_pairs(BOTH_GATEWAYS)).health(_all_reporting(), fresh=True)
  assert health == {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.OK}


def test_one_stale_radar_makes_only_its_side_unknown():
  returns = _all_reporting()
  returns[1] = _ret(1, True)                      # radar2d side 1 = left rear
  health = SideUnits(parse_corner_pairs(BOTH_GATEWAYS)).health(returns, fresh=True)
  assert health == {Side.LEFT: SideHealth.UNKNOWN, Side.RIGHT: SideHealth.OK}


def test_missing_return_and_missing_message_are_unknown():
  units = SideUnits(parse_corner_pairs(BOTH_GATEWAYS))
  assert units.health(_all_reporting()[:3], fresh=True)[Side.RIGHT] == SideHealth.UNKNOWN     # right-rear entry absent
  assert set(units.health([], fresh=False).values()) == {SideHealth.UNKNOWN}                  # no radar2d at all


def test_only_installed_roles_are_judged():
  units = SideUnits(parse_corner_pairs({'a': [0]}))                                            # left front only
  returns = [_ret(0, False), _ret(1, True), _ret(2, True), _ret(3, True)]                      # the rest are not installed
  assert units.health(returns, fresh=True) == {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.ABSENT}


# -- track identity -----------------------------------------------------------------------------------------------

def test_gateway_side_keeps_one_key_between_front_and_rear():
  units = SideUnits(parse_corner_pairs(BOTH_GATEWAYS))
  front, rear = encode_corner_track_id(0, 7), encode_corner_track_id(2, 7)
  assert units.track_key(front) == units.track_key(rear)
  assert is_corner_track_id(units.track_key(front))
  assert units.track_key(front) != units.track_key(encode_corner_track_id(2, 8))             # different pair id
  assert units.track_key(front) != units.track_key(encode_corner_track_id(1, 7))             # other side's gateway
  assert units.track_key(encode_corner_track_id(1, 7)) == units.track_key(encode_corner_track_id(3, 7))


def test_independent_nodes_and_other_tracks_are_never_joined():
  units = SideUnits(parse_corner_pairs(ESP32_LEFT))
  front, rear = encode_corner_track_id(0, 7), encode_corner_track_id(2, 7)
  assert units.track_key(front) == front and units.track_key(rear) == rear and front != rear
  assert units.track_key(12345) == 12345                                                       # not a corner track
  assert corner_id_from_track_id(front) == 0                                                   # the corner byte is untouched


# -- radar_zones --------------------------------------------------------------------------------------------------

def _carstate():
  return SimpleNamespace(leftBlindspot=False, rightBlindspot=False, vEgo=0.0, gearShifter='drive')


def _obj(corner: int, node_id: int, d: float, y: float):
  return SimpleNamespace(trackId=encode_corner_track_id(corner, node_id), dRel=d, yRel=y, vRel=0.0, prob=0.9,
                         laneZone=2 if y > 0 else 3)


def _monitor(pairs, health):
  monitor = RadarZoneMonitor()
  monitor.set_side_units(SideUnits(parse_corner_pairs(pairs)), health)
  return monitor


def test_default_monitor_blocks_nothing():
  monitor = RadarZoneMonitor()
  monitor.update(None, _carstate(), None, None, 10.0)
  assert not monitor.lca_blocked_left and not monitor.lca_blocked_right
  assert not monitor.side_unknown_left and not monitor.side_unknown_right


def test_unknown_side_blocks_lane_change_toward_it_only():
  monitor = _monitor(BOTH_GATEWAYS, {Side.LEFT: SideHealth.UNKNOWN, Side.RIGHT: SideHealth.OK})
  monitor.update(None, _carstate(), None, None, 10.0)      # no objects at all: unknown must not read as clear
  assert monitor.lca_blocked_left and monitor.side_unknown_left
  assert not monitor.lca_blocked_right and not monitor.side_unknown_right


def test_ok_and_absent_sides_do_not_block():
  monitor = _monitor(BOTH_GATEWAYS, {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.ABSENT})
  monitor.update(None, _carstate(), None, None, 10.0)
  assert not monitor.lca_blocked_left and not monitor.lca_blocked_right


def test_side_recovers_when_the_radar_reports_again():
  monitor = _monitor(BOTH_GATEWAYS, {Side.LEFT: SideHealth.UNKNOWN, Side.RIGHT: SideHealth.OK})
  monitor.update(None, _carstate(), None, None, 10.0)
  assert monitor.lca_blocked_left
  monitor.set_side_units(monitor.side_units, {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.OK})
  monitor.update(None, _carstate(), None, None, 10.05)
  assert not monitor.lca_blocked_left


def _frame(monitor, t, *objs):
  monitor.update(SimpleNamespace(objects=list(objs)), _carstate(), None, None, t)
  return monitor.last_fused_objects


def test_handover_keeps_motion_history_and_does_not_invent_speed_from_the_pose_step():
  monitor = _monitor(GATEWAY_LEFT, {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.ABSENT})
  for i, d in enumerate((-5.0, -5.5, -6.0)):                              # front radar, closing at 10 m/s
    fused = _frame(monitor, 10.00 + 0.05 * i, _obj(0, 7, d, 3.0))[0]
  assert fused['motionSamples'] == 3
  held_vx = fused['vxRel']
  # Handover to the rear radar. Its position is 0.4 m off the front radar's (pose error): differencing would read 8 m/s extra.
  fused = _frame(monitor, 10.15, _obj(2, 7, -6.9, 3.0))[0]
  assert fused['motionSamples'] == 3 and fused['vxRel'] == held_vx        # history kept, estimate held, no spike
  # Next frame, still the rear radar: normal differencing resumes from the re-anchored position.
  fused = _frame(monitor, 10.20, _obj(2, 7, -7.4, 3.0))[0]
  assert fused['motionSamples'] == 4
  assert fused['vxRel'] == pytest.approx(0.35 * (-0.5 / 0.05) + 0.65 * held_vx)


def test_independent_nodes_do_not_share_motion_history():
  monitor = _monitor(ESP32_LEFT, {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.ABSENT})
  monitor.update(SimpleNamespace(objects=[_obj(0, 7, -5.0, 3.0)]), _carstate(), None, None, 10.00)
  monitor.update(SimpleNamespace(objects=[_obj(2, 7, -5.5, 3.0)]), _carstate(), None, None, 10.05)   # same node id, other node
  fused = monitor.last_fused_objects[0]
  assert fused['motionSamples'] == 1 and fused['vxRel'] == 0.0


def test_both_radars_seeing_one_object_do_not_reset_its_velocity():
  monitor = _monitor(GATEWAY_LEFT, {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.ABSENT})
  both = lambda d: SimpleNamespace(objects=[_obj(0, 7, d, 3.0), _obj(2, 7, d - 0.02, 3.0)])           # noqa: E731
  monitor.update(both(-5.0), _carstate(), None, None, 10.00)
  monitor.update(both(-5.5), _carstate(), None, None, 10.05)
  assert [o['motionSamples'] for o in monitor.last_fused_objects] == [2, 2]
  assert monitor.last_fused_objects[0]['vxRel'] == pytest.approx(0.35 * (-0.5 / 0.05))
  assert monitor.last_fused_objects[1]['vxRel'] == monitor.last_fused_objects[0]['vxRel']
  monitor.update(both(-6.0), _carstate(), None, None, 10.10)
  assert [o['motionSamples'] for o in monitor.last_fused_objects] == [3, 3]                         # kept accumulating


def test_near_front_still_reads_the_front_corners_with_side_units_installed():
  """Side units must not change which corner an observation belongs to: NEAR_FRONT counts front corners 0 and 1 only."""
  two_front = SimpleNamespace(objects=[_obj(0, 7, 2.0, 0.5), _obj(1, 7, 2.0, -0.5)])
  rear_only = SimpleNamespace(objects=[_obj(2, 7, 2.0, 0.5)])
  for pairs in ({}, BOTH_GATEWAYS):
    monitor = _monitor(pairs, {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.OK})
    monitor.update(two_front, _carstate(), None, None, 10.0)
    assert monitor.near_front_state.detected
    assert monitor.near_front_state.alert_level == ZoneAlertLevel.WARNING             # two independent front corners
    monitor = _monitor(pairs, {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.OK})
    monitor.update(rear_only, _carstate(), None, None, 10.0)
    assert not monitor.near_front_state.detected                                       # a rear radar is not a bumper sensor


# -- controlsd glue -----------------------------------------------------------------------------------------------

class _FakeSubMaster:
  def __init__(self, alive, valid, returns):
    self.alive, self.valid = {'radar2d': alive}, {'radar2d': valid}
    self._msg = {'radar2d': SimpleNamespace(returns=returns)}

  def __getitem__(self, key):
    return self._msg[key]


def test_health_from_submaster_covers_alive_valid_and_missing_message():
  units = SideUnits(parse_corner_pairs(BOTH_GATEWAYS))
  ok = {Side.LEFT: SideHealth.OK, Side.RIGHT: SideHealth.OK}
  unknown = {Side.LEFT: SideHealth.UNKNOWN, Side.RIGHT: SideHealth.UNKNOWN}
  assert units.health_from_submaster(_FakeSubMaster(True, True, _all_reporting())) == ok
  assert units.health_from_submaster(_FakeSubMaster(False, True, _all_reporting())) == unknown     # radar4d not publishing
  assert units.health_from_submaster(_FakeSubMaster(True, False, _all_reporting())) == unknown     # published, marked invalid
  empty = SideUnits()
  assert set(empty.health_from_submaster(_FakeSubMaster(False, False, [])).values()) == {SideHealth.ABSENT}


# -- the BLE radar feature switch ---------------------------------------------------------------------------------

class _Params:
  def __init__(self, enabled, pairs, fail=False):
    self.enabled, self.pairs, self.fail = enabled, pairs, fail

  def get_bool(self, key):
    assert key == 'BluetoothRadarEnabled'
    return self.enabled

  def get(self, key):
    assert key == 'BLECornerPairs'
    if self.fail:
      raise OSError('unavailable')
    return self.pairs


def test_pair_set_only_counts_while_the_ble_radar_feature_is_on():
  pairs = '{"L": [0, 2], "R": [1, 3]}'
  assert read_installed_pairs(_Params(True, pairs)) == pairs
  assert read_installed_pairs(_Params(False, pairs)) is None        # persistent pair set, feature switched off
  assert read_installed_pairs(None) is None


def test_feature_off_means_no_side_is_unknown_and_nothing_is_blocked():
  units = SideUnits(parse_corner_pairs(read_installed_pairs(_Params(False, '{"L": [0, 2], "R": [1, 3]}'))))
  assert set(units.health([], fresh=False).values()) == {SideHealth.ABSENT}
  monitor = RadarZoneMonitor()
  monitor.set_side_units(units, units.health([], fresh=False))
  monitor.update(None, _carstate(), None, None, 10.0)
  assert not monitor.lca_blocked_left and not monitor.lca_blocked_right


def test_lca_forward_and_rear_vrel_sign_convention():
  """openpilot vRel < 0 means closing both behind (dRel < 0) and ahead (dRel > 0)."""
  def _lca_obj(corner: int, d: float, y: float, v: float):
    return SimpleNamespace(trackId=encode_corner_track_id(corner, 3), dRel=d, yRel=y, vRel=v, prob=0.8,
                           laneZone=2 if y > 0 else 3)

  # 1. Rear fast closing at 45 m (130 km/h highway overtaking): TTC = 45/12 = 3.75 s < 5 s -> BLOCK
  m = RadarZoneMonitor()
  m.update(SimpleNamespace(objects=[_lca_obj(2, -45.0, 3.5, -12.0)]), _carstate(), None, None, 10.0)
  assert m.lca_blocked_left and not m.lca_blocked_right

  # 2. Rear receding at 30 m (falling behind): TTC = inf -> CLEAR
  m = RadarZoneMonitor()
  m.update(SimpleNamespace(objects=[_lca_obj(2, -30.0, 3.5, +5.0)]), _carstate(), None, None, 10.0)
  assert not m.lca_blocked_left

  # 3. Forward slower/stopped car ahead at +22 m, closing at -8 m/s: TTC = 2.75 s < 5 s -> BLOCK
  m = RadarZoneMonitor()
  m.update(SimpleNamespace(objects=[_lca_obj(0, +22.0, 3.5, -8.0)]), _carstate(), None, None, 10.0)
  assert m.lca_blocked_left

  # 4. Forward car that already overtook ego and is pulling away (+20 m, +6 m/s): TTC = inf -> CLEAR
  m = RadarZoneMonitor()
  m.update(SimpleNamespace(objects=[_lca_obj(0, +20.0, 3.5, +6.0)]), _carstate(), None, None, 10.0)
  assert not m.lca_blocked_left



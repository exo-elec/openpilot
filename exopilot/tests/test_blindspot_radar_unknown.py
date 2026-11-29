#!/usr/bin/env python3
"""radarUnknown in the BlindSpot (0x0602) payload: an installed radar that is not reporting is UNKNOWN, never clear.

Pure tests: they import blindspot_payload and side_units only, so they run without the compiled cereal stack.
"""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from openpilot.selfdrive.controls.lib.side_units import Side, SideUnits, SideUnitsCache, parse_corner_pairs

# Loaded by path, and kept out of system/bluetoothd/tests: importing anything under openpilot.system.bluetoothd runs the
# package __init__, which imports the whole daemon and with it the compiled cereal stack. blindspot_payload.py needs none of that.
_spec = importlib.util.spec_from_file_location('blindspot_payload', Path(__file__).resolve().parents[2] / 'system' / 'bluetoothd' / 'blindspot_payload.py')
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
build_blindspot_payload = _module.build_blindspot_payload
radar_source = _module.radar_source

KEYS = {'frontLeft', 'frontRight', 'rearLeft', 'rearRight'}
ALL_FOUR = parse_corner_pairs({'L': [0, 2], 'R': [1, 3]})
# wire corner ids: 0 FL, 1 FR, 2 RL, 3 RR. radar2d sides: 0 LF, 1 LR, 2 RF, 3 RR.


def radar2d(**states):
  """states: radar2d side number -> (present, stale); absent sides have no return at all."""
  rets = [SimpleNamespace(side=int(k[1:]), present=v[0], stale=v[1]) for k, v in states.items()]
  return SimpleNamespace(returns=rets)


def payload(r2d, pairs=None, units=True):
  u = SideUnits(parse_corner_pairs(pairs)) if units else None
  return build_blindspot_payload(None, r2d, decision_valid=False, units=u)


def test_every_radar_reporting_is_not_unknown():
  p = payload(radar2d(s0=(True, False), s1=(False, False), s2=(False, False), s3=(False, False)), {'L': [0, 2], 'R': [1, 3]})
  assert set(p['radarUnknown']) == KEYS and not any(p['radarUnknown'].values())
  assert p['radarPresence']['frontLeft'] is True


def test_installed_radar_that_is_stale_is_unknown_and_never_clear():
  p = payload(radar2d(s0=(True, True), s1=(False, False), s2=(False, False), s3=(False, False)), {'L': [0, 2], 'R': [1, 3]})
  assert p['radarUnknown'] == {'frontLeft': True, 'frontRight': False, 'rearLeft': False, 'rearRight': False}
  assert p['radarPresence']['frontLeft'] is False          # old apps still see "no presence"; radarUnknown says why


def test_a_radar_that_was_never_installed_is_not_reported_unknown():
  stale_everywhere = radar2d(s0=(False, True), s1=(False, True), s2=(False, True), s3=(False, True))
  assert not any(payload(stale_everywhere, pairs=None)['radarUnknown'].values())                  # no pair set: nothing installed
  assert payload(stale_everywhere, {'L': [0]})['radarUnknown'] == {
    'frontLeft': True, 'frontRight': False, 'rearLeft': False, 'rearRight': False}                 # only the paired radar


def test_missing_message_makes_installed_radars_unknown():
  p = payload(None, {'L': [0, 2], 'R': [1, 3]})
  assert all(p['radarUnknown'].values()) and not any(p['radarPresence'].values())
  assert not any(payload(None, pairs=None)['radarUnknown'].values())


def test_installed_radar_with_no_return_entry_is_unknown():
  p = payload(radar2d(s0=(False, False)), {'L': [0, 2]})                                          # rear-left has no entry
  assert p['radarUnknown']['rearLeft'] and not p['radarUnknown']['frontLeft']


def test_unknown_installed_radars_map_to_the_right_key():
  for corner, key in {0: 'frontLeft', 1: 'frontRight', 2: 'rearLeft', 3: 'rearRight'}.items():
    p = payload(None, {'a': [corner]})
    assert [k for k, v in p['radarUnknown'].items() if v] == [key]


def test_without_unit_information_nothing_is_claimed_and_old_callers_still_work():
  p = payload(radar2d(s0=(False, True)), {'L': [0, 2]}, units=False)
  assert not any(p['radarUnknown'].values())
  assert set(build_blindspot_payload(None, None, False)['radarUnknown']) == KEYS                   # old 3-argument call


def test_radar_presence_semantics_are_unchanged():
  p = payload(radar2d(s0=(True, False), s1=(True, True)), {'L': [0, 2]})
  assert p['radarPresence'] == {'frontLeft': True, 'frontRight': False, 'rearLeft': False, 'rearRight': False}


# -- SideUnitsCache -----------------------------------------------------------------------------------------------

def test_cache_reads_once_per_interval_and_rebuilds_only_on_change():
  reads = []
  raw = ['{"a": [0]}']
  cache = SideUnitsCache(interval_s=1.0)

  def read():
    reads.append(1)
    return raw[0]

  first = cache.get(read, 10.0)
  assert len(reads) == 1 and first.installed_roles(Side.LEFT) != frozenset()
  assert cache.get(read, 10.5) is first and len(reads) == 1                       # inside the interval: no read
  assert cache.get(read, 11.0) is first and len(reads) == 2                       # read again, unchanged: same object
  raw[0] = '{"a": [0], "b": [1]}'
  assert cache.get(read, 12.5) is not first                                       # changed: rebuilt


def test_cache_keeps_the_last_good_value_when_a_read_fails():
  cache = SideUnitsCache(interval_s=1.0)
  good = cache.get(lambda: '{"a": [0, 2]}', 0.0)

  def boom():
    raise OSError('params unavailable')

  assert cache.get(boom, 5.0) is good                                             # an unreadable pair set is not "no radars"


# -- radar source: radar2d while published, radarCornerTracks while parked -----------------------------------------------

def test_radar_source_prefers_radar2d_and_falls_back_to_radar_corner_tracks():
  assert radar_source({'radar2d': True, 'radarCornerTracks': True}) == 'radar2d'              # driving: planar view wins
  assert radar_source({'radar2d': False, 'radarCornerTracks': True}) == 'radarCornerTracks'   # parked: radar4d is not running
  assert radar_source({'radarCornerTracks': True}) == 'radarCornerTracks'
  assert radar_source({'radar2d': False, 'radarCornerTracks': False}) is None
  assert radar_source({}) is None


def test_parked_feed_keeps_presence_and_does_not_report_a_reporting_radar_unknown():
  """Same Radar2D shape from either service: with radarCornerTracks as the source, a reporting radar is not unknown."""
  corner_tracks = radar2d(s0=(True, False), s1=(False, False), s2=(False, False), s3=(False, False))
  p = payload(corner_tracks, {'L': [0, 2], 'R': [1, 3]})
  assert p['radarPresence']['frontLeft'] is True
  assert not any(p['radarUnknown'].values())


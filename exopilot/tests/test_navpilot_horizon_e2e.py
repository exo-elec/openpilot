"""NavPilot -> openpilot horizon, end to end on the host.

NavPilot's own window (the shared fixture `map_horizon_navpilot.json`, built by NavPilot's MapHorizonBuilder) arrives
as a PLP `locate.map_horizon` message, goes through LocateSink and the PlpMapHorizon param, and comes out of
PlpHorizonFallbackProxy as the speed limit MapSpeed reads while the car drives along the window. Covers the rules of
the link: the limit follows the car, a car off the window gets none, and an old window gives none.
"""
import json
import pathlib
from types import SimpleNamespace as NS

import pytest

from exopilot.selfdrive.locationd import lever_arm
from exopilot.system.plp.channel import Message
from exopilot.system.plp.locate import LocateSink, PlpHorizonFallbackProxy, publish_horizon_to_params

FIXTURE = pathlib.Path(__file__).parent / 'fixtures' / 'map_horizon_navpilot.json'


class _Params(dict):
  def get(self, k):
    return super().get(k)

  def put_nonblocking(self, k, v):
    self[k] = v


class _Sm:
  def __init__(self, lat, lon):
    self.valid = {'mapdOut': False, 'mapdExtendedOut': False, 'liveLocationKalman': True}
    self.updated = {'mapdOut': False, 'mapdExtendedOut': False}
    self.alive = {'mapdOut': False, 'mapdExtendedOut': False}
    self._llk = NS(positionGeodetic=NS(value=[lat, lon, 0.0]))

  def __getitem__(self, k):
    if k == 'liveLocationKalman':
      return self._llk
    raise KeyError(k)

  def __contains__(self, k):
    return k == 'liveLocationKalman'


def _point_at(d, s):
  """The fixture's centreline point at absolute arc length s (the fixture runs due north)."""
  lat0, lon0 = d['polyline'][0]
  return lat0 + (s - d['start_s']) / lever_arm.metres_per_degree(lat0)[0], lon0


def test_a_navpilot_window_reaches_map_speed_and_follows_the_car():
  d = json.loads(FIXTURE.read_text())
  now = [100.0]
  params = _Params()
  sink = LocateSink(clock=lambda: now[0], on_horizon=lambda h: publish_horizon_to_params(params, h))
  sink._map_horizon(Message(kind=0, service=8, message=2, payload=json.dumps(d).encode()))
  assert sink.horizons_taken == 1 and 'PlpMapHorizon' in params

  proxy = PlpHorizonFallbackProxy(params.get, clock=lambda: now[0])
  start = proxy.wrap(_Sm(*_point_at(d, 500.0)))['mapdOut']
  assert start.speedLimit == pytest.approx(60 / 3.6)
  assert start.nextSpeedLimit == pytest.approx(50 / 3.6) and start.nextSpeedLimitDistance == pytest.approx(700.0, abs=5.0)

  now[0] += 10.0                                               # 10 s later the car is past the 50 km/h sign
  later = proxy.wrap(_Sm(*_point_at(d, 1250.0)))['mapdOut']
  assert later.speedLimit == pytest.approx(50 / 3.6) and later.nextSpeedLimit == 0.0

  off = proxy.wrap(_Sm(d['polyline'][0][0], d['polyline'][0][1] + 0.01))     # about 1 km to the side: not on the route
  assert not off.valid['mapdOut']

  now[0] += 31.0                                               # past the window's 30 s life: no limit from it
  stale = _Sm(*_point_at(d, 1250.0))
  assert proxy.wrap(stale) is stale

"""Device-side handlers for the locate service: Car-Box/phone GNSS fix and map horizon land here.

Keeps `latest_fix` and `tracker` on the host monotonic clock and optionally publishes
the validated horizon to `PlpMapHorizon` in `Params` so `MapSpeed` (MTSC/MSLC) can
consume ahead-curve geometry and speed limits when offline `mapd` tiles are unavailable.
"""
from __future__ import annotations

import json
import math
import threading
import time
from collections.abc import Callable

from exopilot.selfdrive.locationd import lever_arm
from exopilot.selfdrive.locationd import map_horizon
from exopilot.selfdrive.locationd import phone_fix
from exopilot.selfdrive.locationd.crosscheck import Fix
from exopilot.system.plp.channel import Message
from exopilot.system.plp.session import PlpSession


def serialize_horizon_for_params(h: map_horizon.MapHorizon) -> str:
  """Serialize a validated `MapHorizon` into a compact JSON snapshot for `PlpMapHorizon`."""
  speed_limit_kph = h.speed_limits[0][1] if h.speed_limits else None
  next_limit_kph = h.speed_limits[1][1] if len(h.speed_limits) > 1 else None
  next_limit_dist_m = (h.speed_limits[1][0] - h.start_s) if len(h.speed_limits) > 1 else None
  payload = {
    'ts': round(float(h.received_at), 3),
    'ttl_s': round(float(h.ttl_s), 1),
    'route_id': h.route_id,
    'start_s': round(float(h.start_s), 2),
    'length_m': round(float(h.length_m), 2),
    'speed_limit_kph': speed_limit_kph,
    'next_speed_limit_kph': next_limit_kph,
    'next_speed_limit_dist_m': round(float(next_limit_dist_m), 1) if next_limit_dist_m is not None else None,
    'points': [[round(lat, 6), round(lon, 6)] for lat, lon in h.points[:120]],
    # every limit with its arc length from the window start, so the reader can pick the one at the car
    'limits': [[round(float(ls - h.start_s), 1), float(kph)] for ls, kph in h.speed_limits],
    'arc': [round(float(a - h.start_s), 1) for a in h.arc[:120]],
  }
  return json.dumps(payload, separators=(',', ':'))


def publish_horizon_to_params(params, h: map_horizon.MapHorizon) -> None:
  if params is None:
    return
  raw = serialize_horizon_for_params(h)
  put_nb = getattr(params, 'put_nonblocking', None)
  put = put_nb if callable(put_nb) else params.put
  put('PlpMapHorizon', raw)


class PlpHorizonFallbackProxy:
  """Read-only SubMaster wrapper that synthesizes `mapdOut`/`mapdExtendedOut` from `PlpMapHorizon`
  ONLY when offline `mapd` is not publishing fresh data. Keeps portable `map_speed.py` byte-identical
  with `dev/NGP10` while letting ExoPilot boards consume NavPilot's live BLE PLP horizon."""

  def __init__(self, get_param: Callable[[str], object] | None, clock: Callable[[], float] = time.monotonic) -> None:
    self._get = get_param
    self._clock = clock
    self._last_raw: str | bytes | None = None
    self._cached_snap: dict | None = None
    self._cached_ts: float = -1e9
    self._seq: int = 0
    self._last_emitted_seq: int = 0

  def _load_fresh(self) -> dict | None:
    if self._get is None:
      return None
    raw = self._get('PlpMapHorizon')
    if not raw:
      return None
    if raw != self._last_raw:
      self._last_raw = raw
      try:
        text = raw.decode('utf-8') if isinstance(raw, bytes) else str(raw)
        snap = json.loads(text)
        if not isinstance(snap, dict):
          self._cached_snap = None
          return None
        self._cached_snap = snap
        self._cached_ts = self._clock()
        self._seq += 1
      except Exception:
        self._cached_snap = None
        return None
    if self._cached_snap is None:
      return None
    ttl = float(self._cached_snap.get('ttl_s') or 15.0)
    if (self._clock() - self._cached_ts) > max(1.0, min(ttl, 60.0)):
      return None
    return self._cached_snap

  def wrap(self, sm):
    snap = self._load_fresh()
    if snap is None:
      return sm
    valid_map = getattr(sm, 'valid', None)
    mapd_live = bool(valid_map.get('mapdOut', False)) if valid_map is not None else False
    ext_live = bool(valid_map.get('mapdExtendedOut', False)) if valid_map is not None else False
    if mapd_live and ext_live:
      return sm
    return _PlpSmAdapter(sm, snap, self._seq > self._last_emitted_seq, self._mark_emitted, mapd_live, ext_live)

  def _mark_emitted(self) -> None:
    self._last_emitted_seq = self._seq


def _menger_curvatures(coords: list[tuple[float, float]]) -> list[float]:
  """Discrete 3-point Menger curvature (1/m) along a (lat, lon) polyline."""
  n = len(coords)
  if n < 3:
    return [0.0] * n
  m_lat, m_lon = lever_arm.metres_per_degree(coords[0][0])
  xy = [((lon - coords[0][1]) * m_lon, (lat - coords[0][0]) * m_lat) for lat, lon in coords]
  curvs = [0.0] * n
  for i in range(1, n - 1):
    x0, y0 = xy[i - 1]
    x1, y1 = xy[i]
    x2, y2 = xy[i + 1]
    a = math.hypot(x1 - x0, y1 - y0)
    b = math.hypot(x2 - x1, y2 - y1)
    c = math.hypot(x2 - x0, y2 - y0)
    denom = a * b * c
    if denom > 1e-3:
      cross = abs((x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0))
      curvs[i] = min(2.0 * cross / denom, 0.2)
  curvs[0] = curvs[1]
  curvs[-1] = curvs[-2]
  return curvs


def _car_position(sm, valid: dict) -> tuple[float, float] | None:
  if not (valid.get('liveLocationKalman') and 'liveLocationKalman' in sm):
    return None
  geo = getattr(sm['liveLocationKalman'], 'positionGeodetic', None)
  vals = getattr(geo, 'value', ()) if geo is not None else ()
  if len(vals) >= 2 and math.isfinite(vals[0]) and math.isfinite(vals[1]):
    return float(vals[0]), float(vals[1])
  return None


def _limits_at_car(snap: dict, car: tuple[float, float]) -> tuple[float | None, float | None, float | None] | None:
  """(limit kph, next limit kph, metres to it) at the car's place on the window, or None when the car is not on it.

  A window that no longer covers the car (behind it, past its end or more than MAX_CROSS_TRACK_M away) gives no limit:
  the window's own limits would be the wrong road's, and no limit is the safe reading.
  """
  pts, arc, limits = snap.get('points'), snap.get('arc'), snap.get('limits')
  if not (isinstance(pts, list) and isinstance(arc, list) and isinstance(limits, list)) or len(pts) < 2 or len(arc) != len(pts):
    return None
  lat, lon = car
  m_lat, m_lon = lever_arm.metres_per_degree(lat)
  best_s, best_d = None, float('inf')
  for i in range(len(pts) - 1):
    (la1, lo1), (la2, lo2) = pts[i][:2], pts[i + 1][:2]
    ax, ay = (lo1 - lon) * m_lon, (la1 - lat) * m_lat
    dx, dy = (lo2 - lo1) * m_lon, (la2 - la1) * m_lat
    seg2 = dx * dx + dy * dy
    t = 0.0 if seg2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg2))
    d = math.hypot(ax + t * dx, ay + t * dy)
    if d < best_d:
      best_s, best_d = float(arc[i]) + t * (float(arc[i + 1]) - float(arc[i])), d
  if best_s is None or best_d > map_horizon.MAX_CROSS_TRACK_M:
    return None
  now_kph = next_kph = next_dist = None
  for ls, kph in sorted((float(x[0]), float(x[1])) for x in limits):
    if ls <= best_s:
      now_kph = kph
    elif next_kph is None:
      next_kph, next_dist = kph, ls - best_s
  return now_kph, next_kph, next_dist


class _PlpSmAdapter:
  def __init__(self, sm, snap: dict, is_new: bool, on_read: Callable[[], None], mapd_live: bool, ext_live: bool) -> None:
    from types import SimpleNamespace as NS
    self._sm = sm
    self._overrides: dict[str, object] = {}
    self.valid = dict(getattr(sm, 'valid', {}))
    self.updated = dict(getattr(sm, 'updated', {}))
    self.alive = dict(getattr(sm, 'alive', {}))

    car = _car_position(sm, self.valid)
    limit = _limits_at_car(snap, car) if car is not None else None
    if limit is None and car is None:
      # No position: the limits as of the window start (the car is near it right after a window arrives).
      limit = (snap.get('speed_limit_kph'), snap.get('next_speed_limit_kph'), snap.get('next_speed_limit_dist_m'))
    if not mapd_live and limit is not None and limit[0] is not None:
      sl_mps = float(limit[0]) / 3.6
      next_mps = float(limit[1]) / 3.6 if limit[1] is not None else 0.0
      next_dist = float(limit[2] or 0.0)
      self._overrides['mapdOut'] = NS(
        speedLimit=sl_mps,
        nextSpeedLimit=next_mps,
        nextSpeedLimitDistance=next_dist,
      )
      self.valid['mapdOut'] = True
      self.updated['mapdOut'] = is_new
      self.alive['mapdOut'] = True

    pts = snap.get('points')
    if not ext_live and isinstance(pts, list) and len(pts) >= 3:
      coords = [(float(p[0]), float(p[1])) for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
      if len(coords) >= 3:
        curvs = _menger_curvatures(coords)
        path = [NS(latitude=lat, longitude=lon, curvature=k) for (lat, lon), k in zip(coords, curvs, strict=True)]
        pos = path[0] if car is None else NS(latitude=car[0], longitude=car[1])
        self._overrides['mapdExtendedOut'] = NS(position=pos, path=path)
        self.valid['mapdExtendedOut'] = True
        self.updated['mapdExtendedOut'] = is_new
        self.alive['mapdExtendedOut'] = True

    if self._overrides and is_new:
      on_read()

  def __getitem__(self, key: str):
    if key in self._overrides:
      return self._overrides[key]
    return self._sm[key]

  def __contains__(self, key: str) -> bool:
    return key in self._overrides or key in self._sm


class LocateSink:
  def __init__(
    self,
    clock: Callable[[], float] = time.monotonic,
    *,
    on_fix: Callable[[Fix, phone_fix.Mount | None], None] | None = None,
    on_horizon: Callable[[map_horizon.MapHorizon], None] | None = None,
  ) -> None:
    self._lock = threading.Lock()
    self.clock = clock
    self._on_fix = on_fix
    self._on_horizon = on_horizon
    self.offset = phone_fix.ClockOffset()
    self.latest_fix: Fix | None = None
    self.mount: phone_fix.Mount | None = None
    self.tracker = map_horizon.HorizonTracker()
    self.horizons_taken = 0

  def attach(self, session: PlpSession) -> None:
    session.on('locate.gnss_fix', self._gnss_fix)
    session.on('locate.map_horizon', self._map_horizon)

  def _gnss_fix(self, m: Message) -> Message | None:
    with self._lock:
      fix, mount = phone_fix.parse(m.payload, self.clock(), self.offset)  # BadFix is a ValueError: session logs it and carries on
      self.latest_fix, self.mount = fix, mount
    if self._on_fix is not None:
      self._on_fix(fix, mount)
    return None

  def _map_horizon(self, m: Message) -> Message | None:
    accepted: map_horizon.MapHorizon | None = None
    with self._lock:
      h = map_horizon.MapHorizon.parse(m.payload, self.clock())
      if self.tracker.offer(h):
        self.horizons_taken += 1
        accepted = h
    if accepted is not None and self._on_horizon is not None:
      self._on_horizon(accepted)
    return None

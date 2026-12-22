"""One speed-cap adapter for the map-, navigation-, light- and distraction-based controllers (MTSC, MSLC, NSLC, TLSC, DDSC, RCSC).

The planner calls `update` once per cycle and takes `min(v_cruise, cap)`: these controllers only ever LOWER the cruise speed, so
the speed the driver set is never exceeded. Per-controller switches: `MTSCEnabled`, `MSLCEnabled`, `NSLCEnabled`,
`TLSCEnabled`, `DDSCEnabled`, `RCSCEnabled`. The posted limits, map (MSLC, mapdOut) and navigation (NSLC, navInstruction), are
one speed limit: `SpeedPolicy` picks between them by `SpeedLimitPolicy` (default 4, the lower of the two). Both use the same
per-range offsets `SLCOffset1..7` (km/h) and confirmation `SLCConfirmLower` / `SLCConfirmHigher`.
Optional, for boards that have them: `learned_speed(lat, lon, curvature) -> m/s` (a curve-speed store, at mapd's position)
and `lat_accel()` (MTSC's comfort lateral acceleration). Without them MTSC uses the map curvature and 1.8 m/s^2.

Two fixes over EOP10's inline planner code:
  - EOP10 reset the MTSC/MSLC target every cycle and set it only on the cycle a map message arrived (1 Hz): the cap existed for
    one planner cycle in twenty. Here the last result is HELD for MAP_HOLD_S after the last map message.
Map data comes from the offline mapd (third_party/mapd): limits from `mapdOut`, curves from `mapdExtendedOut`'s path.
  - TLSC gets the lights that lie ahead on our planned path (|lateral - path| <= LIGHT_LATERAL_M), not every light in view.
MTSC -> VTSC handover is the shared `blend_mtsc_vtsc` (the planner passes its VTSC target in).
DDSC has no DMS here: its "distracted" input comes from the driver-activity monitor (`driverMonitoringState.awarenessStatus`):
prompt stage (<= 25 %) or lower = distracted (cap 60 km/h as EOP's base), awareness at zero for UNCONSCIOUS_S = unresponsive driver.
Pure apart from reading the SubMaster-like `sm` and the params getter; no cereal import.
"""
import math
import time
from dataclasses import dataclass
from types import SimpleNamespace as NS

from exopilot.selfdrive.controls.lib.curve_speed import blend_mtsc_vtsc, curves_from_path
from exopilot.selfdrive.controls.lib.feature_keys import MAP_SPEED_KEYS
from exopilot.selfdrive.controls.lib.ddsc import DMS_BASE_LIMIT_MPS, DDSC
from exopilot.selfdrive.controls.lib.mslc import MSLC
from exopilot.selfdrive.controls.lib.mtsc import MTSC
from exopilot.selfdrive.controls.lib.nslc import NSLC
from exopilot.selfdrive.controls.lib.speed_policy import SpeedLimitObservation, SpeedLimitPolicy, SpeedLimitSource, SpeedPolicy
from exopilot.selfdrive.controls.lib.tlsc import TLSC, TLSC_CONFIDENCE, TLSC_MAX_DIST
from exopilot.selfdrive.controls.lib.rcsc import RCSC


def _model_path(sm) -> tuple[list[float], list[float]] | None:
  """Planned path from modelV2.position in left-positive car frame (modelV2 is y-RIGHT)."""
  valid = getattr(sm, 'valid', None)
  if not (bool(valid.get('modelV2', False)) if valid is not None else ('modelV2' in sm)):
    return None
  pos = sm['modelV2'].position
  xs, ys = list(pos.x), [-float(v) for v in pos.y]
  if len(xs) < 2 or len(ys) != len(xs):
    return None
  return xs, ys


def _path_y_at(path: tuple[list[float], list[float]] | None, x: float) -> float:
  if path is None or not math.isfinite(x):
    return 0.0
  xs, ys = path
  if x <= xs[0]:
    return ys[0]
  if x >= xs[-1]:
    return ys[-1]
  for i in range(len(xs) - 1):
    x0, x1 = xs[i], xs[i + 1]
    if x0 <= x <= x1:
      dx = x1 - x0
      return ys[i] if dx <= 1e-9 else ys[i] + (ys[i + 1] - ys[i]) * (x - x0) / dx
  return ys[-1]

MAP_HOLD_S = 3.0              # mapdExtendedOut is 1 Hz: hold a result this long after its last message
LIGHT_HOLD_S = 0.5            # same as EOP10's TLSC stale limit
LIGHT_LATERAL_M = 3.5         # a light for our lane is within this of the planned path
PROMPT_AWARENESS = 0.25
UNCONSCIOUS_S = 20.0
CONFIG_REFRESH_S = 2.0
SLC_OFFSET_KEYS = tuple(f"SLCOffset{i + 1}" for i in range(7))


@dataclass(frozen=True)
class MapSpeedResult:
  cap: float | None
  sources: dict                       # the caps that applied this cycle; 'speed_limit' is the resolved posted limit
  mslc: float | None = None           # map limit target (before the policy), m/s
  nslc: float | None = None           # navigation limit target (before the policy), m/s
  limit: SpeedLimitObservation | None = None    # what the policy chose
  mtsc: float | None = None           # map curve target, m/s
  mtsc_distance: float = math.inf
  mtsc_using_learned: bool = False
  tlsc_distance: float | None = None  # distance to active red/yellow light ahead, m


NO_CAP = MapSpeedResult(None, {})     # nothing enabled: the same answer every cycle, built once


def distraction_status(awareness: float, critical_s: float) -> NS:
  """driverStatus-like input for DDSC from the driver-activity monitor's awareness (1 = fully aware, <= 0 = nothing for too long)."""
  distracted = math.isfinite(awareness) and awareness <= PROMPT_AWARENESS
  return NS(safeSpeedLimitMps=DMS_BASE_LIMIT_MPS if distracted else 0.0, unconsciousActive=bool(distracted and critical_s >= UNCONSCIOUS_S))


class MapSpeed:
  def __init__(self, get_bool=None, get=None, clock=time.monotonic, learned_speed=None, lat_accel=None):
    self._get_bool = get_bool or (lambda k: False)
    self._get = get or (lambda k: None)
    self._clock = clock
    self._lat_accel = lat_accel
    self.flags = dict.fromkeys(('mtsc', 'mslc', 'nslc', 'tlsc', 'ddsc', 'rcsc'), False)
    self._missing_keys: set[str] = set()
    self._cfg_t = -1e9
    self.mtsc = MTSC(enabled=True, curve_learn_enabled=learned_speed is not None, learned_speed=learned_speed)
    self.mslc, self.nslc, self.tlsc, self.ddsc = MSLC(enabled=True), NSLC(), TLSC(enabled=True), DDSC()
    self.policy = SpeedPolicy(SpeedLimitPolicy.LOWEST)
    self.rcsc = RCSC(lambda k: True)      # gated by flags['rcsc'] below; RCSC's own switch is always on
    self._mslc_t = self._mtsc_t = -1e9
    self._mtsc: tuple[float | None, float] = (None, math.inf)      # (target, distance)
    self._mslc: float | None = None
    self._mtsc_learned = False
    self._light_t = -1e9
    self._light: float | None = None
    self._light_dist: float | None = None
    self._blend_state: bool | None = None   # previous frame had both MTSC and VTSC targets
    self._prev_curve: float | None = None
    self._critical_s = 0.0
    self._last = None

  def _read_bool(self, key: str) -> bool:
    if key in self._missing_keys:
      return False
    try:
      return bool(self._get_bool(key))
    except Exception as e:
      if type(e).__name__ == 'UnknownKeyName':
        self._missing_keys.add(key)
        return False
      raise

  def _refresh_config(self, now: float) -> None:
    if now - self._cfg_t < CONFIG_REFRESH_S:
      return
    self._cfg_t = now
    self.flags = {k: self._read_bool(MAP_SPEED_KEYS[k]) for k in self.flags}
    offsets = [self._get(k) for k in SLC_OFFSET_KEYS]
    confirm = bool(self._get_bool("SLCConfirmLower")), bool(self._get_bool("SLCConfirmHigher"))
    self.mslc._offset.set_offsets_kph(offsets)
    self.mslc._confirmation.configure(*confirm)
    self.nslc.configure(offsets, *confirm)
    try:
      self.policy.policy = SpeedLimitPolicy(int(self._get("SpeedLimitPolicy")))
    except (TypeError, ValueError):
      self.policy.policy = SpeedLimitPolicy.LOWEST
    if self._lat_accel is not None:
      try:
        lat_a = float(self._lat_accel())
        if math.isfinite(lat_a) and lat_a > 0.0:
          self.mtsc.a_comfort = lat_a
      except (TypeError, ValueError):
        pass

  @staticmethod
  def _fresh(sm, name: str) -> bool:
    valid = getattr(sm, 'valid', None)
    return bool(valid.get(name, False)) if valid is not None else (name in sm)

  @staticmethod
  def _updated(sm, name: str) -> bool:
    updated = getattr(sm, 'updated', None)
    return bool(updated.get(name, False)) if updated is not None else (name in sm)

  @staticmethod
  def _alive(sm, name: str) -> bool:
    alive = getattr(sm, 'alive', None)
    return bool(alive.get(name, False)) if alive is not None else True

  def update(self, sm, v_ego: float, v_cruise: float, vtsc_target: float | None, should_stop: bool, dt: float) -> MapSpeedResult:
    now = self._clock()
    self._refresh_config(now)
    if not any(self.flags.values()) or not math.isfinite(v_ego):
      self._critical_s = 0.0
      self._blend_state = None
      self._prev_curve = None
      self._light = None
      self._light_dist = None
      self._last = None
      return NO_CAP
    sources: dict[str, float] = {}
    cs = sm['carState']
    gas = bool(cs.gasPressed)

    # --- map (offline mapd): MSLC on mapdOut, MTSC on mapdExtendedOut's path; results held between messages
    if self.flags['mslc'] and self._updated(sm, 'mapdOut') and self._fresh(sm, 'mapdOut'):
      mo = sm['mapdOut']
      map_ok = bool(getattr(mo, 'tileLoaded', True)) and str(getattr(mo, 'waySelectionType', '')) != 'fail'
      if map_ok:
        self._mslc, _ = self.mslc.update(mo.speedLimit, mo.nextSpeedLimit, mo.nextSpeedLimitDistance, v_ego, gas, now)
        self._mslc_t = now
      else:
        self._mslc = None
        self.mslc._confirmation.update(None, gas, now)
    elif gas and self._mslc is not None:
      # Gas override clears any held MSLC cap immediately even between 1 Hz mapdOut ticks
      self._mslc = None
      self.mslc.state = self.mslc.STATE_OVERRIDDEN
      self.mslc.override_time = now
    if self.flags['mtsc'] and self._updated(sm, 'mapdExtendedOut') and self._fresh(sm, 'mapdExtendedOut'):
      ext = sm['mapdExtendedOut']
      out = self.mtsc.update(curves_from_path(ext.position, ext.path), v_ego, ext.position.latitude, ext.position.longitude)
      self._mtsc = (out['v_target'], out['distance'])
      self._mtsc_learned = bool(out.get('using_learned', False))
      self._mtsc_t = now
    if now - self._mtsc_t > MAP_HOLD_S:
      self._mtsc = (None, math.inf)
      self._mtsc_learned = False
    if now - self._mslc_t > MAP_HOLD_S:
      self._mslc = None
      self.mslc._confirmation.update(None, gas, now)
    if self.flags['mtsc']:
      ref_speed = self._prev_curve if self._prev_curve is not None else v_cruise
      curve, self._blend_state = blend_mtsc_vtsc(self._mtsc[0], vtsc_target, self._mtsc[1], ref_speed, self._blend_state, dt)
      self._prev_curve = curve
      if curve is not None and math.isfinite(curve):
        sources['mtsc'] = curve
    else:
      self._blend_state = None
      self._prev_curve = None
    # --- posted limit: map (MSLC) and navigation (NSLC) through the one policy
    nslc = None
    if self.flags['nslc'] and self._fresh(sm, 'navInstruction') and self._alive(sm, 'navInstruction'):
      nslc = self.nslc.update(float(sm['navInstruction'].speedLimit), gas, now)
    elif self.flags['nslc']:
      self.nslc._confirmation.update(None, gas, now)
    mslc = self._mslc if self.flags['mslc'] else None
    observations = []
    if mslc is not None and math.isfinite(mslc):
      observations.append(SpeedLimitObservation(SpeedLimitSource.MAP, mslc, getattr(self.mslc, 'distance_to_limit', None)))
    if nslc is not None and math.isfinite(nslc):
      observations.append(SpeedLimitObservation(SpeedLimitSource.NAVIGATION, nslc))
    limit = self.policy.resolve(observations)
    if limit is not None and math.isfinite(limit.limit_mps):
      sources['speed_limit'] = limit.limit_mps

    # --- traffic lights on our path, held briefly between stereoObjects
    lead = sm['radarState'].leadOne if self._fresh(sm, 'radarState') else None
    lead_present = bool(lead is not None and lead.status)
    if gas or lead_present:
      self._light = None
      self._light_dist = None
    elif self.flags['tlsc'] and self._fresh(sm, 'stereoObjects') and self._alive(sm, 'stereoObjects'):
      path = _model_path(sm)
      lights = []
      for o in sm['stereoObjects'].objects:
        if str(o.obstacleType) != 'trafficLight':
          continue
        d = float(o.dRel)
        y = float(o.yRel)
        py = _path_y_at(path, max(d, 0.0)) if math.isfinite(d) else float('nan')
        if not (math.isfinite(d) and math.isfinite(y) and math.isfinite(py)) or abs(y - py) > LIGHT_LATERAL_M:
          continue
        lights.append((str(o.trafficLightState), float(o.trafficLightConfidence), d))
      target = self.tlsc.update_from(False, v_ego, lights)
      if target is not None:
        self._light, self._light_dist, self._light_t = target, self.tlsc.best_dist, now
      elif any(s == 'green' and math.isfinite(c) and c >= TLSC_CONFIDENCE and 0.0 <= d <= TLSC_MAX_DIST
               for s, c, d in lights):
        # Confirmed green light on our path: release stop hold immediately instead of dragging for LIGHT_HOLD_S.
        self._light = None
        self._light_dist = None
    elif not self.flags['tlsc']:
      self._light = None
      self._light_dist = None
    if now - self._light_t > LIGHT_HOLD_S:
      self._light = None
      self._light_dist = None
    if self.flags['tlsc'] and self._light is not None and math.isfinite(self._light):
      sources['tlsc'] = self._light

    # --- distraction cap from the driver-activity monitor
    if self.flags['ddsc'] and self._fresh(sm, 'driverMonitoringState'):
      awareness = float(sm['driverMonitoringState'].awarenessStatus)
      self._critical_s = self._critical_s + dt if (math.isfinite(awareness) and awareness <= 0.0) else 0.0
      lead = sm['radarState'].leadOne if self._fresh(sm, 'radarState') else None
      lead_speed = float(lead.vLead) if lead is not None and lead.status else None
      cap = self.ddsc.update(distraction_status(awareness, self._critical_s),
                           NS(gasPressed=gas, vEgo=v_ego, standstill=bool(cs.standstill)), lead_speed, should_stop)
      if cap is not None and math.isfinite(cap):
        sources['ddsc'] = cap
    elif not self.flags['ddsc']:  # stale monitoring keeps the unresponsive-driver latch
      self._critical_s = 0.0
      if self.ddsc.active or self.ddsc.standstill_latched:
        self.ddsc.update(None, NS(gasPressed=gas, vEgo=v_ego, standstill=bool(cs.standstill)), None, False)

    # --- road condition (wet / ice / debris) from surfaced or the card, where those exist
    if self.flags['rcsc']:
      st = self.rcsc.update(sm)
      if st.is_active and math.isfinite(st.speed_limit_ms) and st.speed_limit_ms > 0:
        sources['rcsc'] = st.speed_limit_ms

    finite_sources = {k: max(0.0, float(v)) for k, v in sources.items() if v is not None and math.isfinite(float(v))}
    cap = min(finite_sources.values()) if finite_sources else None
    self._last = cap
    return MapSpeedResult(cap, finite_sources, mslc, nslc, limit, self._mtsc[0] if self.flags['mtsc'] else None, self._mtsc[1],
                          self._mtsc_learned, self._light_dist if (self.flags['tlsc'] and self._light is not None) else None)

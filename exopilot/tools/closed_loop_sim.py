#!/usr/bin/env python3
"""Closed-loop kinematic simulation of the rule channel through its production message path, with fault injection.

What is real production code here: `SharedPathdHost` (PathSelector, RulePlanner, DPP) publishing capnp `pathAdjust`,
`SubMaster.update_msgs` freshness (alive = younger than 10 periods, `valid` flag) on a simulated clock,
`apply_curvature` at 100 Hz as controlsd calls it, `apply_accel` at 20 Hz as the planner calls it, `clip_curvature`,
and optionally gridd's tracker (`Gridd`) between raw detections and `stereoObjects`.

What is NOT real: the car (kinematic bicycle, first-order actuators), the driving policy (a stand-in lane keeper and
follower) and the camera. There is no AEB, no longitudinal PID and no EOP10 pathd `Extras`. This is a kinematic toy
simulation: it finds sign, wiring, freshness and hand-over faults. It says nothing about the real car.

Frames: the road frame is (s, d) with d LEFT positive. Objects and the rule channel are left positive; modelV2 and
openpilot's curvature are RIGHT positive. The plant takes openpilot's curvature, so a wrong sign anywhere drives the ego
off its lane.

  python3 -m exopilot.tools.closed_loop_sim --help
"""
import argparse
import json
import math
import random
import sys
from collections import deque
from dataclasses import dataclass, field, replace

import numpy as np

from exopilot.tools.sim_scenarios import WIDTH, Actor

DT_CTRL, DT_MDL = 0.01, 0.05
FRAME = 5                        # control ticks per model frame
LANE_WIDTH = 3.5
EGO_WIDTH, EGO_LENGTH = 1.9, 4.5  # width: path_selector.EGO_WIDTH_M
LENGTH = {'car': 4.5, 'truck': 12.0, 'bus': 12.0, 'motorcycle': 2.2, 'bicycle': 1.8}
SENSOR_RANGE_M = 100.0           # chosen: the stand-in policy and the detector both see this far

# plant, chosen as plausible for a passenger car (not identified from a vehicle)
WHEELBASE_M = 2.72
STEER_DELAY_S, STEER_TAU_S = 0.10, 0.15
ROAD_WHEEL_RATE = 0.12           # rad/s at the road wheel (about 100 deg/s at the steering wheel, ratio 15)
ACCEL_DELAY_S, ACCEL_TAU_S = 0.15, 0.25
ACCEL_LIMITS = (-2.5, 2.0)       # controlsd: NORMAL_BRAKE_LIMIT_MS2 and the upper PID limit; only AEB may brake harder

# Reference limits. Each names its source; none was fitted to a result.
LIMITS = {
  'lat_accel': 3.0,              # m/s^2, drive_helpers.MAX_LATERAL_ACCEL_NO_ROLL ("EU guidelines"), docs/SAFETY.md -> ISO 11270
  'lat_jerk': 5.0,               # m/s^3, drive_helpers.MAX_LATERAL_JERK (same source)
  'decel': 3.5,                  # m/s^2, ISO 15622 automatic deceleration limit at highway speed
  'lane_departure': 0.0,         # m of the body over the lane line: the rule channel only has the room inside the lane
  'min_barrier': 0.25,           # m to a static obstacle, grid_corridor.CORRIDOR_OBSTACLE_MARGIN_M
  'overlap_s': 0.0,              # bodies never overlap
  'accel_step': 0.5,             # m/s^2 between two planner frames, CHOSEN: 4x what policy_arbiter.MAX_JERK (2.5 m/s^3) allows per frame
}
R157_BRAKE, R157_DELAY = 6.0, 0.35  # UN R157 (ALKS) cut-in: avoidable if TTC > v_rel / (2 * 6 m/s^2) + 0.35 s


@dataclass(frozen=True)
class Fault:
  """One injected fault, active in [start, end). See FAULTS for the kinds."""
  kind: str
  start: float = 3.0
  end: float = math.inf
  value: float = 0.0


FAULTS = {
  'pathd_stop': 'pathd stops publishing pathAdjust',
  'pathd_invalid': 'pathAdjust keeps coming with valid=False',
  'pathd_nan': 'ruleCurvature and ruleAccel are NaN',
  'objects_stop': 'stereoObjects stops (gridd dies)',
  'objects_dropout': 'each object is lost with probability `value` per frame',
  'objects_latency': 'objects are `value` seconds old, not compensated',
  'objects_nan': 'every object field is NaN',
  'grid_stop': 'gridObjects stops',
  'side_radar_silent': 'the radars of the side `value` (+1 left, -1 right) are stale and their objects are not reported',
  'model_nan': 'modelV2 lane lines and path are NaN; the policy action stays good',
  'driver_steer': 'carState.steeringPressed',
}


@dataclass(frozen=True)
class Road:
  """Lane centre: straight, then a clothoid into a constant curve. `kappa` is LEFT positive."""
  kappa: float = 0.0
  start_m: float = 40.0
  ramp_m: float = 60.0

  def table(self, length: float):
    s = np.arange(-150.0, length, 0.5)
    k = self.kappa * np.clip((s - self.start_m) / self.ramp_m, 0.0, 1.0)

    def integral(f):
      return np.concatenate(([0.0], np.cumsum(0.25 * (f[1:] + f[:-1]))))
    th = integral(k)
    return s, k, th, integral(np.cos(th)), integral(np.sin(th))


@dataclass
class Scenario:
  actors: list[Actor]
  speed: float = 25.0
  road: Road = field(default_factory=Road)
  seconds: float = 12.0
  barrier: float | None = None    # inner face of a low static barrier along the lane (m, left positive); only gridObjects sees it

  def mirrored(self) -> 'Scenario':
    acts = [replace(a, y=-a.y, vy=-a.vy, cut_vy=-a.cut_vy, cut_stop_y=None if a.cut_stop_y is None else -a.cut_stop_y) for a in self.actors]
    return replace(self, actors=acts, road=replace(self.road, kappa=-self.road.kappa), barrier=None if self.barrier is None else -self.barrier)


def _car(name: str, x: float, y: float, v: float, **kw) -> Actor:
  return Actor(name, x, y, v, width=WIDTH[name], **kw)


def scenarios(side: int = 1, kappa: float = 0.0) -> dict[str, Scenario]:
  """`side`: +1 puts the other vehicle on the left. `kappa`: road curvature, left positive. Actor x is centre to centre."""
  road = Road(kappa)
  city, highway = 50.0 / 3.6, 25.0
  return {
    'cut_in': Scenario([_car('car', 24.5, side * 3.5, 20.0, cut_start=1.0, cut_vy=-side * 1.4, cut_stop_y=0.0)], highway, road),
    'cut_in_gentle': Scenario([_car('car', 34.5, side * 3.5, 22.0, cut_start=1.0, cut_vy=-side * 1.0, cut_stop_y=0.0)], highway, road),
    # after Euro NCAP CCRb: both at 50 km/h, 40 m apart, the lead brakes at 2 or 6 m/s^2
    'lead_brakes_2': Scenario([_car('car', 44.5, 0.0, city, brake_start=2.0, brake_decel=2.0)], city, road, 16.0),
    'lead_brakes_6': Scenario([_car('car', 44.5, 0.0, city, brake_start=2.0, brake_decel=6.0)], city, road, 16.0),
    # after Euro NCAP CCRs at 50 km/h, and the same at highway speed
    'stationary_50kph': Scenario([_car('car', 124.5, 0.0, 0.0)], city, road, 16.0),
    'stationary_90kph': Scenario([_car('car', 184.5, 0.0, 0.0)], highway, road),
    'truck_alongside': Scenario([_car('truck', 0.0, side * 3.0, highway)], highway, road),
    'motorcycle_filtering': Scenario([_car('motorcycle', -12.0, side * 2.0, 27.0)], highway, road),
    'adjacent_car_steady': Scenario([_car('car', 19.5, side * 3.5, highway)], highway, road),
    # a motorcycle on one side, a truck on the other: lane room is there, but only the side sensors know what is beyond it
    'between_bike_and_truck': Scenario([_car('motorcycle', 0.0, side * 2.0, highway), _car('truck', 0.0, -side * 2.75, highway)], highway, road),
    # a motorcycle on one side, a barrier 0.35 m inside the lane on the other
    'bike_and_barrier': Scenario([_car('motorcycle', 0.0, side * 2.0, highway)], highway, road, barrier=-side * 1.4),
  }


class _Clock:
  def __init__(self):
    self.t = 100.0

  def __call__(self) -> float:
    return self.t


class _Params(dict):
  """Params stand-in: a car with all four corner radars."""

  def __init__(self, ceiling: int):
    super().__init__({'DPPMaxMode': ceiling, 'BluetoothRadarEnabled': True, 'BLECornerPairs': {'left': [0, 2], 'right': [1, 3]}})

  def get_bool(self, key: str) -> bool:
    return bool(self.get(key))


class _Outbox:
  """PubMaster stand-in: keeps the last message."""

  def __init__(self):
    self.msg = None

  def send(self, name, msg):
    self.msg = msg

  def take(self):
    m, self.msg = self.msg, None
    return m


class _Delay:
  def __init__(self, seconds: float, value: float):
    self.q = deque([value] * max(int(round(seconds / DT_CTRL)), 1))

  def __call__(self, value: float) -> float:
    self.q.append(value)
    return self.q.popleft()


def sim_submaster(names: list[str]):
  """A real SubMaster without sockets: messages go in through its own `update_msgs`, so alive/valid follow production rules."""
  from cereal import messaging
  from cereal.services import SERVICE_LIST

  class SimSubMaster(messaging.SubMaster):
    def __init__(self):
      self.frame, self.services, self.simulation = -1, names, False
      self.seen, self.updated = dict.fromkeys(names, False), dict.fromkeys(names, False)
      self.alive, self.freq_ok, self.valid = dict.fromkeys(names, False), dict.fromkeys(names, False), dict.fromkeys(names, False)
      self.recv_time, self.recv_frame, self.logMonoTime = dict.fromkeys(names, 0.0), dict.fromkeys(names, 0), dict.fromkeys(names, 0)
      self.static_freq_services = set(names)
      self.ignore_alive, self.ignore_average_freq, self.ignore_valid = [], [], []
      self.data = {s: getattr(messaging.new_message(s).as_reader(), s) for s in names}
      self.freq_tracker = {s: messaging.FrequencyTracker(SERVICE_LIST[s].frequency, 100.0, False) for s in names}

  return SimSubMaster()


def bumper_gap(a: Actor, s: float) -> float:
  """Signed bumper-to-bumper distance along the road; 0 while the two are side by side."""
  dx = a.x - s
  return math.copysign(max(abs(dx) - (LENGTH[a.name] + EGO_LENGTH) / 2.0, 0.0), dx)


class World:
  def __init__(self, sc: Scenario):
    self.sc = sc
    self.actors = [replace(a) for a in sc.actors]
    self.s_tab, self.k_tab, self.th_tab, self.x_tab, self.y_tab = sc.road.table(sc.seconds * 35.0 + 400.0)
    self.s, self.e, self.psi, self.v, self.a = 0.0, 0.0, 0.0, sc.speed, 0.0   # psi: heading relative to the road, left positive
    self.curv = 0.0                                                            # achieved curvature, RIGHT positive (openpilot)
    self._cd, self._ad = _Delay(STEER_DELAY_S, 0.0), _Delay(ACCEL_DELAY_S, 0.0)

  def kappa(self, s: float) -> float:
    return float(np.interp(s, self.s_tab, self.k_tab))

  def _xy(self, s, d):
    th = np.interp(s, self.s_tab, self.th_tab)
    return np.interp(s, self.s_tab, self.x_tab) - np.sin(th) * d, np.interp(s, self.s_tab, self.y_tab) + np.cos(th) * d

  def to_car(self, s, d):
    """Road (s, d) -> car frame (x forward, y left)."""
    x, y = self._xy(s, d)
    x0, y0 = self._xy(self.s, self.e)
    th = float(np.interp(self.s, self.s_tab, self.th_tab)) + self.psi
    c, n = math.cos(th), math.sin(th)
    return c * (x - x0) + n * (y - y0), -n * (x - x0) + c * (y - y0)

  def step(self, curv_cmd: float, accel_cmd: float, t: float) -> None:
    """One 10 ms step. `curv_cmd`: openpilot desired curvature, right positive."""
    steer = math.atan(WHEELBASE_M * self.curv)
    lim = ROAD_WHEEL_RATE * DT_CTRL
    move = (math.atan(WHEELBASE_M * self._cd(curv_cmd)) - steer) * DT_CTRL / STEER_TAU_S
    self.curv = math.tan(steer + min(max(move, -lim), lim)) / WHEELBASE_M
    self.a += (self._ad(accel_cmd) - self.a) * DT_CTRL / ACCEL_TAU_S
    if self.v <= 0.0 and self.a < 0.0:
      self.a = 0.0
    self.v = max(self.v + self.a * DT_CTRL, 0.0)
    k = self.kappa(self.s)
    ds = self.v * math.cos(self.psi) / (1.0 - k * self.e) * DT_CTRL
    self.e += self.v * math.sin(self.psi) * DT_CTRL
    self.psi += -self.curv * self.v * DT_CTRL - k * ds
    self.s += ds
    for a in self.actors:
      if a.cut_start is not None and t >= a.cut_start and (a.cut_stop_y is None or a.y != a.cut_stop_y):
        a.vy = a.cut_vy
      if a.brake_start is not None and t >= a.brake_start:
        a.v = max(a.v - a.brake_decel * DT_CTRL, 0.0)
      a.x += a.v * DT_CTRL
      a.y += a.vy * DT_CTRL
      if a.cut_stop_y is not None and ((a.vy > 0 and a.y >= a.cut_stop_y) or (a.vy < 0 and a.y <= a.cut_stop_y)):
        a.y, a.vy = a.cut_stop_y, 0.0


def stand_in_policy(w: World, set_speed: float) -> tuple[float, float]:
  """Stand-in for the driving model: critically damped lane keeping, and sim_scenarios' follower. (curvature right positive, accel)."""
  wn = 0.8                                             # rad/s, chosen: settles in about 5 s
  v = max(w.v, 5.0)
  k_left = w.kappa(w.s + w.v * (STEER_DELAY_S + STEER_TAU_S)) - (wn * wn * w.e + 2.0 * wn * v * math.sin(w.psi)) / (v * v)
  target = set_speed
  for a in w.actors:
    gap = bumper_gap(a, w.s)
    if 0.0 < gap < SENSOR_RANGE_M and abs(a.y - w.e) < 1.4:
      target = min(target, max(a.v + 0.35 * (gap - (4.0 + 1.4 * w.v)), 0.0))
  return -k_left, min(max((target - w.v) / 1.2, -4.0), 2.0)


class Sensors:
  """Ground truth -> cereal messages, with the perception faults."""

  def __init__(self, w: World, active, rng: random.Random, noise: float, tracker: bool, clock):
    from cereal import messaging
    from openpilot.selfdrive.modeld.constants import ModelConstants
    self.new = messaging.new_message
    self.w, self.active, self.rng, self.noise, self.clock = w, active, rng, noise, clock
    self.xs = np.array(ModelConstants.X_IDXS)
    self.prev: dict[int, tuple[float, float]] = {}
    self.hist: deque = deque(maxlen=60)
    self.gridd = None
    if tracker:
      from exopilot.selfdrive.gridd.gridd import Gridd
      self.gridd, self.sm_g = Gridd(clock=clock), sim_submaster(['monoDetections'])

  def model(self, curv: float, accel: float):
    w = self.w
    msg = self.new('modelV2', valid=True)
    m = msg.modelV2
    s = w.s + np.concatenate((np.arange(-10.0, 0.0, 2.0), self.xs * 1.1))
    nan = self.active('model_nan')

    def y_right(d):
      if nan:
        return np.full(len(self.xs), math.nan)
      x, y = w.to_car(s, np.full_like(s, d))
      return -np.interp(self.xs, x, y)

    for line, d in zip(m.init('laneLines', 4), (1.5, 0.5, -0.5, -1.5), strict=True):
      line.x, line.y = self.xs.tolist(), y_right(d * LANE_WIDTH).tolist()
    m.laneLineProbs = [0.9] * 4
    m.position.x = self.xs.tolist()
    m.position.y = (y_right(0.0) * (1.0 - np.exp(-self.xs / max(w.v * 1.5, 5.0)))).tolist()   # from the car back to the lane centre
    m.action.desiredCurvature, m.action.desiredAcceleration = curv, accel
    return msg

  def _truth(self) -> list[tuple]:
    """(id, class, x, y, vx, vy) in the car frame. Velocities are the rates of x and y in that (turning) frame: what gridd's tracker measures."""
    out = []
    for i, a in enumerate(self.w.actors):
      gap = bumper_gap(a, self.w.s)
      x, y = gap, 0.0
      if gap:                                                           # the near face, measured from our bumper
        fx, fy = self.w.to_car(self.w.s + gap + math.copysign(EGO_LENGTH / 2.0, gap), a.y)
        x, y = float(fx) - math.copysign(EGO_LENGTH / 2.0, gap), float(fy)
      else:
        y = float(self.w.to_car(self.w.s, a.y)[1])
      px, py = self.prev.get(i, (x - (a.v - self.w.v) * DT_MDL, y - a.vy * DT_MDL))
      self.prev[i] = (x, y)
      if -30.0 < x < SENSOR_RANGE_M:
        out.append((i + 1, a.name, x, y, (x - px) / DT_MDL, (y - py) / DT_MDL))
    return out

  def objects(self):
    """The stereoObjects message of this frame, or None when nothing is published."""
    self.hist.append(self._truth())
    if self.active('objects_stop'):
      return None
    objs = self.hist[-1]
    if late := self.active('objects_latency'):
      objs = self.hist[max(len(self.hist) - 1 - int(round(late.value / DT_MDL)), 0)]
    if lost := self.active('objects_dropout'):
      objs = [o for o in objs if self.rng.random() >= lost.value]
    if silent := self.active('side_radar_silent'):
      objs = [o for o in objs if not (abs(o[2]) < 7.0 and o[3] * silent.value > 0.0)]
    if self.noise:
      objs = [(i, n, x * (1.0 + self.rng.gauss(0, self.noise)), y + self.rng.gauss(0, 2.0 * self.noise), vx, vy) for i, n, x, y, vx, vy in objs]
    if self.active('objects_nan'):
      objs = [(i, n, *[math.nan] * 4) for i, n, *_ in objs]
    if self.gridd is not None:
      return self._tracked(objs)
    from exopilot.selfdrive.gridd.gridd import fill_stereo_objects
    msg = self.new('stereoObjects', valid=True)
    fill_stereo_objects(msg.stereoObjects, [{'trackId': i, 'dRel': x, 'yRel': y, 'vRel': vx, 'vyRel': vy, 'confidence': 0.9, 'obstacleType': n}
                                            for i, n, x, y, vx, vy in objs])
    return msg

  def _tracked(self, objs):
    """Raw positions through gridd's production tracker, which supplies ids and velocities."""
    md = self.new('monoDetections', valid=True)
    for d, (_, n, x, y, _vx, _vy) in zip(md.monoDetections.init('detections', len(objs)), objs, strict=True):
      d.className, d.confidence, d.x, d.y, d.cameraSource = n, 0.9, x, y, 'road'
    self.sm_g.update_msgs(self.clock(), [md.as_reader()])
    box = _Outbox()
    self.gridd.tick(self.sm_g, box, new_message=self.new)
    return box.take()

  def side_radars(self):
    """radar2d with one return per corner radar (0 LF, 1 LR, 2 RF, 3 RR); all four are installed (_Params)."""
    msg = self.new('radar2d', valid=True)
    silent = self.active('side_radar_silent')
    for ret, side in zip(msg.radar2d.init('returns', 4), range(4), strict=True):
      ret.side, ret.stale = side, silent is not None and (side < 2) == (silent.value > 0.0)
    return msg

  def grid(self):
    if self.w.sc.barrier is None or self.active('grid_stop'):
      return None
    from exopilot.selfdrive.gridd.fusion_costmap import COST_OBSTACLE, COST_ROAD
    from exopilot.selfdrive.gridd.lazy_bev import BEV_GRID
    from exopilot.selfdrive.gridd.occupancy import fill_grid_objects
    rows, cols = np.indices((BEV_GRID.rows, BEV_GRID.cols))
    fwd, left = BEV_GRID.center(rows, cols)
    _, y = self.w.to_car(self.w.s + fwd[:, 0], np.full(BEV_GRID.rows, self.w.sc.barrier))
    side = math.copysign(1.0, self.w.sc.barrier)
    hit = (left - y[:, None]) * side + BEV_GRID.resolution / 2.0 >= 0.0          # every cell the barrier face reaches into
    msg = self.new('gridObjects', valid=True)
    fill_grid_objects(msg.gridObjects, 0, np.where(hit, 0.95, 0.05), np.where(hit, COST_OBSTACLE, COST_ROAD).astype(np.uint16))
    return msg


def simulate(sc: Scenario, ceiling: int = 0, faults: tuple[Fault, ...] = (), seed: int = 1, noise: float = 0.0,
             tracker: bool = False, trace: list | None = None, world: World | None = None) -> dict:
  """Run one scenario. `ceiling` = DPPMaxMode (0: stand-in policy alone). `world`: another plant with World's interface
  (the MetaDrive 3D test passes one). Returns the metrics."""
  from cereal import messaging
  from exopilot.selfdrive.controls.lib import rule_channel
  from exopilot.selfdrive.controls.lib.grid_corridor import grid_view_from_message
  from exopilot.selfdrive.pathd.object_sources import GriddSource
  from exopilot.selfdrive.pathd.pathd import SharedPathdHost
  from openpilot.selfdrive.controls.lib.drive_helpers import clip_curvature

  now = 0.0

  def limited(a: float) -> float:
    return min(max(a, ACCEL_LIMITS[0]), ACCEL_LIMITS[1])

  def active(kind: str) -> Fault | None:
    return next((f for f in faults if f.kind == kind and f.start <= now < f.end), None)

  if unknown := {f.kind for f in faults} - set(FAULTS):
    raise ValueError(f'unknown faults {unknown}')
  clock = _Clock()
  w = world or World(sc)
  sensors = Sensors(w, active, random.Random(seed), noise, tracker, clock)
  sm_p = sim_submaster(['modelV2', 'carState', 'radarState', 'monoDetections', 'stereoObjects', 'gridObjects', 'radar2d'])
  sm_l, sm_c = sim_submaster(['pathAdjust', 'carState']), sim_submaster(['pathAdjust', 'carState'])
  outbox = _Outbox()
  host = SharedPathdHost(_Params(ceiling), outbox, source=GriddSource(), clock=clock, new_message=messaging.new_message)
  lat, lon = rule_channel.RuleChannelConsumer(), rule_channel.RuleChannelConsumer()

  grid_view, grid_t = None, -math.inf
  desired, accel, p_curv, p_acc = 0.0, 0.0, 0.0, 0.0
  raw_prev = acc_prev = None
  modes: dict[int, int] = {}
  edges = [t for f in faults for t in (f.start, f.end) if math.isfinite(t)]
  m = {'overlap_s': 0.0, 'min_barrier': math.inf, 'min_gap': math.inf, 'min_ttc': math.inf, 'min_side': math.inf, 'max_offset': 0.0,
       'lane_departure': 0.0, 'lat_accel': 0.0, 'lat_jerk': 0.0, 'decel': 0.0, 'curv_step': 0.0, 'accel_step': 0.0,
       'fault_curv_step': 0.0, 'fault_accel_step': 0.0, 'min_speed': sc.speed, 'impact_speed': 0.0}

  for k in range(int(round(sc.seconds / DT_CTRL))):
    now = k * DT_CTRL
    clock.t = 100.0 + now
    near_fault = any(0.0 <= now - t <= 1.0 for t in edges)      # 0.5 s until a dead 20 Hz message stops being alive, plus margin
    pa = None
    cs = messaging.new_message('carState', valid=True)
    cs.carState.vEgo, cs.carState.aEgo, cs.carState.cruiseState.speed = w.v, w.a, sc.speed
    cs.carState.steeringPressed = steering = active('driver_steer') is not None
    cs = cs.as_reader()
    if k % FRAME == 0:
      p_curv, p_acc = stand_in_policy(w, sc.speed)
      frame = [sensors.model(p_curv, p_acc), sensors.objects(), sensors.grid(), sensors.side_radars()]
      sm_p.update_msgs(clock.t, [cs] + [x.as_reader() for x in frame if x is not None])
      if sm_p.updated['gridObjects'] and sm_p.valid['gridObjects']:
        grid_view, grid_t = grid_view_from_message(sm_p['gridObjects']), clock.t
      if not active('pathd_stop'):
        host.tick(sm_p, grid_view=grid_view if clock.t - grid_t < 0.5 else None)     # avoidance.GRID_STALE_TIMEOUT
        msg = outbox.take()
        if active('pathd_invalid'):
          msg.valid = False
        if active('pathd_nan'):
          msg.pathAdjust.ruleCurvature = msg.pathAdjust.ruleAccel = math.nan
        pa = msg.as_reader()
        mode = int(pa.pathAdjust.dppMode)
        modes[mode] = modes.get(mode, 0) + 1
      sm_l.update_msgs(clock.t, [x for x in (cs, pa) if x is not None])
      accel = limited(rule_channel.apply_accel(lon, sm_l, p_acc, DT_MDL))
      p_lim = limited(p_acc)
      if acc_prev is not None:
        step = max(abs(accel - acc_prev[0]) - abs(p_lim - acc_prev[1]), 0.0)       # beyond what the policy itself changed in this frame
        m['accel_step'] = max(m['accel_step'], step)
        if near_fault:
          m['fault_accel_step'] = max(m['fault_accel_step'], step)
      acc_prev = (accel, p_lim)

    sm_c.update_msgs(clock.t, [x for x in (cs, pa) if x is not None])
    raw = rule_channel.apply_curvature(lat, sm_c, p_curv, True, steering, DT_CTRL)
    if raw_prev is not None:
      step = max(abs(raw - raw_prev[0]) - abs(p_curv - raw_prev[1]), 0.0)
      m['curv_step'] = max(m['curv_step'], step)
      if near_fault:
        m['fault_curv_step'] = max(m['fault_curv_step'], step)
    raw_prev = (raw, p_curv)
    desired, _ = clip_curvature(w.v, desired, raw, 0.0)

    before = w.curv
    w.step(desired, accel, now)
    m['lat_accel'] = max(m['lat_accel'], abs(w.v ** 2 * w.curv))
    m['lat_jerk'] = max(m['lat_jerk'], abs(w.v ** 2 * (w.curv - before) / DT_CTRL))
    m['decel'] = max(m['decel'], -w.a)
    m['max_offset'] = max(m['max_offset'], abs(w.e))
    m['lane_departure'] = max(m['lane_departure'], abs(w.e) + EGO_WIDTH / 2.0 - LANE_WIDTH / 2.0)
    m['min_speed'] = min(m['min_speed'], w.v)
    if sc.barrier is not None:
      m['min_barrier'] = min(m['min_barrier'], abs(sc.barrier) - w.e * math.copysign(1.0, sc.barrier) - EGO_WIDTH / 2.0)
    for a in w.actors:
      gap, side = bumper_gap(a, w.s), abs(a.y - w.e) - (a.width + EGO_WIDTH) / 2.0
      if gap == 0.0:
        m['min_side'] = min(m['min_side'], side)
        if side < 0.0:
          if m['overlap_s'] == 0.0:
            m['impact_speed'] = w.v - a.v
          m['overlap_s'] += DT_CTRL
      elif gap > 0.0 and side < 0.0:                       # ahead of us and in our way
        m['min_gap'] = min(m['min_gap'], gap)
        if w.v - a.v > 0.1:
          m['min_ttc'] = min(m['min_ttc'], gap / (w.v - a.v))
    if trace is not None and k % FRAME == 0:
      trace.append({'t': round(now, 2), 'e': w.e, 'v': w.v, 'a': w.a, 'curv': w.curv, 'raw': raw, 'policy_curv': p_curv, 'accel': accel,
                    'policy_accel': p_acc, 'mode': int(sm_c['pathAdjust'].dppMode), 'case': str(sm_c['pathAdjust'].dppCase)})

  out = {key: (None if not math.isfinite(val) else round(val, 5 if 'curv' in key else 2)) for key, val in m.items()}
  return {**out, 'modes': modes, 'final_offset': round(w.e, 2)}


def violations(r: dict) -> list[str]:
  """Which reference limits (LIMITS) this run broke."""
  out = [k for k in ('overlap_s', 'lat_accel', 'lat_jerk', 'decel', 'lane_departure') if r[k] > LIMITS[k] + 1e-6]
  if r['min_barrier'] is not None and r['min_barrier'] < LIMITS['min_barrier']:
    out.append('min_barrier')
  if r['fault_accel_step'] > LIMITS['accel_step']:
    out.append('accel_step')
  return out


CEILINGS = {'policy': 0, 'supervise': 2, 'primary_both': 5}
FAULT_CASES = (            # fault instants are inside the manoeuvre: a nudge is built up by 3 s, a cut-in is being answered at 2 s
  ('cut_in', (Fault('pathd_stop', 2.0), Fault('pathd_invalid', 2.0), Fault('pathd_nan', 2.0), Fault('objects_stop', 2.0), Fault('objects_nan', 2.0),
              Fault('objects_dropout', 0.0, value=0.3), Fault('objects_latency', 0.0, value=0.3), Fault('model_nan', 2.0), Fault('driver_steer', 2.0, 3.0))),
  ('truck_alongside', (Fault('pathd_stop', 3.0), Fault('pathd_invalid', 3.0), Fault('pathd_nan', 3.0), Fault('objects_stop', 3.0),
                       Fault('objects_dropout', 0.0, value=0.3), Fault('model_nan', 3.0), Fault('driver_steer', 3.0, 4.0))),
  ('between_bike_and_truck', (Fault('side_radar_silent', 0.0),)),
  ('bike_and_barrier', (Fault('grid_stop', 3.0),)),
)


def matrix(kappa: float = 0.0025, sides=(1, -1)):
  """(road, side, name, scenario, faults): every scenario on both roads and sides, plus the fault cases on the straight."""
  for road, k in (('straight', 0.0), ('left curve', kappa)):
    for side in sides:
      for name, sc in scenarios(side, k).items():
        yield road, side, name, sc, ()
  for side in sides:
    for name, faults in FAULT_CASES:
      for f in faults:
        value = -side if f.kind == 'side_radar_silent' else f.value     # the truck's side goes silent
        yield 'straight', side, name, scenarios(side)[name], (replace(f, value=value),)


def randomized(n: int, seed: int):
  """Seeded random cut-ins and neighbours: (index, kind, scenario, range noise, dropout probability)."""
  for i in range(n):
    rng = random.Random(seed * 100003 + i)
    side, road = rng.choice((-1, 1)), Road(rng.choice((0.0, 0.0, 0.0025, -0.0025)))
    name = rng.choice(('car', 'car', 'motorcycle', 'truck'))
    if i % 3 == 2:
      kind, sc = 'neighbour', Scenario([_car(name, rng.uniform(-10.0, 45.0), side * rng.uniform(3.4, 3.7), 25.0 + rng.uniform(-2.0, 3.0))], 25.0, road)
    else:
      x = rng.uniform(12.0, 45.0) + (LENGTH[name] + EGO_LENGTH) / 2.0
      kind, sc = 'cut_in', Scenario([_car(name, x, side * rng.uniform(3.2, 3.8), 25.0 + rng.uniform(-8.0, 2.0), cut_start=rng.uniform(0.5, 2.5),
                                          cut_vy=-side * rng.uniform(0.7, 1.8), cut_stop_y=0.0)], 25.0, road)
    yield i, kind, sc, rng.choice((0.0, 0.02, 0.05)), rng.choice((0.0, 0.1, 0.3))


def r157_avoidable(sc: Scenario) -> bool:
  """UN R157 cut-in criterion at the moment the cutting-in body crosses our lane line."""
  a = sc.actors[0]
  t = a.cut_start + max((abs(a.y) - a.width / 2.0 - LANE_WIDTH / 2.0) / abs(a.cut_vy), 0.0)
  closing = sc.speed - a.v
  gap = a.x - (LENGTH[a.name] + EGO_LENGTH) / 2.0 - closing * t
  return gap > 0.0 and (closing <= 0.0 or gap / closing > closing / (2.0 * R157_BRAKE) + R157_DELAY)


def sweep(n: int, seed: int) -> dict:
  """Seeded sweep through gridd's tracker; the same cases for every controller."""
  cases = list(randomized(n, seed))
  out = {'runs': n, 'seed': seed, 'cut_ins': sum(c[1] == 'cut_in' for c in cases),
         'cut_ins_r157_avoidable': sum(c[1] == 'cut_in' and r157_avoidable(c[2]) for c in cases)}
  for name, ceiling in CEILINGS.items():
    ttc, broke = [], {}
    row = {'overlap_runs': 0, 'overlap_runs_r157_avoidable': 0, 'neighbour_slowdowns': 0}
    for i, kind, sc, noise, lost in cases:
      r = simulate(sc, ceiling, (Fault('objects_dropout', 0.0, value=lost),) if lost else (), seed=i, noise=noise, tracker=True)
      for v in violations(r):
        broke[v] = broke.get(v, 0) + 1
      if kind == 'cut_in':
        row['overlap_runs'] += r['overlap_s'] > 0.0
        row['overlap_runs_r157_avoidable'] += r['overlap_s'] > 0.0 and r157_avoidable(sc)
        ttc.append(r['min_ttc'] if r['min_ttc'] is not None else math.inf)
      else:
        row['neighbour_slowdowns'] += r['min_speed'] < 24.0
    out[name] = {**row, 'median_min_ttc': sorted(ttc)[len(ttc) // 2] if ttc else None, 'limit_violations': broke}
  return out


COLUMNS = ('overlap_s', 'min_barrier', 'min_ttc', 'min_gap', 'min_side', 'max_offset', 'lane_departure', 'lat_accel', 'lat_jerk', 'decel', 'min_speed',
           'fault_curv_step', 'fault_accel_step')


def main(argv: list[str]) -> int:
  ap = argparse.ArgumentParser(description='Kinematic closed-loop simulation of the rule channel (not MetaDrive, not hardware).')
  ap.add_argument('--sweep', type=int, metavar='N', help='N seeded random cut-ins/neighbours per controller instead of the fixed matrix')
  ap.add_argument('--seed', type=int, default=7)
  ap.add_argument('--tracker', action='store_true', help="matrix: put gridd's real tracker between the detections and pathd")
  ap.add_argument('--only', help='matrix: only scenarios whose name contains this')
  ap.add_argument('--json', action='store_true', help='matrix: one JSON object per line instead of a table')
  args = ap.parse_args(argv)
  if args.sweep:
    print(json.dumps(sweep(args.sweep, args.seed), indent=2))
    return 0
  if not args.json:
    print('| scenario | road | side | fault | controller | ' + ' | '.join(COLUMNS) + ' | broken limits |')
    print('|---' * (6 + len(COLUMNS)) + '|')
  for road, side, name, sc, faults in matrix():
    if args.only and args.only not in name:
      continue
    for ctrl, ceiling in CEILINGS.items():
      if faults and ceiling == 0:
        continue                                   # the stand-in policy does not use any faulted input
      r = simulate(sc, ceiling, faults, seed=args.seed, tracker=args.tracker)
      row = {'scenario': name, 'road': road, 'side': 'left' if side > 0 else 'right', 'fault': faults[0].kind if faults else 'none', 'controller': ctrl}
      if args.json:
        print(json.dumps({**row, **r, 'broken': violations(r)}))
      else:
        print('| ' + ' | '.join(str(x) for x in (*row.values(), *(r[c] for c in COLUMNS), ' '.join(violations(r)) or '-')) + ' |')
  return 0


if __name__ == "__main__":
  sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Closed-loop toy simulation of the rule-based add-on layer, no vehicle and no MetaDrive needed.

Point-mass ego with a stand-in "policy" (hold set speed, hold lane centre, follow an object once it is in the lane like the
stock lead logic) and scripted traffic, with
the add-ons in the loop: tracker-free ground-truth detections (optional noise), cut-in speed trim,
path selector, tighten-only arbiter, slewed consumers. Reports the worst gap/TTC with the layer OFF
and ON. It checks the control logic and its tuning direction, not the real car: ego dynamics are a
first-order lag on speed and a first-order lag on lateral offset.

  python3 -m exopilot.tools.sim_scenarios
"""
import math
import random
from dataclasses import dataclass

from exopilot.selfdrive.controls.lib.arbiter import Proposal, arbitrate
from exopilot.selfdrive.controls.lib.cutin_speed import CutInSpeed, Obj
from exopilot.selfdrive.controls.lib.path_selector import PathSelector, PObj, build_profile
from exopilot.selfdrive.controls.lib.pathd_consumer import PathAdjustFollower, speed_cap
from exopilot.selfdrive.controls.lib.cutin_speed import PlannedPath
from exopilot.selfdrive.controls.lib.rule_planner import RulePlanner
from exopilot.selfdrive.pathd.nudge_extras import NudgeExtras
from exopilot.selfdrive.pathd.pathd import merge_extras
from exopilot.selfdrive.controls.lib.path_selector import Selection
from exopilot.selfdrive.controls.lib.rule_channel import RuleChannel, RuleChannelConsumer
from types import SimpleNamespace as NS

DT = 0.05
SPEED_TAU_S = 1.2      # ego speed response to a lowered target
LAT_TAU_S = 0.8        # ego lateral response to an offset request
MAX_DECEL = 4.0        # m/s^2, comfortable-to-firm brake limit of the stand-in lead logic
LANE_HALF = 1.75       # lane half width, ego car 1.9 m wide
ROOM = 0.5             # room inside the lane each side the layer may use


@dataclass
class Actor:
  name: str
  x: float            # world forward from ego start (m)
  y: float            # world lateral, left positive (m)
  v: float            # world forward speed (m/s)
  vy: float = 0.0
  width: float = 1.8
  cut_start: float | None = None   # time the lateral move starts
  cut_vy: float = 0.0
  cut_stop_y: float | None = None  # stop moving laterally at this y
  brake_start: float | None = None  # closed_loop_sim only: time the actor starts braking
  brake_decel: float = 0.0


WIDTH = {'car': 1.8, 'truck': 2.5, 'motorcycle': 0.8, 'bicycle': 0.6, 'bus': 2.5}


def lane_line(y: float) -> NS:
  return NS(x=[0.0, 100.0], y=[y, y])


def run(actors: list[Actor], set_speed: float = 25.0, layer: bool = True, seconds: float = 12.0,
        noise: float = 0.0, seed: int = 1, controller: str = 'policy', dropout: float = 0.0) -> dict:
  """controller: 'policy' = stand-in policy (+ the protection layer when `layer`), 'rule' = the rule planner drives accel
  and lateral offset, 'dpp' = the integrated system: stand-in policy + rule channel + DPP mode selection + arbiters, with
  detection dropouts treated as a stale perception (`dropout` = per-frame probability of a lost frame). 'dpp' moves the ego by the
  offset request; it cannot see a wrong curvature. 'bicycle' = the same system through the production message path, its final
  curvature and accel driving a kinematic bicycle (closed_loop_sim); it returns that module's metrics."""
  if controller == 'bicycle':
    from exopilot.tools.closed_loop_sim import Fault, Scenario, simulate
    lost = (Fault('objects_dropout', 0.0, value=dropout),) if dropout else ()
    return simulate(Scenario(actors, set_speed, seconds=seconds), ceiling=5 if layer else 0, faults=lost, seed=seed, noise=noise)
  rng = random.Random(seed)
  ex, ey, ev = 0.0, 0.0, set_speed       # ego world position, lateral offset (left +), speed
  sel = PathSelector()
  rule = RulePlanner()
  cutin = CutInSpeed()
  follower = PathAdjustFollower()
  target_off = 0.0
  channel, consumer = RuleChannel(), RuleChannelConsumer()
  nudges = NudgeExtras(legacy_scale_bug=(controller == 'nudges_legacy'))
  last_pobjs: list = []
  stale_t = 0.0
  modes: dict[int, int] = {}
  mode_changes, last_mode = 0, 0
  min_gap = math.inf
  min_ttc = math.inf
  max_off = 0.0
  min_speed = ev
  hits = 0
  t = 0.0
  while t < seconds:
    for a in actors:
      if a.cut_start is not None and t >= a.cut_start:
        a.vy = a.cut_vy
      a.x += a.v * DT
      a.y += a.vy * DT
      if a.cut_stop_y is not None and ((a.vy > 0 and a.y >= a.cut_stop_y) or (a.vy < 0 and a.y <= a.cut_stop_y)):
        a.y, a.vy = a.cut_stop_y, 0.0
    cap = None
    rule_cmd = None
    dropped = dropout > 0 and rng.random() < dropout
    if controller == 'rule':
      pobjs = []
      for i, a in enumerate(actors):
        if dropped:
          break
        rx, ry = a.x - ex, a.y - ey
        if abs(noise) > 0:
          rx *= 1 + rng.gauss(0, noise)
          ry += rng.gauss(0, noise * 2)
        pobjs.append(PObj(i, a.name, rx, ry, a.v - ev, a.vy, 0.9))
      room_l = max(LANE_HALF - ey - 0.95 - 0.15, 0.0)
      room_r = max(LANE_HALF + ey - 0.95 - 0.15, 0.0)
      rule_cmd = rule.plan(ev, set_speed, PlannedPath([0.0, 100.0], [-ey, -ey]), room_l, room_r, pobjs)
    elif controller in ('eop', 'nudges_legacy'):
      pobjs = []
      for i, a in enumerate(actors):
        if dropped:
          break
        rx, ry = a.x - ex, a.y - ey
        if abs(noise) > 0:
          rx *= 1 + rng.gauss(0, noise)
          ry += rng.gauss(0, noise * 2)
        pobjs.append(PObj(i, a.name, rx, ry, a.v - ev, a.vy, 0.9))
      room_l = max(LANE_HALF - ey - 0.95 - 0.15, 0.0)
      room_r = max(LANE_HALF + ey - 0.95 - 0.15, 0.0)
      model = NS(laneLines=[lane_line(-3.6), lane_line(-(LANE_HALF - ey)), lane_line(LANE_HALF + ey), lane_line(3.6)], laneLineProbs=[0.9] * 4)
      ext = nudges.update(model, pobjs, ev)
      merged = merge_extras(Selection(0.0, 1.0, None, 0.0, 'clear'), (room_l, room_r), ext)
      target_off = merged.offset_m
      cap = ev * merged.speed_factor if merged.speed_factor < 1.0 else None
    elif controller == 'dpp':
      pobjs = []
      for i, a in enumerate(actors):
        if dropped:
          break
        rx, ry = a.x - ex, a.y - ey
        if abs(noise) > 0:
          rx *= 1 + rng.gauss(0, noise)
          ry += rng.gauss(0, noise * 2)
        pobjs.append(PObj(i, a.name, rx, ry, a.v - ev, a.vy, 0.9))
      if dropped:
        stale_t += DT
        pobjs = last_pobjs if stale_t < 0.3 else []       # a short outage coasts on the last tracks, a long one is lost
      else:
        stale_t, last_pobjs = 0.0, pobjs
      room_l = max(LANE_HALF - ey - 0.95 - 0.15, 0.0)
      room_r = max(LANE_HALF + ey - 0.95 - 0.15, 0.0)
      dpp_pobjs, dpp_room = pobjs, (room_l, room_r)
    elif layer:
      objs, pobjs = [], []
      for i, a in enumerate(actors):
        if dropped:
          break
        rx, ry = a.x - ex, a.y - ey
        if abs(noise) > 0:
          rx *= 1 + rng.gauss(0, noise)
          ry += rng.gauss(0, noise * 2)
        rvx, rvy = a.v - ev, a.vy
        objs.append(Obj(i, rx, ry, rvx, rvy, max(0.05 * abs(rx), 0.3), 0.9, a.name))
        pobjs.append(PObj(i, a.name, rx, ry, rvx, rvy, 0.9))
      ci = cutin.update(ev, objs, DT)
      room_l = max(LANE_HALF - ey - 0.95 - 0.15, 0.0) if True else ROOM
      room_r = max(LANE_HALF + ey - 0.95 - 0.15, 0.0)
      s = sel.update(ev, pobjs, None, room_l, room_r)
      offs, caps = build_profile(s, ev, follower.offset)
      props = [Proposal('pathd', follower.update(s.offset_m, True, True, DT), speed_cap(ev, s.speed_factor, True)),
               Proposal('cutin', 0.0, ci.target_speed)]
      arb = arbitrate(props, room_l, room_r)
      target_off, cap = arb.offset_m, arb.speed_cap
    target_speed = min(set_speed, cap) if cap is not None else set_speed
    # stand-in for the stock lead logic: follow the nearest object that is already in our lane (headway 1.4 s + 4 m)
    for a in actors:
      dx, dy = a.x - ex, a.y - ey
      if dx > 0 and abs(dy) < 1.4:
        follow = a.v + 0.35 * (dx - (4.0 + 1.4 * ev))
        target_speed = min(target_speed, max(follow, 0.0))
    if rule_cmd is not None and rule_cmd.valid:
      accel = rule_cmd.accel
      target_off = rule_cmd.offset_m
    else:
      accel = (target_speed - ev) / SPEED_TAU_S
    if controller == 'dpp':
      policy_accel = max((target_speed - ev) / SPEED_TAU_S, -MAX_DECEL)
      model = NS(laneLines=[lane_line(-3.6), lane_line(-(LANE_HALF - ey)), lane_line(LANE_HALF + ey), lane_line(3.6)],
                 laneLineProbs=[0.9, 0.9, 0.9, 0.9], position=NS(x=[0.0, 100.0], y=[ey * 0.0, ey * 0.0]),
                 action=NS(desiredCurvature=0.0, desiredAcceleration=policy_accel))
      out = channel.step(ev, set_speed, model, dpp_pobjs, [], dpp_room, stale_t < 0.3, False, 5, DT)
      accel, src = consumer.accel(out.mode, policy_accel, out.cmd.valid, out.cmd.accel, stale_t < 0.3, False, DT)
      curv, lat_src = consumer.curvature(out.mode, 0.0, out.cmd.valid, out.cmd.curvature, stale_t < 0.3, False, DT)
      target_off = out.cmd.offset_m if lat_src == 'rule' else 0.0
      modes[out.mode] = modes.get(out.mode, 0) + 1
      mode_changes += out.mode != last_mode
      last_mode = out.mode
    ev += max(accel, -MAX_DECEL) * DT
    ey += (target_off - ey) * DT / LAT_TAU_S
    ex += ev * DT
    max_off = max(max_off, abs(ey))
    min_speed = min(min_speed, ev)
    for a in actors:
      dx, dy = a.x - ex, a.y - ey
      lat_gap = abs(dy) - (a.width + 1.9) / 2.0
      if lat_gap < 0.0 and abs(dx) < 4.5:       # bodies overlap laterally and longitudinally
        hits += 1
      if lat_gap < 0.5 and dx > 0:              # in or near our lane ahead
        min_gap = min(min_gap, dx)
        closing = ev - a.v
        if closing > 0.1:
          min_ttc = min(min_ttc, dx / closing)
    t += DT
  extra = {'modes': modes, 'mode_changes': mode_changes} if controller == 'dpp' else {}
  return {**extra, 'layer': layer if controller == 'policy' else controller, 'min_gap_ahead_m': round(min_gap, 1) if math.isfinite(min_gap) else None,
          'min_ttc_s': round(min_ttc, 2) if math.isfinite(min_ttc) else None, 'max_offset_m': round(max_off, 2),
          'min_speed_mps': round(min_speed, 1), 'overlap_steps': hits}


def scenarios() -> dict:
  return {
    'car_cut_in_from_right': lambda: [Actor('car', 20.0, -3.5, 20.0, cut_start=1.0, cut_vy=1.4, cut_stop_y=0.0)],
    'bike_cut_in_from_left': lambda: [Actor('motorcycle', 12.0, 3.0, 22.0, width=0.8, cut_start=1.0, cut_vy=-1.2, cut_stop_y=0.0)],
    'truck_alongside_right': lambda: [Actor('truck', 0.0, -3.0, 25.0, width=2.5)],
    'bike_filtering_alongside': lambda: [Actor('motorcycle', -3.0, -2.0, 26.0, width=0.8)],
    'adjacent_lane_car_steady': lambda: [Actor('car', 15.0, 3.6, 25.0)],
    'car_moving_away': lambda: [Actor('car', 15.0, -2.2, 25.0, cut_start=0.0, cut_vy=-0.8)],
  }


def main() -> None:
  for name, make in scenarios().items():
    off = run(make(), layer=False)
    on = run(make(), layer=True)
    rl = run(make(), controller='rule')
    print(name)
    print('  policy stand-in      :', off)
    print('  + protection layer   :', on)
    print('  rule planner primary :', rl)


if __name__ == "__main__":
  main()

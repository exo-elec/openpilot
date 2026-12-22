"""Tighten-only arbitration of rule-based add-on proposals around the driving policy.

Control style (chosen for pathd, see OBJECT_PROTECTION_STUDY.md section 15): the policy stays the
primary controller; add-ons (pathd, cut-in trim, SOC, RED, ...) are *proposers* that each return a
small bounded Proposal. One arbiter merges them under rules that can only make the car more
conservative:

  speed   : the minimum of all caps (never raises speed)
  lateral : each proposer asks for an offset (m, left positive) inside the lane room it was given.
            Offsets of the same sign do not add up: the largest magnitude wins. Opposite signs
            conflict, and a conflict means NO lateral offset (the policy path) plus the slower speed cap.
  bounds  : the result never exceeds the room on either side, nor MAX_OFFSET_M.

Because the arbiter only sees Proposals, it does not care whether a proposer is a rule, a sampler,
Hybrid A* or a learned model: new proposers plug in without touching controlsd/planner again.
Pure: no cereal, no Params.
"""
import math
from dataclasses import dataclass

MAX_OFFSET_M = 0.6


@dataclass(frozen=True)
class Proposal:
  source: str
  offset_m: float = 0.0               # left positive; 0 = no lateral request
  speed_cap: float | None = None      # m/s, None = no request


@dataclass(frozen=True)
class Arbitrated:
  offset_m: float
  speed_cap: float | None
  conflict: bool
  sources: tuple[str, ...]            # which proposers shaped the result


def arbitrate(proposals: list[Proposal], room_left_m: float, room_right_m: float) -> Arbitrated:
  caps = [max(0.0, p.speed_cap) for p in proposals if p.speed_cap is not None and math.isfinite(p.speed_cap)]
  speed = min(caps) if caps else None
  left = [p for p in proposals if math.isfinite(p.offset_m) and p.offset_m > 0.0]
  right = [p for p in proposals if math.isfinite(p.offset_m) and p.offset_m < 0.0]
  if left and right:
    return Arbitrated(0.0, speed, True, tuple(p.source for p in left + right))
  safe_left = room_left_m if math.isfinite(room_left_m) else 0.0
  safe_right = room_right_m if math.isfinite(room_right_m) else 0.0
  hi = min(max(safe_left, 0.0), MAX_OFFSET_M)
  lo = -min(max(safe_right, 0.0), MAX_OFFSET_M)
  if left:
    win = max(left, key=lambda p: p.offset_m)
    return Arbitrated(min(win.offset_m, hi), speed, False, (win.source,))
  if right:
    win = min(right, key=lambda p: p.offset_m)
    return Arbitrated(max(win.offset_m, lo), speed, False, (win.source,))
  return Arbitrated(0.0, speed, False, tuple(p.source for p in proposals if p.speed_cap is not None and math.isfinite(p.speed_cap)))


EGO_HALF_WIDTH_M = 0.95
LINE_MARGIN_M = 0.15       # keep the tyre this far inside the lane line
MIN_LINE_PROB = 0.5
LOOKAHEAD_IDX = 5          # modelV2 lane line point used for the room (a few metres ahead)


def merge_curvature(red: float, soc: float) -> float:
  """One curvature delta from the road-edge nudge and the offset bias: opposite requests cancel, equal ones do not add up."""
  red = red if math.isfinite(red) else 0.0
  soc = soc if math.isfinite(soc) else 0.0
  if red * soc < 0.0:
    return 0.0
  return red if abs(red) >= abs(soc) else soc


def lane_room(model) -> tuple[float, float]:
  """(room_left, room_right) in metres we may shift inside the lane, from modelV2 lane lines.

  The model is y-RIGHT: the left inner line has negative y, the right inner line positive y.
  Unknown (low probability) lines give zero room on that side: never nudge toward an unseen line.
  """
  try:
    lines, probs = model.laneLines, model.laneLineProbs
    left, right = float(lines[1].y[LOOKAHEAD_IDX]), float(lines[2].y[LOOKAHEAD_IDX])
    prob_left, prob_right = float(probs[1]), float(probs[2])
  except (AttributeError, IndexError, TypeError, ValueError):
    return 0.0, 0.0
  room_left = (max(0.0, -left - EGO_HALF_WIDTH_M - LINE_MARGIN_M)
               if math.isfinite(left) and math.isfinite(prob_left) and prob_left >= MIN_LINE_PROB and left < 0 else 0.0)
  room_right = (max(0.0, right - EGO_HALF_WIDTH_M - LINE_MARGIN_M)
                if math.isfinite(right) and math.isfinite(prob_right) and prob_right >= MIN_LINE_PROB and right > 0 else 0.0)
  return room_left, room_right

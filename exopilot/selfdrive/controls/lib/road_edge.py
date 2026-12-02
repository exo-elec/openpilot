"""Pure modelV2 road-edge gate used by NGP10 lane-change proposals."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class RoadEdgeResult:
  left_blocked: bool
  right_blocked: bool
  left_confidence: float
  right_confidence: float
  valid: bool


def evaluate_road_edges(road_edge_stds, lane_line_probs) -> RoadEdgeResult:
  stds = tuple(float(value) for value in (road_edge_stds or ()))
  probs = tuple(float(value) for value in (lane_line_probs or ()))
  if len(stds) < 2 or len(probs) < 4:
    return RoadEdgeResult(False, False, 0.0, 0.0, False)
  left_confidence = max(0.0, min(1.0, 1.0 - stds[0])) if math.isfinite(stds[0]) else 0.0
  right_confidence = max(0.0, min(1.0, 1.0 - stds[1])) if math.isfinite(stds[1]) else 0.0
  left_prob = probs[0] if math.isfinite(probs[0]) else 1.0
  right_prob = probs[3] if math.isfinite(probs[3]) else 1.0
  left_blocked = left_confidence > 0.35 and left_prob < 0.2
  right_blocked = right_confidence > 0.35 and right_prob < 0.2
  return RoadEdgeResult(left_blocked, right_blocked, left_confidence, right_confidence, True)

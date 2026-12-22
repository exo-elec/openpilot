"""SOC — Smart Offset Control: move a little away from vehicles beside you while staying in the lane.

Basic version, comma-3 inputs only: a vehicle is "beside" when the car's own blind-spot sensor says so, or when the
camera model sees a vehicle in the neighbouring lane just ahead. The offset is a small, slow bias that is only allowed on
the highway, with a well-formed lane (four confident, evenly spaced lane lines) and a threat on exactly one side that has
persisted for a while. It never fights lane centering: it is added to the desired curvature as a tiny bias.
ExoPilot extends it with tracked objects from its own cameras and radar (closing speed, large vehicles) in `pathd`.

Sign: `offset_m` and `curvature_bias` are positive to the LEFT; a threat on the left gives a negative offset.
modelV2 y is right-positive, so model leads are flipped once in `threats_from`. controlsd converts once to openpilot's
right-positive desired curvature by subtracting.
"""
import math
from dataclasses import dataclass

from exopilot.common.speed_zones import HIGHWAY_SPEED_MPS
from exopilot.selfdrive.controls.lib.soc_policy import SOCInput, geometry_valid

ADJACENT_Y_MIN = 1.5  # m, a model lead beyond this lateral distance is in the neighbouring lane
ADJACENT_Y_MAX = 4.5  # m
ADJACENT_X_MAX = 30.0  # m ahead
MIN_LEAD_PROB = 0.5
RAMP_M_PER_S = 0.10  # the offset moves slowly in and out, so neither the start nor the release is a step
DT = 0.05  # s, one model frame
BIAS_PER_METER = 0.002  # 1/m of curvature bias per metre of offset (a 0.2 m offset -> 0.0004 1/m)


@dataclass(frozen=True)
class SOCResult:
  offset_m: float
  active_suggestion: bool
  geometry_valid: bool
  reason: str


def threats_from(carstate, model_v2) -> tuple[bool, bool]:
  """(left_threat, right_threat) from the native blind-spot flags and neighbouring-lane vision leads."""
  left = bool(getattr(carstate, 'leftBlindspot', False))
  right = bool(getattr(carstate, 'rightBlindspot', False))
  for lead in getattr(model_v2, 'leadsV3', ()) or ():
    xs = getattr(lead, 'x', None)
    ys = getattr(lead, 'y', None)
    if not xs or not ys:
      continue
    prob, x0, y0 = float(lead.prob), float(xs[0]), float(ys[0])
    if not (math.isfinite(prob) and math.isfinite(x0) and math.isfinite(y0)):
      continue
    if prob < MIN_LEAD_PROB or not (0.0 < x0 < ADJACENT_X_MAX):
      continue
    y_left = -y0  # modelV2 y is right-positive
    if ADJACENT_Y_MIN < y_left < ADJACENT_Y_MAX:
      left = True
    elif -ADJACENT_Y_MAX < y_left < -ADJACENT_Y_MIN:
      right = True
  return left, right


class SOC:
  OFFSET_M = 0.20

  def __init__(self, confirmation_frames: int = 20):
    self.confirmation_frames = max(1, int(confirmation_frames))
    self._valid_frames = 0
    self._offset = 0.0
    self._last_side = 0

  def reset(self) -> None:
    self._valid_frames = 0
    self._offset = 0.0
    self._last_side = 0

  geometry_valid = staticmethod(geometry_valid)

  def update(self, sample: SOCInput) -> SOCResult:
    geometry_valid = self.geometry_valid(sample)
    one_sided = sample.left_threat != sample.right_threat
    v_ok = math.isfinite(sample.v_ego) and sample.v_ego >= HIGHWAY_SPEED_MPS
    eligible = v_ok and geometry_valid and one_sided
    side = (-1 if sample.left_threat else 1) if eligible else 0
    if not eligible or (self._last_side != 0 and side != self._last_side):
      self._valid_frames = 1 if eligible else 0
    else:
      self._valid_frames += 1
    self._last_side = side
    confirmed = eligible and self._valid_frames >= self.confirmation_frames
    target = (-self.OFFSET_M if sample.left_threat else self.OFFSET_M) if confirmed else 0.0
    step = RAMP_M_PER_S * DT
    self._offset += max(-step, min(step, target - self._offset))
    if abs(self._offset) < 1e-9:
      return SOCResult(0.0, False, geometry_valid, "confirmation_or_gate")
    return SOCResult(self._offset, True, geometry_valid, "one_sided_threat" if confirmed else "releasing")


def curvature_bias(result: SOCResult) -> float:
  """Curvature delta (1/m, positive = left) for the offset."""
  if not result.active_suggestion or not math.isfinite(result.offset_m):
    return 0.0
  return result.offset_m * BIAS_PER_METER

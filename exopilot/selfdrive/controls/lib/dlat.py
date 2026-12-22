"""DLAT - Dynamic Lateral Profile: Laneful/Laneless arbitration from lane-line confidence.

The one DLAT: written and tested here on NGP10 (comma 3) and used unchanged by EOP10, 01M and 02M
(owner 2026-11-12: one implementation per feature, NGP10 first). EOP10's former copy added a path-deviation
trigger that read `predictedPath`, which the v0.10 modelV2 does not have, so it never fired; this module
computes the deviation from `position` and reports it without acting on it.

This module itself has no Params or cereal access -- it converts lane-line
confidence (plus, since 2026-08-25, DLP curve assist's pre-emptive override)
into a stable *suggestion*, replay-testable in isolation. `controlsd.py`
wires that suggestion into `dlatUseLaneless`, which feeds DLON's
lane-confidence trigger and the LCA initiation gate (see
`EOP10_PARITY_CANDIDATES.md`'s Tier 1 DLAT entry) -- "non-controlling" means
no curvature/steering authority, not "unconsumed."
"""

import math
from dataclasses import dataclass
from enum import Enum
from statistics import fmean

# Confidence below this is "unreliable lane lines" -- also reused as a
# one-shot threshold outside the hysteresis arbiter (e.g. desire_helper.py's
# LCA initiation gate), so it's a module constant rather than buried in
# DLAT.__init__'s default argument.
DEFAULT_ENTER_THRESHOLD = 0.40


class DLATSuggestion(Enum):
  LANEFUL = "laneful"
  LANELESS = "laneless"


@dataclass(frozen=True)
class DLATResult:
  """Replay/logging result. ``suggestion`` never selects a control path."""

  suggestion: DLATSuggestion
  lane_confidence: float
  path_confidence: float
  model_confidence: float
  path_deviation: float | None
  road_edge_confidence: float
  curve_detected: bool
  model_valid: bool


class DLAT:
  """Hysteretic lane confidence arbiter; output is non-controlling."""

  def __init__(self, enter_threshold=DEFAULT_ENTER_THRESHOLD, exit_threshold=0.70,
               enter_frames=20, exit_frames=40):
    if not 0.0 <= enter_threshold < exit_threshold <= 1.0:
      raise ValueError("thresholds must satisfy 0 <= enter < exit <= 1")
    self.enter_threshold = enter_threshold
    self.exit_threshold = exit_threshold
    self.enter_frames = enter_frames
    self.exit_frames = exit_frames
    self.suggestion = DLATSuggestion.LANEFUL
    self._low_frames = 0
    self._high_frames = 0

  @staticmethod
  def lane_confidence(lane_line_probs):
    """Weight the two inner lane lines more than the outer lines."""
    probs = list(lane_line_probs or [])
    if len(probs) < 4:
      return 0.5
    p = [float(v) for v in probs[:4]]
    if not all(math.isfinite(v) for v in p):
      return 0.0
    confidence = 0.1 * p[0] + 0.4 * p[1] + 0.4 * p[2] + 0.1 * p[3]
    if not math.isfinite(confidence):
      return 0.0
    return max(0.0, min(1.0, confidence))

  @staticmethod
  def _field(value, name):
    """Read a dotted field from cereal readers, namespaces, or replay dicts."""
    for part in name.split("."):
      if value is None:
        return None
      value = value.get(part) if isinstance(value, dict) else getattr(value, part, None)
    return value

  @classmethod
  def _values(cls, value, name):
    field = cls._field(value, name)
    if field is None:
      return ()
    try:
      return tuple(float(item) for item in field)
    except (TypeError, ValueError):
      return ()

  @staticmethod
  def _confidence_from_stds(stds):
    if not stds:
      return 0.5
    vals = [float(s) for s in stds]
    if not all(math.isfinite(v) for v in vals):
      return 0.0
    mean_std = fmean(abs(v) for v in vals)
    if not math.isfinite(mean_std):
      return 0.0
    return max(0.0, min(1.0, 1.0 / (1.0 + mean_std)))

  @classmethod
  def _path_deviation(cls, model):
    """Compare the v0.10.0 predicted position with the inner-lane center."""
    predicted_y = cls._values(model, "position.y")
    lane_lines = cls._field(model, "laneLines")
    if len(predicted_y) <= 5 or lane_lines is None:
      return None
    try:
      lane_lines = list(lane_lines)
      left_y = cls._values(lane_lines[1], "y")
      right_y = cls._values(lane_lines[2], "y")
    except (IndexError, TypeError):
      return None
    if len(left_y) <= 5 or len(right_y) <= 5:
      return None
    lane_center_y = (left_y[5] + right_y[5]) / 2.0
    return abs(predicted_y[5] - lane_center_y)

  @classmethod
  def _curve_detected(cls, model, v_ego):
    rates = cls._values(model, "orientationRate.z")
    if not rates or v_ego is None or float(v_ego) < 1.0:
      return False
    # The EOP reference uses the fifth model-horizon sample.
    curvature = abs(rates[min(4, len(rates) - 1)]) / float(v_ego)
    return curvature > 0.055

  def update(self, lane_line_probs, force_laneless=False):
    """Update state at model cadence and return a suggestion.

    ``force_laneless`` bypasses the *enter* hysteresis and switches to
    laneless immediately, regardless of the low-confidence frame count --
    this is DLP curve assist's pre-emptive override (EOP10's dlat.py
    ``_predict_curve``/``force_laneless``). It deliberately does NOT affect
    the exit path: EOP10's own ``DLATState.laneless`` branch checks lane
    confidence and elapsed time only, ignoring ``curve_detected`` entirely
    once already in laneless -- so ``_high_frames`` must keep accumulating
    on every call regardless of ``force_laneless``, or a long, well-marked,
    sustained curve (confidence high the whole time, ``curve_detected`` also
    true the whole time) would latch laneless until the curve fully ends,
    which EOP10 does not do.
    """
    confidence = self.lane_confidence(lane_line_probs)
    if confidence < self.enter_threshold:
      self._low_frames += 1
      self._high_frames = 0
    elif confidence > self.exit_threshold:
      self._high_frames += 1
      self._low_frames = 0
    else:
      self._low_frames = 0
      self._high_frames = 0

    if self.suggestion is DLATSuggestion.LANEFUL and (force_laneless or self._low_frames >= self.enter_frames):
      self.suggestion = DLATSuggestion.LANELESS
      self._low_frames = 0
    elif self.suggestion is DLATSuggestion.LANELESS and self._high_frames >= self.exit_frames:
      self.suggestion = DLATSuggestion.LANEFUL
      self._high_frames = 0
    return self.suggestion

  def update_model(self, model, v_ego=None, curve_assist_enabled=True):
    """Adapt a v0.10.0 ``ModelDataV2`` sample into a DLAT result.

    v0.10.0 exposes the laneless path as ``position`` and its uncertainty as
    ``position.yStd``; the EOP prototype's ``predictedPath`` fields do not
    exist in this schema.

    ``curve_assist_enabled`` gates DLP curve assist (matches EOP10's
    ``DLPCurvesEnabled``, default on): when a tight curve is predicted
    from ``orientationRate``, pre-emptively force laneless instead of
    waiting on the ordinary lane-confidence hysteresis. When disabled,
    curve detection is still computed and reported in the result (for
    logging/replay) but never forces a switch -- matches EOP10's
    ``_predict_curve()``, which returns False outright when its own toggle
    is off.
    """
    lane_probs = self._values(model, "laneLineProbs")
    lane_confidence = self.lane_confidence(lane_probs)
    path_stds = self._values(model, "position.yStd")
    path_confidence = self._confidence_from_stds(path_stds)
    road_edge_confidence = self._confidence_from_stds(self._values(model, "roadEdgeStds"))
    mc = 0.6 * lane_confidence + 0.4 * path_confidence
    model_confidence = max(0.0, min(1.0, mc)) if math.isfinite(mc) else 0.0
    model_valid = len(lane_probs) >= 4 and bool(self._values(model, "position.y"))
    curve_detected = self._curve_detected(model, v_ego)
    force_laneless = curve_assist_enabled and curve_detected

    # Missing/partial model data deliberately resolves to the neutral 0.5
    # confidence and therefore cannot push the arbiter into laneless mode
    # (force_laneless can still do so, same as EOP10).
    suggestion = self.update(lane_probs if model_valid else (), force_laneless=force_laneless)
    return DLATResult(
      suggestion=suggestion,
      lane_confidence=lane_confidence,
      path_confidence=path_confidence,
      model_confidence=model_confidence,
      path_deviation=self._path_deviation(model),
      road_edge_confidence=road_edge_confidence,
      curve_detected=curve_detected,
      model_valid=model_valid,
    )

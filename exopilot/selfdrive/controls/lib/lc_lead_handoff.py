"""NGP Lane Change Lead Handoff — pure camera.

During laneChangeStarting, longitudinal MPC switches from tracking the
current-lane lead to the lead in the *target* lane (from modelV2.leadsV3).
This produces human-like gap behavior: the car naturally starts following
whatever it is merging behind, instead of holding the old lane's gap through
the maneuver.

Pure policy, like tja / brsc: no messaging or Params access here.
Enable-gating is the caller's responsibility (see FeatureFlags.LC_LEAD_HANDOFF in
longitudinal_planner.py), so this module stays a plain input/output class.
"""
import math
from dataclasses import dataclass
from typing import Any

from cereal import log
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import DT_MDL
from exopilot.common.speed_zones import URBAN_SPEED_MPS

LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection

# 3-zone speed boundary shared with ALCC: handoff disabled below zone 1 (< 12 m/s)
LANE_CHANGE_SPEED_MIN = URBAN_SPEED_MPS

# Lateral threshold for adjacent lane
ADJACENT_LANE_Y_MIN = 1.5  # m, |y| > 1.5

MIN_LEAD_PROB = 0.5
HANDOFF_PERSISTENCE_S = 1.0
HANDOFF_SMOOTHING_TAU = 0.3


@dataclass
class _LeadProxy:
  """Minimal lead struct compatible with longitudinal_mpc.process_lead()."""
  status: bool
  dRel: float
  yRel: float
  vRel: float
  vLead: float
  vLeadK: float
  aLeadK: float
  aLeadTau: float
  modelProb: float
  fcw: bool = False
  radar: bool = False
  radarTrackId: int = -1


# Mirrors selfdrive.controls.radard.RADAR_TO_CAMERA; the runtime hook passes the
# real value so this policy module never imports a daemon.
DEFAULT_RADAR_TO_CAMERA = 1.52


class LeadHandoff:
  """Pure-camera adjacent-lane lead handoff during a lane change."""

  def __init__(self, radar_to_camera: float = DEFAULT_RADAR_TO_CAMERA):
    self._radar_to_camera = radar_to_camera
    self._active = False
    self._proxy: _LeadProxy | None = None
    self._persist_until = 0.0
    self._last_lc_state = LaneChangeState.off
    self._d_filter = FirstOrderFilter(0.0, HANDOFF_SMOOTHING_TAU, DT_MDL)

  def _pick_adjacent_lead(self, model_v2, direction: int, v_ego: float) -> _LeadProxy | None:
    if model_v2 is None or not math.isfinite(v_ego) or len(model_v2.leadsV3) == 0:
      return None

    picks = []
    for lead in model_v2.leadsV3:
      xs = getattr(lead, 'x', None)
      ys = getattr(lead, 'y', None)
      vs = getattr(lead, 'v', None)
      if not (xs and ys and vs):
        continue
      prob, x0, y0, v0 = float(lead.prob), float(xs[0]), float(ys[0]), float(vs[0])
      if not (math.isfinite(prob) and math.isfinite(x0) and math.isfinite(y0) and math.isfinite(v0)):
        continue
      if prob < MIN_LEAD_PROB:
        continue
      # modelV2 calibrated-frame y is right-positive; radarState yRel is left-positive.
      y = -y0
      x = x0 - self._radar_to_camera
      if x <= 0.0:
        continue
      if direction == LaneChangeDirection.left and y > ADJACENT_LANE_Y_MIN:
        picks.append((x, y, v0, prob, lead))
      elif direction == LaneChangeDirection.right and y < -ADJACENT_LANE_Y_MIN:
        picks.append((x, y, v0, prob, lead))

    if not picks:
      return None

    picks.sort(key=lambda c: c[0])
    x, y, v0, prob, lead = picks[0]
    v_rel = v0 - v_ego
    a_raw = float(lead.a[0]) if getattr(lead, 'a', None) and len(lead.a) > 0 else 0.0
    a_lead = a_raw if math.isfinite(a_raw) else 0.0

    return _LeadProxy(
      status=True,
      dRel=float(x),
      yRel=float(y),
      vRel=float(v_rel),
      vLead=float(v0),
      vLeadK=float(v0),
      aLeadK=a_lead,
      aLeadTau=0.3,
      modelProb=prob,
    )

  def _wrap(self, base_radar, proxy: _LeadProxy):
    """Wrap base radarState so MPC sees proxy as leadOne."""
    class _Wrap:
      def __init__(self, base, lead):
        self._base = base
        self._lead = lead

      @property
      def leadOne(self):
        return self._lead

      @property
      def leadTwo(self):
        if self._base is not None and self._base.leadOne.status:
          return self._base.leadOne
        if self._base is not None and self._base.leadTwo.status:
          return self._base.leadTwo
        return _LeadProxy(status=False, dRel=0.0, yRel=0.0, vRel=0.0,
                          vLead=0.0, vLeadK=0.0, aLeadK=0.0, aLeadTau=0.3, modelProb=0.0)

      def __getattr__(self, name):
        return getattr(self._base, name)

    return _Wrap(base_radar, proxy)

  def update(self, enabled: bool, model_v2, radar_state, lc_state: int, lc_dir: int,
             v_ego: float, now: float) -> Any:
    """
    Returns either the original radar_state or a wrapped version with the
    adjacent lead injected as leadOne.
    """
    if not enabled or not math.isfinite(v_ego) or v_ego < LANE_CHANGE_SPEED_MIN:
      self._active = False
      self._proxy = None
      return radar_state

    # Detect state transitions
    just_started = (
      lc_state == LaneChangeState.laneChangeStarting and
      self._last_lc_state != LaneChangeState.laneChangeStarting
    )
    just_finished = (
      lc_state in (LaneChangeState.off, LaneChangeState.preLaneChange) and
      self._last_lc_state in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing)
    )

    if just_finished:
      self._persist_until = now + HANDOFF_PERSISTENCE_S

    if lc_state == LaneChangeState.laneChangeStarting:
      adjacent = self._pick_adjacent_lead(model_v2, lc_dir, v_ego)
      if adjacent is not None:
        if not self._active or self._proxy is None or just_started:
          self._d_filter.x = adjacent.dRel
          self._proxy = adjacent
        else:
          self._d_filter.update(adjacent.dRel)
          self._proxy = _LeadProxy(
            status=True,
            dRel=float(self._d_filter.x),
            yRel=adjacent.yRel,
            vRel=adjacent.vRel,
            vLead=adjacent.vLead,
            vLeadK=adjacent.vLeadK,
            aLeadK=adjacent.aLeadK,
            aLeadTau=adjacent.aLeadTau,
            modelProb=adjacent.modelProb,
          )
        self._active = True
      else:
        self._active = False
        self._proxy = None

    elif lc_state == LaneChangeState.laneChangeFinishing:
      # Hand back once radar tracks a consistent in-lane lead (not a much farther old-lane lead);
      # otherwise keep updating target-lane kinematics live.
      lead_one = getattr(radar_state, 'leadOne', None) if radar_state is not None else None
      radar_ready = False
      if lead_one is not None and getattr(lead_one, 'status', False):
        r_d = float(getattr(lead_one, 'dRel', float('nan')))
        r_y = float(getattr(lead_one, 'yRel', 0.0))
        if math.isfinite(r_d) and math.isfinite(r_y) and abs(r_y) < ADJACENT_LANE_Y_MIN:
          if self._proxy is None or r_d <= self._d_filter.x + 8.0:
            radar_ready = True
      if radar_ready:
        self._active = False
        self._proxy = None
      else:
        adjacent = self._pick_adjacent_lead(model_v2, lc_dir, v_ego)
        if adjacent is not None:
          if self._proxy is None:
            self._d_filter.x = adjacent.dRel
            self._proxy = adjacent
          else:
            self._d_filter.update(adjacent.dRel)
            self._proxy = _LeadProxy(
              status=True,
              dRel=float(self._d_filter.x),
              yRel=adjacent.yRel,
              vRel=adjacent.vRel,
              vLead=adjacent.vLead,
              vLeadK=adjacent.vLeadK,
              aLeadK=adjacent.aLeadK,
              aLeadTau=adjacent.aLeadTau,
              modelProb=adjacent.modelProb,
            )
          self._active = True
        else:
          self._active = False
          self._proxy = None
    else:
      # NOTE: self._active is cleared unconditionally here, so the return
      # gate below (`self._active and self._proxy is not None`) always takes
      # the plain-passthrough path once lc_state leaves laneChangeStarting/
      # Finishing -- _persist_until/_proxy retention has no effect on what
      # this call returns, only on internal state until the next call.
      # Ported verbatim from EOP10's lc_lead_handoff.py; not changed here to
      # keep behavior identical across branches. Flagging in case a future
      # session wants the persistence window to actually apply.
      self._active = False
      if now > self._persist_until:
        self._proxy = None

    self._last_lc_state = lc_state

    if self._active and self._proxy is not None:
      return self._wrap(radar_state, self._proxy)
    return radar_state

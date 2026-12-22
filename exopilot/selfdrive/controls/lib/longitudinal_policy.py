import math
import numpy as np

from openpilot.common.constants import CV


ADAPTIVE_ACCEL_CITY_SPEED_LIMIT = 13.9  # m/s (~50 km/h)

ACCELERATION_PROFILES = {
  "normal": (1.6, 1.2, 0.8, 0.6),
  "eco": (1.2, 0.9, 0.6, 0.4),
  "sport": (2.0, 1.6, 1.2, 0.8),
}


def acceleration_profile_limit(v_ego: float, profile: str, speed_breakpoints, profiles=ACCELERATION_PROFILES) -> float:
  """Return the interpolated acceleration ceiling for a named profile."""
  values = profiles.get(profile, profiles["normal"])
  return float(np.interp(v_ego, speed_breakpoints, values))


def adaptive_follow_gap(v_ego: float, d_rel: float, v_lead: float, t_follow_base: float,
                       jerk_base: float, stop_distance: float, comfort_brake: float):
  """Return adaptive (time-gap, jerk) overrides from the current lead observation.

  Safety invariants:
  - Non-finite or invalid inputs return (None, None) so NaN never reaches Acados MPC.
  - When closing on a slower lead (v_lead < v_ego), headway is NEVER reduced below t_follow_base
    (instead slightly increased with closing speed, capped at 2.5 s) so stopping margin is preserved.
  - When the lead accelerates away (v_lead > v_ego), any reduction stays above max(1.0 s, 0.75 * t_follow_base).
  """
  vals = (v_ego, d_rel, v_lead, t_follow_base, jerk_base, stop_distance, comfort_brake)
  if not all(math.isfinite(float(v)) for v in vals):
    return None, None
  if t_follow_base <= 0.0 or jerk_base <= 0.0 or d_rel < 0.0 or v_ego < 0.0 or v_lead < 0.0:
    return None, None

  if v_lead > v_ego:
    distance_factor = max(d_rel - (v_ego * t_follow_base), 1.0)
    offset = float(np.clip(stop_distance - v_ego, 1.0, distance_factor))
    t_floor = max(1.0, 0.75 * t_follow_base)
    return max(t_follow_base / offset, t_floor), max(jerk_base / offset, 0.5)

  if v_lead < v_ego:
    closing = v_ego - v_lead
    # Preserve or modestly widen headway when closing on a slower lead; never shrink below t_follow_base.
    extra = min(0.5, 0.04 * max(0.0, closing - max(0.0, comfort_brake)))
    return min(t_follow_base + extra, 2.5), jerk_base

  return None, None


def apply_adaptive_accel_limit(raw_max_accel: float, v_cruise: float, v_ego: float) -> float:
  """Apply the shared low-speed and near-cruise acceleration limits."""
  low_speed_limit = np.interp(v_ego, [0.0, ADAPTIVE_ACCEL_CITY_SPEED_LIMIT / 2, ADAPTIVE_ACCEL_CITY_SPEED_LIMIT],
                              [raw_max_accel / 4, raw_max_accel / 2, raw_max_accel])
  ramp_off = np.interp(v_cruise - v_ego, [0.0, 1.0, 5.0], [0.0, 0.5, raw_max_accel])
  return min(raw_max_accel, low_speed_limit, ramp_off)


def apply_speed_offset_kph(speed_limit_kph: float, offset_kph: float) -> float:
  """Add the shared driver speed offset to a speed expressed in km/h."""
  return speed_limit_kph + offset_kph


def apply_cruise_speed_offset_mps(v_cruise: float, offset_kph: float) -> float:
  """Add a km/h driver offset to a cruise target expressed in m/s."""
  return apply_speed_offset_kph(v_cruise * CV.MS_TO_KPH, offset_kph) * CV.KPH_TO_MS

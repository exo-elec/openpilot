"""
ddsc.py - Driver Distraction Speed Controller (moved verbatim from EOP10; fed by the driver-activity monitor, see exopilot/selfdrive/controls/lib/map_speed.py)

Reads an availability adapter (driverStatus-like fields), vehicle state (carState), and lead car
speed (radarState), then returns a speed CAP for the longitudinal planner.

Boundary: DDSC consumes the shared steering activity adapter; driveractivityd
owns monitoring. This module does not measure gaze or consciousness.

Rules:
- DMS provides a base safe-speed signal (safeSpeedLimitMps > 0 when
too_distracted). DDSC turns that into a traffic-aware CAP.
- Following a lead car: cap = lead_speed * 0.9 (follow with margin)
- Highway with no lead: cap = 80 km/h (don't be a highway hazard)
- Urban with no lead: cap = 60 km/h (standard DMS limit)
- Driver gas-pedal override cancels the cap immediately
- Steering input does NOT cancel the cap
- Returns None when inactive (no limit)
- Gentle deceleration when the cap drops

PROLONGED UNRESPONSIVE MODE (legacy field name unconsciousActive):
- Triggered by the adapter after sustained critical availability; this does not diagnose a medical emergency
- Immediate speed reduction, hazard lights auto-activate
- Follow lead car if present; decelerate to standstill if traffic light/police
- Once at standstill: latch stop, require gas press to resume
- Gas override works for first responders
"""

import math
from typing import cast

from exopilot.common.speed_zones import HIGHWAY_SPEED_MPS

# Base DMS cap when too_distracted (m/s)
DMS_BASE_LIMIT_MPS = 16.67  # 60 km/h

# Highway cap — empty highway, no lead car
HIGHWAY_CAP_MPS = 22.2  # 80 km/h
HIGHWAY_VEGO_THRESHOLD_MPS = HIGHWAY_SPEED_MPS
HIGHWAY_EXIT_THRESHOLD_MPS = 20.0  # < 72 km/h: highway exit (hysteresis band 20–24)

# Lead-car margin — when following, stay within this ratio of lead speed
LEAD_SPEED_RATIO = 0.90

# Absolute minimum — car must keep moving to avoid rear-end collisions
ABSOLUTE_MIN_MPS = 1.0  # ~3.6 km/h — crawling, never stop

# Gentle deceleration when the cap drops — avoids startling driver
DDSC_MAX_DECEL_MPS2 = -1.5  # m/s² (vs normal -3.0 m/s²)

# Unconscious mode: more aggressive deceleration for medical emergencies
UNCONSCIOUS_DECEL_MPS2 = -2.0  # m/s² — still gentle but firm

# Standstill threshold — below this we consider the car stopped
STANDSTILL_THRESHOLD_MPS = 0.3  # ~1 km/h

# Crawl speed during unconscious episode when no lead and no stop signal
UNCONSCIOUS_CRAWL_MPS = 4.17  # 15 km/h — enough to not be rear-ended


class DDSC:
  """Driver Distraction Speed Controller."""

  def __init__(self):
    self._active = False
    self._unconscious = False
    self._v_target: float | None = None
    self._a_limit: float | None = None
    self._standstill_latched = False  # Once stopped in unconscious mode, stay stopped
    self._highway_latched = False     # Hysteresis: stay highway until speed < exit threshold

  def update(self, driver_status, car_state, lead_speed: float | None = None,
             should_stop: bool = False) -> float | None:
    """Compute distraction speed CAP.

    This is a CAP on maximum speed, not a target. The longitudinal planner's
    ACC already handles lead-car following and stopping; DDSC just clamps
    v_cruise so the distracted driver never goes too fast.

    Args:
      driver_status: driverStatus message (or None)
      car_state: carState message (or None)
      lead_speed: Lead car speed in m/s from radar/vision (or None)
      should_stop: True if longitudinal planner wants to stop (traffic light, etc.)

    Returns:
      Speed CAP in m/s, or None if no limit should be applied.
    """
    dms_limit = 0.0
    unconscious_active = False
    if driver_status is not None:
      raw_lim = float(driver_status.safeSpeedLimitMps)
      dms_limit = raw_lim if math.isfinite(raw_lim) else 0.0
      unconscious_active = bool(getattr(driver_status, 'unconsciousActive', False))

    gas_pressed = False
    v_ego = 0.0
    standstill = False
    if car_state is not None:
      gas_pressed = bool(car_state.gasPressed)
      raw_v = float(car_state.vEgo)
      v_ego = max(0.0, raw_v) if math.isfinite(raw_v) else 0.0
      standstill = bool(getattr(car_state, 'standstill', False))

    # Highway hysteresis: latch True at >= 24 m/s, clear below 20 m/s
    if v_ego >= HIGHWAY_VEGO_THRESHOLD_MPS:
      self._highway_latched = True
    elif v_ego < HIGHWAY_EXIT_THRESHOLD_MPS:
      self._highway_latched = False

    # Gas press = conscious intent (first responder or driver recovery)
    # In unconscious mode: gas cancels standstill latch and resumes
    if gas_pressed:
      self._standstill_latched = False

    # No DMS limit or gas override = inactive; also clear any prior standstill latch
    # once awareness recovers so a later mild distraction cannot trigger a sudden 0 m/s stop.
    if dms_limit <= 0.0 or gas_pressed:
      self._standstill_latched = False
      self._active = False
      self._unconscious = False
      self._v_target = None
      self._a_limit = None
      return None

    self._unconscious = unconscious_active

    # Unconscious standstill latch: once stopped, stay stopped until gas
    if unconscious_active and (standstill or v_ego < STANDSTILL_THRESHOLD_MPS):
      self._standstill_latched = True

    if self._standstill_latched:
      self._active = True
      self._v_target = 0.0
      self._a_limit = UNCONSCIOUS_DECEL_MPS2
      return 0.0

    # Traffic-aware CAP: stop & unconscious caps ALWAYS take priority over lead speed,
    # and lead following can only tighten (never raise) the distraction/unconscious cap.
    if should_stop:
      cap = 0.0
    else:
      if unconscious_active:
        # Unconscious mode: crawl to avoid being rear-ended; never exceed crawl behind a fast lead
        base_cap = min(v_ego, UNCONSCIOUS_CRAWL_MPS) if v_ego > 0.0 else UNCONSCIOUS_CRAWL_MPS
      elif self._highway_latched:
        # Empty highway: higher cap so we don't become a stationary hazard
        base_cap = HIGHWAY_CAP_MPS
      else:
        # Urban with no lead: standard DMS cap
        base_cap = DMS_BASE_LIMIT_MPS

      if lead_speed is not None and math.isfinite(float(lead_speed)) and float(lead_speed) > 0.0:
        lead_cap = max(float(lead_speed) * LEAD_SPEED_RATIO, ABSOLUTE_MIN_MPS)
        cap = min(base_cap, lead_cap)
      else:
        cap = base_cap

    self._v_target = cap
    self._a_limit = UNCONSCIOUS_DECEL_MPS2 if unconscious_active else DDSC_MAX_DECEL_MPS2
    self._active = True
    return self._v_target

  @property
  def active(self) -> bool:
    return cast(bool, self._active)

  @property
  def unconscious(self) -> bool:
    return cast(bool, self._unconscious)

  @property
  def standstill_latched(self) -> bool:
    return cast(bool, self._standstill_latched)

  @property
  def v_target(self) -> float | None:
    return self._v_target

  @property
  def a_limit(self) -> float | None:
    """Gentle deceleration limit when the cap drops."""
    return self._a_limit

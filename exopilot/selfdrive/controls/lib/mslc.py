"""MSLC - Map Speed Limit Controller (posted limit from OSM map data or the navigation limit, per-range offsets, confirmation).

Moved from EOP10's `selfdrive/controls/lib/mslc.py` and the SpeedLimitOffset/SpeedLimitConfirmation helpers of `speed_utils.py`,
Configuration is passed in instead of read from Params. Behaviour to know: the limit also applies when the car is far above it (the original
gave up more than 10 km/h over, so a drop from 90 to 60 was ignored); a gas press suspends it for 10 s. The target is a cap: callers take
the minimum with the cruise speed.
Pure: no cereal, no Params.
"""
from __future__ import annotations

import math

MAX_OFFSET_KPH = 30.0
MIN_SPEED_LIMIT_MS = 5.0 / 3.6  # 5 km/h safe lower floor after negative offset

class SpeedLimitOffset:
  """Per-speed-range offset calculator (merged from FrogPilot SLC).

  Replaces global percent+fixed offset with bucket-based offsets that
  vary by posted speed limit. E.g., +5 km/h at 50 km/h, +10 at 120 km/h.
  """

  # Bucket edges in m/s: [0, 29, 49, 59, 79, 99, 119, 140] km/h
  BUCKET_EDGES_MS = [0.0, 8.1, 13.6, 16.4, 21.9, 27.5, 33.1, 38.9]

  def __init__(self, offsets_kph=None):
    self._offsets = [0.0] * (len(self.BUCKET_EDGES_MS) - 1)
    self.set_offsets_kph(offsets_kph or [])

  def set_offsets_kph(self, offsets_kph):
    """Per-bucket offsets in km/h (what the SLCOffset1..7 params hold); missing or invalid entries are 0."""
    for i in range(len(self._offsets)):
      try:
        if i < len(offsets_kph) and offsets_kph[i] is not None:
          val = float(offsets_kph[i])
          val = max(-MAX_OFFSET_KPH, min(MAX_OFFSET_KPH, val)) if math.isfinite(val) else 0.0
          self._offsets[i] = val * (1000.0 / 3600.0)
        else:
          self._offsets[i] = 0.0
      except (ValueError, TypeError):
        self._offsets[i] = 0.0

  def refresh(self, now: float = 0.0):
    pass     # configuration is pushed in with set_offsets_kph

  def get_offset_ms(self, limit_ms: float) -> float:
    """Return offset in m/s for the given speed limit."""
    for i in range(len(self.BUCKET_EDGES_MS) - 1):
      if self.BUCKET_EDGES_MS[i] <= limit_ms < self.BUCKET_EDGES_MS[i + 1]:
        return self._offsets[i]
    return self._offsets[-1] if self._offsets else 0.0


class SpeedLimitConfirmation:
  """Require driver confirmation before applying speed limit changes.

  Merged from FrogPilot speed_limit_controller.py confirmation logic.
  """

  CONFIRMATION_TIMEOUT = 30.0  # seconds before auto-confirm
  MIN_CHANGE_MS = 2.78  # 10 km/h minimum change to trigger confirmation

  def __init__(self):
    self._confirmed_limit_ms: float | None = None
    self._unconfirmed_limit_ms: float | None = None
    self._change_time: float = 0.0
    self._confirmation_lower = False
    self._confirmation_higher = False
    self._last_param_t = 0.0

  def configure(self, confirm_lower: bool, confirm_higher: bool):
    self._confirmation_lower = bool(confirm_lower)
    self._confirmation_higher = bool(confirm_higher)

  def refresh_params(self, params, now: float):
    pass     # configuration is pushed in with configure()

  def update(self, new_limit_ms: float | None, driver_overriding: bool, now: float) -> float | None:
    """Return the speed limit to apply, or None if not confirmed yet."""
    if new_limit_ms is None or not math.isfinite(float(new_limit_ms)) or not math.isfinite(float(now)):
      self._confirmed_limit_ms = None
      self._unconfirmed_limit_ms = None
      return None
    new_limit_ms = float(new_limit_ms)

    if self._confirmed_limit_ms is None:
      self._confirmed_limit_ms = new_limit_ms
      return new_limit_ms

    delta = new_limit_ms - self._confirmed_limit_ms
    if abs(delta) < self.MIN_CHANGE_MS:
      return self._confirmed_limit_ms

    is_lower = delta < 0
    needs_confirm = (is_lower and self._confirmation_lower) or (not is_lower and self._confirmation_higher)

    if not needs_confirm:
      self._confirmed_limit_ms = new_limit_ms
      return new_limit_ms

    # New limit needs confirmation
    if self._unconfirmed_limit_ms != new_limit_ms:
      self._unconfirmed_limit_ms = new_limit_ms
      self._change_time = now

    # Driver override (gas press) acts as confirmation
    if driver_overriding:
      self._confirmed_limit_ms = new_limit_ms
      self._unconfirmed_limit_ms = None
      return new_limit_ms

    # Auto-confirm after timeout
    if now - self._change_time > self.CONFIRMATION_TIMEOUT:
      self._confirmed_limit_ms = new_limit_ms
      self._unconfirmed_limit_ms = None
      return new_limit_ms

    # Not confirmed yet — keep old limit
    return self._confirmed_limit_ms

  def is_unconfirmed(self) -> bool:
    return self._unconfirmed_limit_ms is not None

  def unconfirmed_limit(self) -> float | None:
    return self._unconfirmed_limit_ms




class MSLC:
  STATE_DISABLED = 0
  STATE_NO_DATA = 1
  STATE_ACTIVE = 2
  STATE_OVERRIDDEN = 3

  LOOKAHEAD_DISTANCE = 500
  OVERRIDE_TIMEOUT = 10.0
  TRANSITION_DISTANCE = 300
  ALERT_CHANGE_THRESHOLD_KMH = 10

  def __init__(self, enabled: bool = True, offsets_kph=None, confirm_lower: bool = False, confirm_higher: bool = False):
    self.enabled = enabled
    self.state = self.STATE_DISABLED
    self.current_limit = None
    self.upcoming_limit = None
    self.distance_to_limit = float('inf')
    self.target_speed = None
    self.override_time = 0.0
    self.frame = 0
    self._prev_limit = None
    self._alert_text = ""
    self._prev_alert_text = ""

    self._offset = SpeedLimitOffset(offsets_kph)
    self._confirmation = SpeedLimitConfirmation()
    self._confirmation.configure(confirm_lower, confirm_higher)

  def _calculate_target(self, v_ego_kmh, current_limit, upcoming_limit, distance):
    if current_limit is None:
      return None

    # Per-speed-range offset (m/s), floored to safe positive minimum
    limit_ms = current_limit / 3.6
    offset_ms = self._offset.get_offset_ms(limit_ms)
    target_ms = max(MIN_SPEED_LIMIT_MS, limit_ms + offset_ms)

    # Lookahead: start slowing for upcoming lower limit
    if (upcoming_limit is not None and upcoming_limit < current_limit
        and math.isfinite(distance) and 0.0 <= distance < self.LOOKAHEAD_DISTANCE):
      blend = max(0.0, min(1.0, 1.0 - (distance / self.LOOKAHEAD_DISTANCE)))
      upcoming_ms = max(MIN_SPEED_LIMIT_MS, upcoming_limit / 3.6 + self._offset.get_offset_ms(upcoming_limit / 3.6))
      target_ms = target_ms * (1.0 - blend) + upcoming_ms * blend

    return target_ms * 3.6

  def update(self, limit_ms: float, next_limit_ms: float, next_distance_m: float, v_ego, driver_overriding, t,
             nav_speed_limit_ms: float = 0.0):
    """Limits in m/s as mapd gives them (mapdOut speedLimit / nextSpeedLimit / nextSpeedLimitDistance); 0 = none."""
    self.frame += 1

    if not self.enabled:
      return None, self.STATE_DISABLED

    limit_f = float(limit_ms)
    next_f = float(next_limit_ms)
    dist_f = float(next_distance_m)
    v_f = float(v_ego)
    t_f = float(t)
    nav_f = float(nav_speed_limit_ms)
    if not (math.isfinite(v_f) and math.isfinite(t_f)):
      return None, self.state

    current_limit = round(limit_f * 3.6) if (math.isfinite(limit_f) and limit_f > 0.0) else None
    upcoming_limit, distance = current_limit, float('inf')
    if math.isfinite(next_f) and next_f > 0.0 and math.isfinite(dist_f) and dist_f >= 0.0:
      upcoming_limit, distance = round(next_f * 3.6), dist_f
    if current_limit is None and math.isfinite(nav_f) and nav_f > 0.0:
      current_limit = int(nav_f * 3.6)
      upcoming_limit = current_limit
      distance = float("inf")

    if current_limit is None:
      self.state = self.STATE_NO_DATA
      self.upcoming_limit = None
      self.distance_to_limit = float('inf')
      self._confirmation.update(None, driver_overriding, t_f)
      return None, self.state

    self.current_limit = current_limit
    self.upcoming_limit = upcoming_limit
    self.distance_to_limit = distance

    # Discrete posted limit for confirmation (avoid resetting 30s timer during smooth lookahead blend)
    discrete_ms = max(MIN_SPEED_LIMIT_MS, current_limit / 3.6 + self._offset.get_offset_ms(current_limit / 3.6))

    # If a lower/higher limit is waiting for driver gas confirmation, confirm it before entering override.
    if driver_overriding and self._confirmation.is_unconfirmed():
      self._confirmation.update(discrete_ms, True, t_f)

    if driver_overriding and self.state in (self.STATE_ACTIVE, self.STATE_OVERRIDDEN):
      self.state = self.STATE_OVERRIDDEN
      self.override_time = t_f

    if self.state == self.STATE_OVERRIDDEN and t_f - self.override_time > self.OVERRIDE_TIMEOUT:
      self.state = self.STATE_ACTIVE

    if self.state == self.STATE_OVERRIDDEN:
      return None, self.state
    self.state = self.STATE_ACTIVE

    # Alert on meaningful limit change
    if (self._prev_limit is not None
        and abs(current_limit - self._prev_limit) >= self.ALERT_CHANGE_THRESHOLD_KMH):
      direction = "▼" if current_limit < self._prev_limit else "▲"
      self._alert_text = f"Speed limit {direction} {current_limit} km/h"
      self._prev_alert_text = self._alert_text      # `alert_text` carries the latest change notice for the caller
    self._prev_limit = current_limit

    # Apply confirmation on the discrete posted limit, then blend lookahead if active
    confirmed_discrete = self._confirmation.update(discrete_ms, driver_overriding, t_f)
    if confirmed_discrete is None:
      return None, self.state

    v_ego_kmh = v_f * 3.6
    target_kmh = self._calculate_target(v_ego_kmh, current_limit, upcoming_limit, distance)
    if target_kmh is None:
      return None, self.state

    # If confirmation is holding the previous limit, stay at confirmed_discrete; otherwise apply lookahead blend
    target_ms = min(confirmed_discrete, target_kmh / 3.6) if abs(confirmed_discrete - discrete_ms) < 1e-6 else confirmed_discrete
    self.target_speed = target_ms
    return self.target_speed, self.state

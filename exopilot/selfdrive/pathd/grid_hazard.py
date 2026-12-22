"""Which obstacle cells of gridd's BEV grid on our path need firm braking now.

"critical" makes controlsd brake at `BRAKE_MS2`, so an obstacle is critical exactly when that braking, after the delays below,
is needed to match its speed (or to stop, if it is stopped or oncoming) before reaching it. Nothing here is tuned.

Speeds come from an `ObjectTracker` that runs on the same cells the check calls obstacles, on their near face (what we would hit,
and what stays visible). A speed is used once the filter has settled and only for something a vehicle can be: a wall or guard
rail is seen through a window that moves with us, so its cluster looks like it keeps our speed. Any other obstacle is taken as
stationary. The one allowance is `UNKNOWN_HOLD_S` for a new obstacle to be measured, and that time is part of its distance.

Frames: rows forward, columns left positive; the path is y right positive and is flipped once here.
"""
import numpy as np

from exopilot.selfdrive.pathd.track import ObjectTracker

BRAKE_MS2 = 2.5                 # controlsd.NORMAL_BRAKE_LIMIT_MS2, what "critical" commands
SENSE_S = 0.3                   # oldest stereo gridd accepts (0.2, source_health) + one gridd and one pathd frame
ACTUATOR_S = 0.15               # CarParams.longitudinalActuatorDelay of opendbc's Tesla port
RAMP_S = BRAKE_MS2 / 4.9 / 2.0  # reaching BRAKE_MS2 at the car's jerk limit (4.9 m/s^3) costs half the ramp time
REACTION_S = SENSE_S + ACTUATOR_S + RAMP_S
FRONT_M = 1.52                  # the car's front, ahead of the grid's origin (radard.RADAR_TO_CAMERA)
STANDOFF_M = FRONT_M + 0.5      # one grid cell between the front and the obstacle

OBSTACLE_SCORE = 0.7            # gridd's own OCCUPIED_THRESHOLD; unknown is 0.5
SETTLE_FRAMES = 15              # tracker updates until its speed is within 10 % of a step (0.75 s at 20 Hz)
MISSED_S = 0.25                 # the tracker's 5 missed frames
UNKNOWN_HOLD_S = SETTLE_FRAMES * 0.05 + MISSED_S
MAX_VEHICLE_LENGTH_M = 18.75    # longest road vehicle without a permit (EU 96/53/EC)
MIN_CLOSING_MS = 0.5
TRACK_HALF_WIDTH_M = 5.4        # our lane and the next one, so that a car is measured before it cuts in


def braking_distance(v_ego: float, v_obj: float, extra_s: float = 0.0) -> float:
  """Distance needed so that braking at BRAKE_MS2 avoids an obstacle moving forward at v_obj (negative: oncoming)."""
  closing = v_ego - v_obj
  brake_s = max(v_ego - max(v_obj, 0.0), 0.0) / BRAKE_MS2
  return STANDOFF_M + closing * (REACTION_S + extra_s + brake_s) - 0.5 * BRAKE_MS2 * brake_s ** 2


class GridHazard:
  def __init__(self):
    self._tracker = ObjectTracker()
    self._tracks = []
    self._unknown_since: float | None = None
    self._unknown_last = 0.0

  def reset(self) -> None:
    """The grid is gone: nothing measured on it holds any more."""
    self.__init__()

  @staticmethod
  def _obstacles(view, path_x, path_y, half_width_m: float) -> np.ndarray:
    """Obstacle cells that overlap the strip of this half width around the path."""
    score = np.maximum(view.occupancy, view.cost / view.cost_norm)
    forward = view.origin_y + (np.arange(view.height) + 0.5) * view.resolution
    left = view.origin_x + (np.arange(view.width) + 0.5) * view.resolution
    path_left = -np.interp(forward, path_x, path_y)
    near_path = np.abs(left[None, :] - path_left[:, None]) < half_width_m + view.resolution / 2.0
    return (score >= OBSTACLE_SCORE) & near_path

  def track(self, view, path_x, path_y, dt: float) -> None:
    """Call once per new grid."""
    cells = self._obstacles(view, path_x, path_y, TRACK_HALF_WIDTH_M)
    self._tracks = [t for t in self._tracker.update(cells.astype(np.float32), view.resolution, 0, dt, near_face=True)
                    if t.missed_frames == 0]

  @staticmethod
  def _speed_known(t) -> bool:
    # a near face on the first row continues out of the grid
    return t.age_frames >= SETTLE_FRAMES and t.z_far - t.z_near <= MAX_VEHICLE_LENGTH_M and t.z_near > 0.0

  def check(self, view, path_x, path_y, half_width_m: float, v_ego: float, now: float) -> str | None:
    """The reason to brake now, or None."""
    rows, cols = np.nonzero(self._obstacles(view, path_x, path_y, half_width_m))
    ahead = view.origin_y + (rows + 1) * view.resolution > 0.0
    rows, cols = rows[ahead], cols[ahead]
    dist = np.maximum(view.origin_y + rows * view.resolution, 0.0)
    z, x = (rows + 0.5) * view.resolution, (cols + 0.5) * view.resolution          # the tracker's frame

    unclaimed = np.ones(len(rows), bool)
    hazards = []                                                                   # (distance, object speed, what)
    for t in self._tracks:
      mine = (z >= t.z_near) & (z <= t.z_far) & (x >= t.x_min) & (x <= t.x_max)
      if not mine.any():
        continue
      d = float(dist[mine].min())
      v_obj = v_ego + t.vz
      known = self._speed_known(t)
      if known:
        unclaimed &= ~mine
        if t.z_near + view.origin_y <= 0.0:
          continue                                                                 # beside us: braking does not avoid it
      if -t.vz >= MIN_CLOSING_MS:                                                  # while settling this is a lower bound
        hazards.append((d, v_obj, 'measured'))

    unknown = float(dist[unclaimed].min()) if unclaimed.any() else np.inf
    if v_ego >= MIN_CLOSING_MS and unknown < braking_distance(v_ego, 0.0, UNKNOWN_HOLD_S):
      if self._unknown_since is None:
        self._unknown_since = now
      self._unknown_last = now
      if now - self._unknown_since >= UNKNOWN_HOLD_S:
        hazards.append((unknown, 0.0, 'unknown speed'))
    elif self._unknown_since is not None and now - self._unknown_last > MISSED_S:
      self._unknown_since = None

    for d, v_obj, what in sorted(hazards):
      if d < braking_distance(v_ego, v_obj):
        return f"x={d:.1f} v={v_obj:.1f} {what}"
    return None


def path_ahead(path_x, path_y, plan_x, plan_y) -> np.ndarray:
  """`path_y` (the present curvature, extrapolated) moved onto the model's planned path; past its end the difference is held.

  The present curvature alone runs into the outside of every curve. Without a usable plan the path is returned as it is.
  """
  plan_x, plan_y = np.asarray(plan_x, dtype=float), np.asarray(plan_y, dtype=float)
  if len(plan_x) < 2 or len(plan_x) != len(plan_y) or not (np.isfinite(plan_x).all() and np.isfinite(plan_y).all()):
    return np.asarray(path_y, dtype=float)
  if not np.all(np.diff(plan_x) > 0.0):                          # standing still: the plan has no length
    return np.asarray(path_y, dtype=float)
  difference = plan_y - np.interp(plan_x, path_x, path_y)
  return np.asarray(path_y, dtype=float) + np.interp(path_x, plan_x, difference)


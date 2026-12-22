"""Curve-speed helpers shared by MTSC, VTSC and the map-speed adapter (moved from EOP10's speed_utils / longitudinal_planner).

`calculate_speed_for_curvature`: v = sqrt(a_comfort / kappa), inf below `min_curvature`.
`blend_mtsc_vtsc`: EOP10's MTSC -> VTSC handover (it lived inline in the planner): MTSC alone beyond 200 m, a conservative blend
between 200 and 150 m, VTSC alone inside 150 m; the blend is rate-limited so the target never jumps. Pure.
"""
import math

HANDOVER_START_M = 200.0     # start blending MTSC -> VTSC
HANDOVER_END_M = 150.0       # VTSC takes full control
MAX_BLEND_STEP_MS = 1.5      # m/s per second of rate limit during the handover


def calculate_speed_for_curvature(curvature: float, a_comfort: float, min_curvature: float = 0.001) -> float:
  if not (math.isfinite(curvature) and math.isfinite(a_comfort)) or a_comfort <= 0.0:
    return float('inf')
  if curvature < min_curvature:
    return float('inf')
  return (a_comfort / curvature) ** 0.5


def blend_mtsc_vtsc(mtsc: float | None, vtsc: float | None, distance_m: float, v_cruise: float, prev_both: bool | None,
                    dt: float) -> tuple[float | None, bool]:
  """Return (curve_target, both). `curve_target` is None when neither controller asks for anything; pass `both` back next frame.

  Both active inside the transition zone -> conservative blend, rate-limited relative to the current cruise speed;
  inside 150 m -> min(mtsc, vtsc) when both active or whichever is active (never dropping MTSC when VTSC is off/blind);
  beyond 200 m -> MTSC alone; otherwise the lower active one.
  """
  if mtsc is not None and not math.isfinite(mtsc):
    mtsc = None
  if vtsc is not None and not math.isfinite(vtsc):
    vtsc = None
  both = vtsc is not None and mtsc is not None
  if both and math.isfinite(distance_m) and HANDOVER_END_M <= distance_m <= HANDOVER_START_M:
    blend = min(max((HANDOVER_START_M - distance_m) / (HANDOVER_START_M - HANDOVER_END_M), 0.0), 1.0)
    target = min(mtsc, vtsc * 1.1) if blend < 0.5 else min(vtsc, mtsc * 1.05)
    if prev_both and math.isfinite(v_cruise) and math.isfinite(dt) and dt > 0.0:
      step = MAX_BLEND_STEP_MS * dt
      delta = target - v_cruise
      if abs(delta) > step:
        target = v_cruise + math.copysign(step, delta)
    return target, both
  if vtsc is not None and (mtsc is None or (math.isfinite(distance_m) and distance_m < HANDOVER_END_M)):
    return (min(vtsc, mtsc) if mtsc is not None else vtsc), both
  if mtsc is not None and (not math.isfinite(distance_m) or distance_m >= HANDOVER_START_M):
    return mtsc, both
  active = [t for t in (vtsc, mtsc) if t is not None]
  return (min(active) if active else None), both


EARTH_RADIUS_M = 6371000.0


def _ground_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
  """Distance on the ground (m) between two nearby points (equirectangular: exact enough over a few km)."""
  x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2.0))
  return EARTH_RADIUS_M * math.hypot(x, math.radians(lat2 - lat1))


def curves_from_path(position, path) -> list[tuple[float, float]]:
  """(distance ahead m, |curvature| 1/m) along mapd's path (mapdExtendedOut.path / .position).

  The path can start behind us: it is followed from the point nearest to `position`, and distances add up along it.
  Non-finite coordinates or curvatures are skipped so malformed mapd output cannot poison speed caps.
  """
  lat, lon = float(position.latitude), float(position.longitude)
  if not (math.isfinite(lat) and math.isfinite(lon)):
    return []
  points = []
  for pt in path:
    plat, plon, pk = float(pt.latitude), float(pt.longitude), float(pt.curvature)
    if math.isfinite(plat) and math.isfinite(plon) and math.isfinite(pk):
      points.append((plat, plon, abs(pk)))
  if not points:
    return []
  start = min(range(len(points)), key=lambda i: _ground_m(lat, lon, points[i][0], points[i][1]))
  out, d = [], _ground_m(lat, lon, points[start][0], points[start][1])
  for i in range(start, len(points)):
    if i > start:
      d += _ground_m(points[i - 1][0], points[i - 1][1], points[i][0], points[i][1])
    out.append((d, points[i][2]))
  return out

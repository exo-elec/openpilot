"""Build the `perception.scene` frame NavPilot draws as its 3D "reality view" (owner request 2026-12-30).

Read-only from messages openpilot already publishes; nothing here feeds back into driving.
NavPilot's reader is `navpilot/src/lib/src/protocol/perception_scene_model.dart`; the keys it already
understands (`actors`, `pathCurvature`, `leftLaneProb`, `rightLaneProb`, `leadDistanceM`, `speedLimitKph`)
are kept, and the geometry it does not yet draw is added under new keys (`laneLines`, `roadEdges`, `path`,
`vEgo`, `steeringAngleDeg`). Unknown keys are ignored by the phone, so this is additive.

Frames: every position on the wire is ego-centred metres, x forward and y to the RIGHT (NavPilot's
`yRightM`). modelV2 is already y-right. Every `yRel` and every side/rear camera `y` is y-left, so it is
flipped exactly once here. radar4d azimuth is degrees, + left.
"""
from __future__ import annotations

import math

from exopilot.system.plp.scene_tracks import Measurement, SceneTracker

MAX_ACTORS = 24
POLY_POINTS = 11          # model points kept per line (every 3rd of 33)
CURVATURE_FULL = 0.02     # 1/m that maps to pathCurvature +-1 (a 50 m radius)

_KIND = {'car': 'car', 'truck': 'truck', 'bus': 'truck', 'motorcycle': 'motorcycle', 'bicycle': 'motorcycle',
         'person': 'pedestrian', 'pedestrian': 'pedestrian', 'traffic cone': 'cone', 'cone': 'cone'}


def _f(v: float, nd: int = 2) -> float | None:
  try:
    v = float(v)
  except (TypeError, ValueError):
    return None
  return round(v, nd) if math.isfinite(v) else None


def _poly(xs, ys, step: int) -> list[list[float]]:
  out = []
  for i in range(0, min(len(xs), len(ys)), step):
    x, y = _f(xs[i], 1), _f(ys[i], 2)
    if x is not None and y is not None:
      out.append([x, y])
  return out


def from_model(model) -> dict:
  """Lane lines, road edges, path and lane confidence from modelV2 (already y-right)."""
  out: dict = {}
  lines = list(getattr(model, 'laneLines', []))
  probs = list(getattr(model, 'laneLineProbs', []))
  if lines:
    step = max(1, len(lines[0].x) // POLY_POINTS)
    out['laneLines'] = [_poly(ln.x, ln.y, step) for ln in lines]
    edges = list(getattr(model, 'roadEdges', []))
    out['roadEdges'] = [_poly(e.x, e.y, step) for e in edges]
    pos = getattr(model, 'position', None)
    if pos is not None and len(pos.x):
      out['path'] = _poly(pos.x, pos.y, step)
  if len(probs) >= 3:
    out['leftLaneProb'] = _f(min(max(probs[1], 0.0), 1.0))
    out['rightLaneProb'] = _f(min(max(probs[2], 0.0), 1.0))
  action = getattr(model, 'action', None)
  curv = _f(getattr(action, 'desiredCurvature', float('nan')), 5) if action is not None else None
  if curv is not None:                 # openpilot curvature is + to the right, as NavPilot's scale
    out['pathCurvature'] = _f(max(-1.0, min(1.0, curv / CURVATURE_FULL)), 3)
  return out


def from_radar_state(rs) -> list[dict]:
  actors = []
  for name in ('leadOne', 'leadTwo'):
    ld = getattr(rs, name, None)
    if ld is None or not getattr(ld, 'status', False):
      continue
    x, y = _f(ld.dRel, 1), _f(-ld.yRel, 2)          # yRel is y-left
    if x is not None and y is not None:
      actors.append({'id': name, 'kind': 'car', 'x': x, 'y': y, 'vRel': _f(ld.vRel, 1), 'isLead': name == 'leadOne'})
  return actors


def from_detections(dets, prefix: str) -> list[dict]:
  actors = []
  for d in getattr(dets, 'detections', []):
    x, y = _f(d.x, 1), _f(-d.y, 2)                   # camera road frame is y-left
    if x is None or y is None or (x == 0 and y == 0):
      continue
    actors.append({'id': f'{prefix}{d.trackId}', 'kind': _KIND.get(str(d.className).lower(), 'car'), 'x': x, 'y': y,
                   'vRel': _f(d.vx, 1)})
  return actors


def from_radar4d(r4) -> list[dict]:
  actors = []
  for o in getattr(r4, 'objects', []):
    if getattr(o, 'isStatic', False):
      continue
    rng, az = float(o.rangM), math.radians(float(o.azimuth))
    x, y = _f(rng * math.cos(az), 1), _f(-rng * math.sin(az), 2)   # azimuth + left -> y-right
    if x is not None and y is not None:
      actors.append({'id': f'r{o.trackId}', 'kind': 'car', 'x': x, 'y': y, 'vRel': _f(o.vRel, 1)})
  return actors


LEFT_CORNERS, RIGHT_CORNERS = (0, 2), (1, 3)   # CornerPilot corner numbers (side_units.py)


def side_unknown(radar4d) -> list[str]:
  """Sides with no reporting CornerPilot radar. The phone draws them as unknown, never as clear."""
  if radar4d is None:
    return ['left', 'right']
  live = set(getattr(radar4d, 'bleCorners', []))
  return [side for side, corners in (('left', LEFT_CORNERS), ('right', RIGHT_CORNERS)) if not live.intersection(corners)]


def front_detections(mono) -> list[tuple[float, float, str, tuple]]:
  """Road-camera detections from monod: (x, y-right, COCO class, (u, v, w, h)). Class and colour only."""
  out = []
  for d in getattr(mono, 'detections', []):
    if str(getattr(d, 'cameraSource', 'road')) not in ('road', 'wide_road', 'drivevision_fused'):
      continue
    x, y = _f(d.x, 1), _f(-d.y, 2)
    if x is not None and y is not None and x > 0:
      out.append((x, y, str(d.className), (float(d.u), float(d.v), float(d.w), float(d.h))))
  return out


LIGHT_STATE = {0: 'unknown', 1: 'red', 2: 'yellow', 3: 'green'}   # MonoDetection.trafficLightState ordinals


def traffic_controls(mono) -> dict:
  """Traffic lights and stop signs the road camera sees (monod), for the reality view. Display only."""
  lights, stops = [], []
  for d in getattr(mono, 'detections', []):
    name = str(getattr(d, 'className', '')).lower()
    x, y = _f(d.x, 1), _f(-d.y, 2)
    if x is None or y is None or x <= 0:
      continue
    if name == 'traffic light':
      lights.append({'x': x, 'y': y, 'state': LIGHT_STATE.get(int(getattr(d, 'trafficLightState', 0)), 'unknown'),
                     'confidence': _f(getattr(d, 'trafficLightConfidence', 0.0))})
    elif name == 'stop sign':
      stops.append({'x': x, 'y': y})
  out = {}
  if lights:
    out['trafficLights'] = sorted(lights, key=lambda a: a['x'])[:4]
  if stops:
    out['stopSigns'] = sorted(stops, key=lambda a: a['x'])[:2]
  return out


def build_scene(*, model=None, radar_state=None, side=None, rear=None, radar4d=None, car_state=None,
                compact: bool = False, tracker: SceneTracker | None = None, now: float = 0.0, mono=None,
                traffic: bool = True) -> dict:
  """One scene frame. `compact` (BLE) drops the polylines and keeps the actors and scalars.

  With a `tracker`, actors are stable tracks (front leads and CornerPilot radar; side and rear camera detections
  only confirm). Without one, actors are this frame's leads and radar objects, with no ids kept between frames.
  """
  scene: dict = {}
  if model is not None:
    scene.update(from_model(model))
  leads = from_radar_state(radar_state) if radar_state is not None else []
  lead = next((a for a in leads if a.get('isLead')), None)
  if lead is not None:
    scene['leadDistanceM'] = lead['x']
  radar = from_radar4d(radar4d) if radar4d is not None else []
  if tracker is not None:
    meas = [Measurement(a['x'], a['y'], a.get('vRel') or 0.0, 'car', 'lead', bool(a.get('isLead'))) for a in leads]
    meas += [Measurement(a['x'], a['y'], a.get('vRel') or 0.0, 'car', 'radar') for a in radar]
    confirm = [(a['x'], a['y']) for src in (side, rear) if src is not None for a in from_detections(src, '')]
    tracker.update(now, meas, confirm, front_detections(mono) if mono is not None else [])
    scene['actors'] = tracker.actors(now, MAX_ACTORS)
  else:
    actors = sorted(leads + radar, key=lambda a: a['x'] * a['x'] + a['y'] * a['y'])
    scene['actors'] = actors[:MAX_ACTORS]
  scene['sideUnknown'] = side_unknown(radar4d)
  if traffic and mono is not None:
    scene.update(traffic_controls(mono))
  if car_state is not None:
    scene['vEgo'] = _f(car_state.vEgo, 2)
    scene['steeringAngleDeg'] = _f(car_state.steeringAngleDeg, 1)
  if compact:
    for k in ('laneLines', 'roadEdges', 'path'):
      scene.pop(k, None)
    scene['actors'] = scene['actors'][:8]
  return {k: v for k, v in scene.items() if v is not None}

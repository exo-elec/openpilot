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


def build_scene(*, model=None, radar_state=None, side=None, rear=None, radar4d=None, car_state=None,
                compact: bool = False) -> dict:
  """One scene frame. `compact` (BLE) drops the polylines and keeps the actors and scalars."""
  scene: dict = {}
  if model is not None:
    scene.update(from_model(model))
  actors: list[dict] = []
  if radar_state is not None:
    actors += from_radar_state(radar_state)
    lead = next((a for a in actors if a.get('isLead')), None)
    if lead is not None:
      scene['leadDistanceM'] = lead['x']
  for src, fn in ((side, lambda m: from_detections(m, 's')), (rear, lambda m: from_detections(m, 'b')),
                  (radar4d, from_radar4d)):
    if src is not None:
      actors += fn(src)
  actors.sort(key=lambda a: a['x'] * a['x'] + a['y'] * a['y'])
  scene['actors'] = actors[:MAX_ACTORS]
  if car_state is not None:
    scene['vEgo'] = _f(car_state.vEgo, 2)
    scene['steeringAngleDeg'] = _f(car_state.steeringAngleDeg, 1)
  if compact:
    for k in ('laneLines', 'roadEdges', 'path'):
      scene.pop(k, None)
    scene['actors'] = scene['actors'][:8]
  return {k: v for k, v in scene.items() if v is not None}

"""Tracked camera objects -> cut-in objects for the planner (adapter; the policy is exopilot/selfdrive/controls/lib/cutin_speed.py)."""
from exopilot.selfdrive.controls.lib.cutin_speed import Obj, PlannedPath
from exopilot.selfdrive.controls.lib.object_tracker import measurement_sigma


def _sm_valid(sm, key: str) -> bool:
  valid = getattr(sm, 'valid', None)
  return bool(valid.get(key, False)) if valid is not None else (key in sm)


def _sm_alive(sm, key: str) -> bool:
  alive = getattr(sm, 'alive', None)
  return bool(alive.get(key, False)) if alive is not None else (key in sm)


def cutin_objects(sm) -> tuple[list[Obj], bool]:
  """Return (objects, fresh), preferring gridd's tracked `stereoObjects` over raw `monoDetections`.

  `monod` publishes untracked raw detections (`trackId=0, vx=vy=0`), while `gridd` tracks them
  and publishes velocities (`vRel`, `vyRel`) on `stereoObjects`. Fallback to `monoDetections`
  only when `stereoObjects` is unavailable (e.g., direct mono tests/replays with tracked stubs).
  """
  if _sm_alive(sm, 'stereoObjects') and _sm_valid(sm, 'stereoObjects'):
    objs = []
    for o in sm['stereoObjects'].objects:
      if str(getattr(o, 'obstacleType', '')) == 'trafficLight':
        continue
      d_rel = float(o.dRel)
      objs.append(Obj(
        int(o.trackId), d_rel, float(o.yRel), float(o.vRel), float(getattr(o, 'vyRel', 0.0)),
        measurement_sigma(d_rel)[0], float(o.prob), str(getattr(o, 'className', '')),
      ))
    return objs, True
  fresh = bool(_sm_alive(sm, 'monoDetections') and _sm_valid(sm, 'monoDetections'))
  if not fresh:
    return [], False
  return [Obj(int(d.trackId), float(d.x), float(d.y), float(d.vx), float(d.vy), float(d.sigmaX), float(d.confidence), str(d.className))
          for d in sm['monoDetections'].detections], True


def cutin_path(sm) -> PlannedPath | None:
  """Planned path from modelV2.position. The model is y-RIGHT; flip once to the left-positive car frame."""
  if not _sm_valid(sm, 'modelV2'):
    return None
  pos = sm['modelV2'].position
  if len(pos.x) < 2 or len(pos.y) != len(pos.x):
    return None
  path = PlannedPath(list(pos.x), [-float(v) for v in pos.y])
  return path if path.valid else None

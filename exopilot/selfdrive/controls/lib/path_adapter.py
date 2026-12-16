"""monoDetections / modelV2 -> inputs for the path selector (adapter; policy in exopilot/selfdrive/controls/lib/path_selector.py)."""
from exopilot.selfdrive.controls.lib.arbiter import (
  EGO_HALF_WIDTH_M,
  LINE_MARGIN_M,
  LOOKAHEAD_IDX,
  MIN_LINE_PROB,
  lane_room,
)
from exopilot.selfdrive.controls.lib.path_selector import PObj

__all__ = [
  "EGO_HALF_WIDTH_M",
  "LINE_MARGIN_M",
  "LOOKAHEAD_IDX",
  "MIN_LINE_PROB",
  "lane_room",
  "pobjects",
]


def pobjects(sm) -> tuple[list[PObj], bool]:
  """Return (objects, fresh). Coasting tracks arrive with confidence 0 and are dropped by the selector."""
  fresh = bool(sm.alive.get('monoDetections', False) and sm.valid.get('monoDetections', False))
  if not fresh:
    return [], False
  return [PObj(int(d.trackId), str(d.className), float(d.x), float(d.y), float(d.vx), float(d.vy), float(d.confidence))
          for d in sm['monoDetections'].detections], True

"""Stable vehicle tracks for NavPilot's reality view, including cars beside us (owner request 2026-12-30).

A car keeps one id while it moves from in front of us to beside us and behind (or the other way): the
front leads (radarState, camera plus radar) and the CornerPilot radar objects (radar4d) feed one tracker,
matched by distance after a constant-speed prediction. Positions come from radar and the front leads only.
Side cameras never place a car, because their mounting angles are not known; a side-camera detection on
the same side only marks a nearby radar track as `cameraConfirmed`.

A track that stops getting updates is dropped after STALE_S. A side whose radar is not reporting creates
nothing (the same rule as gridd: a stale side never turns into "clear"); the phone shows that side as
unknown from `sideUnknown`.

Looks (owner, 2026-12-30): NavPilot draws low-poly vehicles, made closer to the real car by what the front
camera saw. While a car is in front of us, the road-camera detector (monod) gives its class and the road frame
its main colour; both stay with the track id after the car moves beside us. COCO classes give car, truck, bus
and motorbike only (no SUV or pickup split).

Display only. Read-only from messages openpilot already publishes; nothing here feeds driving.
Frame: x forward, y to the RIGHT, metres (the same as `perception.scene`).
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

GATE_M = 3.0             # largest jump between a prediction and a new measurement for the same car
STALE_S = 1.0            # no update for this long: drop the track
CONFIRM_X_M = 6.0        # a side-camera detection confirms a radar track within this many metres along x
CONF_HIT, CONF_MISS = 0.25, 0.15
FRONT_GATE_M = 4.0       # a front-camera detection gives its class to the nearest track within this distance
COCO_TO_CLASS = {'car': 'car', 'truck': 'truck', 'bus': 'bus', 'motorcycle': 'motorbike', 'bicycle': 'motorbike'}
COLOURS = ('white', 'silver', 'grey', 'black', 'red', 'orange', 'yellow', 'green', 'blue', 'brown')


def dominant_colour(bgr) -> str:
  """Main colour name of a vehicle crop (numpy uint8 HxWx3, BGR). Centre half only, to skip road and sky."""
  import numpy as np
  h, w = bgr.shape[:2]
  c = bgr[h // 4: max(h // 4 + 1, 3 * h // 4), w // 4: max(w // 4 + 1, 3 * w // 4)].reshape(-1, 3).astype(np.float32)
  b, g, r = c[:, 0], c[:, 1], c[:, 2]
  mx, mn = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
  v, s = mx / 255.0, np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
  chroma = s > 0.35
  if chroma.mean() < 0.3:                      # mostly grey scale
    vm = float(np.median(v))
    return 'white' if vm > 0.78 else 'silver' if vm > 0.55 else 'grey' if vm > 0.28 else 'black'
  rr, gg, bb = r[chroma], g[chroma], b[chroma]
  mxc, mnc = mx[chroma], mn[chroma]
  d = np.maximum(mxc - mnc, 1)
  hue = np.where(mxc == rr, ((gg - bb) / d) % 6, np.where(mxc == gg, (bb - rr) / d + 2, (rr - gg) / d + 4)) * 60
  hm = float(np.median(hue))
  if float(np.median(v[chroma])) < 0.45 and 15 <= hm < 45:
    return 'brown'
  for limit, name in ((15, 'red'), (40, 'orange'), (70, 'yellow'), (170, 'green'), (260, 'blue'), (330, 'blue')):
    if hm < limit:
      return name
  return 'red'


@dataclass
class Measurement:
  x: float
  y: float
  v_rel: float = 0.0
  kind: str = 'car'
  source: str = 'radar'   # 'lead' (front camera + radar) or 'radar' (CornerPilot)
  is_lead: bool = False


@dataclass
class Track:
  id: int
  x: float
  y: float
  v_rel: float
  kind: str
  source: str
  born: float
  last: float
  confidence: float = 0.3
  camera_confirmed: bool = False
  hits: int = 1
  is_lead: bool = False
  cls: str = ''              # from the front camera: car, truck, bus, motorbike
  colour: str = ''           # from the front camera: one of COLOURS
  colour_box: tuple | None = None   # (u, v, w, h) of this frame's front detection, while colour is unknown

  def predict(self, now: float) -> tuple[float, float]:
    return self.x + self.v_rel * (now - self.last), self.y


@dataclass
class SceneTracker:
  tracks: list[Track] = field(default_factory=list)
  _ids: itertools.count = field(default_factory=lambda: itertools.count(1))

  def update(self, now: float, measurements: list[Measurement], side_confirm: list[tuple[float, float]] = (),
             front_dets: list[tuple[float, float, str, tuple]] = ()) -> None:
    """`side_confirm` is (x, y) of side-camera detections: used only to set `camera_confirmed`.
    `front_dets` is (x, y, COCO class, (u, v, w, h)) of road-camera detections: used only for class and colour."""
    free = list(self.tracks)
    for t in self.tracks:
      t.camera_confirmed = False
      t.is_lead = False
      t.colour_box = None
    for m in sorted(measurements, key=lambda m: m.x * m.x + m.y * m.y):
      best, best_d = None, GATE_M
      for t in free:
        px, py = t.predict(now)
        d = math.hypot(px - m.x, py - m.y)
        if d < best_d:
          best, best_d = t, d
      if best is None:
        self.tracks.append(Track(next(self._ids), m.x, m.y, m.v_rel, m.kind, m.source, now, now, is_lead=m.is_lead))
        continue
      free.remove(best)
      best.x, best.y, best.v_rel, best.last, best.source = m.x, m.y, m.v_rel, now, m.source
      if best.kind == 'car' and m.kind != 'car':
        best.kind = m.kind
      best.hits += 1
      best.is_lead = m.is_lead
      best.confidence = min(1.0, best.confidence + CONF_HIT)
    for t in free:
      t.confidence = max(0.0, t.confidence - CONF_MISS)
    self.tracks = [t for t in self.tracks if now - t.last <= STALE_S]
    for fx, fy, coco, box in front_dets:
      cls = COCO_TO_CLASS.get(str(coco).lower())
      near = min(self.tracks, key=lambda t: math.hypot(t.x - fx, t.y - fy), default=None)
      if cls is None or near is None or math.hypot(near.x - fx, near.y - fy) > FRONT_GATE_M:
        continue
      near.cls = cls
      if not near.colour:
        near.colour_box = box
    for cx, cy in side_confirm:
      for t in self.tracks:
        if abs(t.x - cx) <= CONFIRM_X_M and (t.y > 0) == (cy > 0) and abs(t.y) > 1.0:
          t.camera_confirmed = True

  def colour_wanted(self) -> list[tuple[int, tuple]]:
    """Tracks with no colour yet that the front camera sees this frame: (track id, (u, v, w, h) normalised)."""
    return [(t.id, t.colour_box) for t in self.tracks if not t.colour and t.colour_box is not None]

  def set_colour(self, track_id: int, colour: str) -> None:
    for t in self.tracks:
      if t.id == track_id and colour in COLOURS:
        t.colour = colour

  def actors(self, now: float, limit: int = 24) -> list[dict]:
    out = []
    for t in sorted(self.tracks, key=lambda t: t.x * t.x + t.y * t.y)[:limit]:
      out.append({'id': f't{t.id}', 'kind': t.kind, 'x': round(t.x, 1), 'y': round(t.y, 2), 'vRel': round(t.v_rel, 1),
                  'confidence': round(t.confidence, 2), 'ageS': round(now - t.born, 1), 'source': t.source,
                  'cameraConfirmed': t.camera_confirmed, 'isLead': t.is_lead})
      if t.cls:
        out[-1]['class'] = t.cls
        out[-1]['kind'] = 'truck' if t.cls in ('truck', 'bus') else ('motorcycle' if t.cls == 'motorbike' else 'car')
      if t.colour:
        out[-1]['colour'] = t.colour
    return out

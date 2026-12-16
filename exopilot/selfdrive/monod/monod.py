#!/usr/bin/env python3
"""EOP10+ RKNN monod pure sensing, ranging, traffic-light, and capnp serialization helpers.

The live road-camera YOLOv8 daemon on Rockchip EOP10/01M/02M runs on the RKNN NPU in
`exopilot.selfdrive.monod.rknn` (no Tinygrad YOLO runtime). This module holds the pure
geometry, lead-anchored ranging, traffic-light colour, and `MonoDetections` capnp helpers
shared across `rknn.py`, `ground_ranging.py`, offline validation tools, and tests:
  vanishing_point      calibrated horizon/vanishing pixel from `liveCalibration`
  MonoPipeline         SENSING: boxes -> ranged detections (`detect`); `step` adds tracker for tools/tests
  Light / detect_lights  road-camera traffic-light head ranging + lamp colour
  fill_raw_detections  untracked detections -> MonoDetections builder (fed to `gridd`)
  fill_detections      tracked detections -> MonoDetections builder
"""
import math
from dataclasses import dataclass, replace

import numpy as np

from exopilot.selfdrive.controls.lib.detect import TRAFFIC_LIGHT, Box, Letterbox
from exopilot.selfdrive.controls.lib.object_tracker import Measurement, ObjectTracker, Track, measurement_sigma
from exopilot.selfdrive.controls.lib.ranging import LeadAnchoredRanger, RoadCamera

MODEL_SIZE = 640


def vanishing_point(view_from_calib: np.ndarray, K: np.ndarray) -> tuple[float, float]:
  """Pixel (u, v) of the point at infinity straight ahead: vanishing column, horizon row.

  `view_from_calib` is the 3x3 rotation from the calibrated frame (x forward) to the camera view frame.
  """
  d = K @ view_from_calib[:, 0]
  return float(d[0] / d[2]), float(d[1] / d[2])


class MonoPipeline:
  def __init__(self, K: np.ndarray, img_w: int, img_h: int, cam_height: float = 1.22):
    self.K, self.img_w, self.img_h = K, img_w, img_h
    self.ranger = LeadAnchoredRanger(RoadCamera(focal=float(K[0, 0]), cx=float(K[0, 2]), cy=float(K[1, 2]), height_m=cam_height))
    self.tracker = ObjectTracker()
    self.lb = Letterbox.fit(img_w, img_h, MODEL_SIZE)

  def detect(self, boxes: list[Box], leads: list[tuple[float, float]], view_from_calib: np.ndarray,
             cam_height: float | None = None) -> list[Measurement]:
    """SENSING: boxes -> metric detections (ranging + lead-anchored scale). No tracking: that is gridd's job.

    `leads` = [(dRel, yRel)] from radarState, yRel left positive."""
    if cam_height:
      self.ranger.cam = replace(self.ranger.cam, height_m=float(cam_height))
    vp_u, horizon_v = vanishing_point(view_from_calib, self.K)
    ranged = []
    for b in boxes:
      clipped = b.y2 >= self.img_h - 2
      r = self.ranger.range_box(b.name, b.cx, b.y2, b.h, horizon_v, vp_u, clipped)
      if r is not None:
        ranged.append((b, r))
    self.ranger.observe_leads([(b.name, r) for b, r in ranged], leads)
    meas = []
    for b, r in ranged:
      sx, sy = measurement_sigma(r.x)
      # re-range after the scale update so this frame already uses it
      x = r.raw_x * self.ranger.scale(b.name)
      y = r.y * (x / r.x) if r.x else r.y
      meas.append(Measurement(b.name, x, y, sx, sy, b.conf,
                              (b.cx / self.img_w, 0.5 * (b.y1 + b.y2) / self.img_h, b.w / self.img_w, b.h / self.img_h)))
    return meas

  def step(self, boxes: list[Box], leads: list[tuple[float, float]], view_from_calib: np.ndarray,
           dt: float, cam_height: float | None = None) -> list[Track]:
    """detect + track in one call (used by tests and offline tools; the daemon publishes `detect` and gridd tracks)."""
    return self.tracker.update(self.detect(boxes, leads, view_from_calib, cam_height), dt)


@dataclass(frozen=True)
class Light:
  """A traffic-light head seen by the road camera: position from the head size, lamp colour from the crop."""
  x: float
  y: float
  state: int           # 0 unknown, 1 red, 2 yellow, 3 green
  state_conf: float
  conf: float          # detector confidence
  box: tuple           # normalised u, v, w, h


def detect_lights(boxes: list[Box], rgb, focal: float, cx: float, img_w: int, img_h: int) -> list[Light]:
  """SENSING for traffic lights: classify the lamp colour and range the head by its size. Lights are not tracked."""
  from exopilot.selfdrive.controls.lib.traffic_light import classify_rgb, head_position
  out = []
  for b in boxes:
    if b.name != TRAFFIC_LIGHT:
      continue
    pos = head_position(b, focal, cx)
    if pos is None:
      continue
    state, frac = classify_rgb(rgb, (b.x1, b.y1, b.x2, b.y2))
    out.append(Light(pos[0], pos[1], state, frac, b.conf, (b.cx / img_w, 0.5 * (b.y1 + b.y2) / img_h, b.w / img_w, b.h / img_h)))
  return out


def fill_raw_detections(md, meas: list[Measurement], frame_id: int, timestamp_s: float, exec_time: float, lights: list | None = None) -> None:
  """Fill a MonoDetections builder with UNTRACKED detections: position, class, confidence, box, sigma; no id, no velocity.

  Traffic lights follow the road users as extra entries (className 'traffic light', lamp colour in trafficLightState)."""
  lights = lights or []
  md.frameId = frame_id
  md.timestamp = timestamp_s
  md.numTracks = len(meas)
  md.modelExecutionTime = exec_time
  dets = md.init('detections', len(meas) + len(lights))
  for j, lt in enumerate(lights):
    d = dets[len(meas) + j]
    d.trackId = 0
    d.className = TRAFFIC_LIGHT
    d.confidence = float(lt.conf)
    d.cameraSource = 'road'
    d.u, d.v, d.w, d.h = (float(v) for v in lt.box)
    d.x, d.y = float(lt.x), float(lt.y)
    d.distance = float(math.hypot(lt.x, lt.y))
    d.trafficLightState = int(lt.state)
    d.trafficLightConfidence = float(lt.state_conf)
  for i, m in enumerate(meas):
    d = dets[i]
    d.trackId = 0
    d.className = m.name
    d.confidence = float(m.conf)
    d.cameraSource = 'road'
    d.u, d.v, d.w, d.h = (float(v) for v in m.box)
    d.x, d.y = float(m.x), float(m.y)
    d.distance = float(math.hypot(m.x, m.y))
    d.sigmaX, d.sigmaY = float(m.sigma_x), float(m.sigma_y)


def fill_detections(md, tracks: list[Track], frame_id: int, timestamp_s: float, exec_time: float) -> None:
  """Fill a MonoDetections builder. Occluded (coasting) tracks go out with confidence 0 and a growing sigma."""
  md.frameId = frame_id
  md.timestamp = timestamp_s
  md.numTracks = len(tracks)
  md.modelExecutionTime = exec_time
  dets = md.init('detections', len(tracks))
  for i, t in enumerate(tracks):
    d = dets[i]
    d.trackId = t.track_id
    d.className = t.name
    d.confidence = 0.0 if t.occluded else float(t.conf)
    d.cameraSource = 'road'
    d.u, d.v, d.w, d.h = (float(v) for v in t.box)
    d.x, d.y, d.vx, d.vy = t.x, t.y, t.vx, t.vy   # y left positive (yRel convention)
    d.distance = float(math.hypot(t.x, t.y))
    d.sigmaX, d.sigmaY = t.sigma_x, t.sigma_y

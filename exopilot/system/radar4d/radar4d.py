#!/usr/bin/env python3
"""Canonical surround radar4d producer on all Exopilot boards.

BLE radarCornerTracks provides tracked 3D objects without point-cloud shapes.
Optional RK3576 WiFi supplies raw points alongside these tracks. One producer
owns radar4d and its flattened radar2d BSD compatibility view. Forward UART
radar3d remains separate. Confirmed corner poses are required for placement.
"""

import math
import time

import cereal.messaging as messaging
from openpilot.common.realtime import DT_MDL, Priority, Ratekeeper, config_realtime_process
from openpilot.common.core_config import set_daemon_affinity
from openpilot.common.swaglog import cloudlog
from exopilot.system.radar4d.radar4d_points import (
  CornerCloudCache, SOURCE_BLE_POINT, ble_points_to_vehicle, merge_vehicle_points,
)
from openpilot.selfdrive.controls.radar_corner_geometry import load_corner_poses
from openpilot.system.hardware import HARDWARE
from exopilot.selfdrive.controls.lib.radar2d import ground_range
from exopilot.system.radar4d.surround_tracks import surround_tracks

_radar_hal = HARDWARE.hal_import("drivers.radar")   # exopilot's hal, through the one seam
HAL_AVAILABLE = _radar_hal is not None and hasattr(_radar_hal, "RadarCornerReceiver")
RadarCornerReceiver = getattr(_radar_hal, "RadarCornerReceiver", None)

FRAME_RATE_HZ = 20
IDLE_POLL_S = 30.0
RECV_TIMEOUT_S = 0.01       # recv_all() blocks at most this; the Ratekeeper paces
POSE_RELOAD_S = 1.0
POSE_WARN_S = 30.0
# Radar2DReturn.side (0=LF, 1=LR, 2=RF, 3=RR) -> corner ID (0=FL, 1=FR, 2=RL, 3=RR)
_SIDE_TO_CORNER = {0: 0, 1: 2, 2: 1, 3: 3}


def _live_ble_corners(raw, poses) -> set[int]:
  if raw is None or not poses:
    return set()
  out = set()
  for entry in getattr(raw, 'returns', ()):
    if not getattr(entry, 'stale', False):
      corner = _SIDE_TO_CORNER.get(int(entry.side))
      if corner is not None and corner in poses:
        out.add(corner)
  return out


class Radar4DD:
  def __init__(self):
    self.pm = messaging.PubMaster(['radar4d', 'radar2d'])
    self.sm = messaging.SubMaster(['carState', 'livePose', 'radarCornerTracks'])
    self.receiver = None
    self.running = False
    self.cache = CornerCloudCache()
    self._poses = None
    self._pose_t = -POSE_RELOAD_S
    self._pose_warn_t = -POSE_WARN_S

    if not HAL_AVAILABLE or HARDWARE.get_device_type() != "rk3576":
      cloudlog.info("radar4d: hal package not installed -- WiFi point cloud unavailable; BLE surround remains active. " +
                     "Dev PC: pip3 install -e ../exopilot/hal.")
      return
    try:
      self.receiver = RadarCornerReceiver(timeout_s=RECV_TIMEOUT_S)
      self.receiver.open()
    except OSError as e:
      cloudlog.error(f"radar4d: cannot bind UDP {getattr(self.receiver, 'port', '?')}: {e}")
      self.receiver = None

  def _refresh_poses(self, now: float) -> None:
    if now - self._pose_t < POSE_RELOAD_S:
      return
    self._pose_t = now
    self._poses = load_corner_poses(require_confirmed=True)
    if self._poses is None and now - self._pose_warn_t >= POSE_WARN_S:
      cloudlog.warning("radar4d: waiting for a confirmed corner pose")
      self._pose_warn_t = now

  def _publish(self, points, fresh: bool, tracks=(), wifi_corners=(), ble_corners=()) -> None:
    msg = messaging.new_message('radar4d')
    out = msg.radar4d.init('points', len(points))
    for i, p in enumerate(points):
      o = out[i]
      o.trackId = p.track_id
      o.rangM = p.range_m
      o.azimuth = p.azimuth_deg
      o.elevation = p.elevation_deg
      o.vRel = p.v_rel
      o.snrDb = p.snr_db
      o.existenceProb = 1.0 if p.track_id else 0.0
      o.isStatic = p.is_static
      o.dynProp = 0 if p.is_static else 1
      o.aRel = float('nan')
      o.corner = p.corner
      o.source = p.source
    msg.radar4d.objects = list(tracks)
    msg.radar4d.bleCorners = sorted(
      {t['corner'] for t in tracks}
      | {p.corner for p in points if p.source == SOURCE_BLE_POINT}
      | set(ble_corners)
    )
    msg.radar4d.wifiCorners = list(wifi_corners)
    msg.valid = fresh
    self.pm.send('radar4d', msg)

  def _publish_planar(self, raw, now):
    msg = messaging.new_message('radar2d')
    if raw is not None:
      msg.radar2d = raw.as_builder()
      for obj in msg.radar2d.objects:
        obj.rangM = ground_range(obj.rangM, obj.elevationDeg)
        obj.elevationDeg = 0.0
      # Planar BSD compatibility topic carries returns + flattened objects only;
      # BLE compact 4D points are placed into vehicle frame on radar4d.points.
      if hasattr(msg.radar2d, 'points'):
        msg.radar2d.init('points', 0)
    else:
      msg.radar2d.init('returns', 4)
      for side, entry in enumerate(msg.radar2d.returns):
        entry.side = side
        entry.vRel = float('nan')
        entry.stale = True  # no radar data at all: unknown, not clear
    car_fresh = self.sm.valid['carState'] and now - self.sm.recv_time['carState'] <= 0.25
    if car_fresh:
      for entry in msg.radar2d.returns:
        presence = self.sm['carState'].leftBlindspot if entry.side < 2 else self.sm['carState'].rightBlindspot
        entry.present = entry.present or presence
    msg.valid = raw is not None or car_fresh
    self.pm.send('radar2d', msg)

  def run(self):
    self.running = True
    rk = Ratekeeper(FRAME_RATE_HZ, print_delay_threshold=None)
    while self.running:
      self.sm.update(0)
      now = time.monotonic()
      self._refresh_poses(now)
      try:
        if self.receiver is not None:
          self.cache.update(self.receiver.recv_all(), now)
      except OSError as e:
        cloudlog.warning(f"radar4d: UDP receive failed: {e}")
      v_ego_valid = bool(self.sm.valid['carState']) and now - self.sm.recv_time['carState'] <= 0.25
      v_ego = float(self.sm['carState'].vEgo) if v_ego_valid else 0.0
      yaw_rate = 0.0
      if self.sm.valid.get('livePose', False) and now - self.sm.recv_time.get('livePose', 0.0) <= 0.25:
        ang = self.sm['livePose'].angularVelocityDevice
        if getattr(ang, 'valid', False) and math.isfinite(ang.z):
          yaw_rate = -float(ang.z)  # device frame z DOWN -> +left ISO 8855 yaw rate
      wifi_points = self.cache.points(self._poses, v_ego, now, yaw_rate=yaw_rate)
      ble_fresh = self.sm.valid['radarCornerTracks'] and now - self.sm.recv_time['radarCornerTracks'] <= 0.25
      raw = self.sm['radarCornerTracks'] if ble_fresh else None
      tracks = surround_tracks(raw.objects, self._poses) if raw is not None else []
      ble_points = (
        ble_points_to_vehicle(
          getattr(raw, 'points', ()), self._poses, v_ego if v_ego_valid else None, yaw_rate=yaw_rate
        )
        if raw is not None else []
      )
      points = merge_vehicle_points(wifi_points, ble_points)
      wifi_corners = self.cache.fresh_corners(now)
      ble_corners = _live_ble_corners(raw, self._poses)
      self._publish(points, fresh=ble_fresh or bool(wifi_corners), tracks=tracks,
                    wifi_corners=wifi_corners, ble_corners=ble_corners)
      self._publish_planar(raw, now)
      rk.keep_time()

  def stop(self):
    self.running = False
    if self.receiver is not None:
      self.receiver.close()


def main():
  set_daemon_affinity("radar4d")
  config_realtime_process(DT_MDL, Priority.CTRL_LOW)
  daemon = Radar4DD()
  try:
    daemon.run()
  except KeyboardInterrupt:
    daemon.stop()


if __name__ == '__main__':
  main()

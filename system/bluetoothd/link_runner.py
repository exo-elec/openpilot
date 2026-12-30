"""Background loop that keeps the NavPilot Wi-Fi share, the LAN link and the camera-view state current.

Runs in its own thread inside bluetoothd so a slow nmcli call never holds up BLE, radar or telemetry work.
Nothing here touches a driving process. See `exopilot/system/plp/link_share.py` for the rules.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from exopilot.system.plp import lan_tls
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.lan import LanPLP
from exopilot.system.plp.link_share import LAN_TTL_MS, LinkShare, WifiState, new_token

logger = logging.getLogger('bluetoothd.link')

PERIOD_S = 2.0
COLOUR_PERIOD_S = 0.5     # at most 2 colour looks a second, each on one road frame
TOKEN_GRACE_S = 600.0     # a LAN token outlives its BLE session this long, then a reconnect needs BLE again
STATE_RESEND_S = 30.0     # net.wifi_state on change and every 30 s (contract section 4)
OFFER_RESEND_S = LAN_TTL_MS / 1000.0 / 2   # a fresh lan_offer well before the last one's ttlMs runs out


def crop_box(frame, box):
  """Crop a normalised (u centre, v centre, w, h) box from a frame; None when it is too small."""
  fh, fw = frame.shape[:2]
  u, v, bw, bh = box
  x0, x1 = int(max(0.0, u - bw / 2) * fw), int(min(1.0, u + bw / 2) * fw)
  y0, y1 = int(max(0.0, v - bh / 2) * fh), int(min(1.0, v + bh / 2) * fh)
  return frame[y0:y1, x0:x1] if x1 - x0 >= 8 and y1 - y0 >= 8 else None


def scene_route(lan, ble, view: bool, log: bool, have_trips: bool) -> tuple[object | None, object | None, bool]:
  """Where the scene goes: (LAN session, BLE session, record a trip). LAN wins; BLE gets 2 Hz compact frames;
  with the reality view off nothing is sent, but the trip log (its own toggle) still records."""
  if not view:
    lan = ble = None
  if lan is not None:
    ble = None
  return lan, ble, bool(log and have_trips)


class LinkRunner:
  def __init__(self, share: LinkShare, ble_session: Callable[[], object | None], lan_setup: Callable[[object], None],
               lan_hello: Hello, write_link_file: Callable[[str, dict], None] | None = None,
               read_link_file: Callable[[str], dict | None] | None = None, clock: Callable[[], float] = time.monotonic,
               cert_dir: str = lan_tls.CERT_DIR) -> None:
    self.share = share
    self._ble_session = ble_session
    self._write = write_link_file
    self._read = read_link_file
    self.clock = clock
    self._token: bytes | None = None
    self._token_session = None
    self._token_until = 0.0
    self.cert_dir = cert_dir
    self._tls = None              # (SSLContext, certSha256) once the stored pair loads
    self.lan = LanPLP(lan_hello, lambda s: (share.attach(s, 'tcp'), lan_setup(s)), self.token,
                      tls=lambda: self._tls[0] if self._tls else None)
    self._last_ble = None
    self._last_state: WifiState | None = None
    self._last_state_t = -1e9
    self._last_offer: tuple | None = None
    self._last_offer_t = -1e9
    self._last_cam: dict | None = None
    self._running = False
    self._thread: threading.Thread | None = None
    self._scene_thread: threading.Thread | None = None
    self._road_vipc = None
    self.send_scene: Callable[[object, dict], bool] | None = None   # set by bluetoothd (companion.send_perception_scene)
    self.trip_dir: str | None = None                                  # set by bluetoothd to record trips
    self.flags: dict[str, bool] = {}                                 # owner toggles, refreshed every step

  def token(self) -> bytes | None:
    if self._token is not None and self._token_session is None and self.clock() > self._token_until:
      self._token = None
    return self._token

  def _refresh_flags(self) -> None:
    from exopilot.system.plp.link_share import (FLAG_CAMERA_VIEW, FLAG_LAN_LINK, FLAG_REALITY_VIEW, FLAG_TRAFFIC, FLAG_TRIP_LOG,
                                               FLAG_WIFI_SHARE)
    self.flags = {k: bool(self.share.flag(k)) for k in (FLAG_WIFI_SHARE, FLAG_LAN_LINK, FLAG_CAMERA_VIEW, FLAG_REALITY_VIEW,
                                                        FLAG_TRAFFIC, FLAG_TRIP_LOG)}

  def step(self) -> None:
    self._refresh_flags()
    now = self.clock()
    ble = self._ble_session()
    if ble is not self._last_ble:
      self._last_ble = ble          # LinkShare.attach already started a fresh key and offer state for it
      self._last_state = None
      self._last_offer = None
      if ble is not None:
        self._token, self._token_session = new_token(), ble
      elif self._token_session is not None:
        self._token_session, self._token_until = None, now + TOKEN_GRACE_S
    self.share.ensure_key(ble)

    try:
      state = self.share.backend.state()
    except OSError:
      state = WifiState()
    if state != self._last_state or now - self._last_state_t >= STATE_RESEND_S:
      self._last_state, self._last_state_t = state, now
      for s in (ble, self.lan.session):
        self.share.send_wifi_status(s, state)
    self.share.maybe_offer_share(ble, state)

    lan_on = self.flags.get('NavPilotLanLink', True)
    if lan_on and self._tls is None:
      self._tls = lan_tls.ensure_cert(self.cert_dir)       # made once, kept on the device; None if the disk refuses
    serve = lan_on and state.connected and not state.is_hotspot and self._tls is not None
    self.lan.serve_on(state.ip if serve else '')
    token = self.token()
    cert_sha = self._tls[1] if self._tls else ''
    if self._write is not None:
      self._write('lan.json', {'ip': self.lan.bind_addr, 'token': token.hex() if token else '', 'certSha256': cert_sha,
                               'certDir': self.cert_dir, 'camera': self.flags.get('NavPilotCameraView', True)})
    video = bool(self.share.available_cameras) and self.flags.get('NavPilotCameraView', True)
    offer = (id(ble), self.lan.bind_addr, token, cert_sha, video, id(self.share.seal))   # a new seal gets a new offer
    if ble is not None and token is not None and self.lan.bind_addr and \
       (offer != self._last_offer or now - self._last_offer_t >= OFFER_RESEND_S):
      if self.share.send_lan_offer(ble, self.lan.bind_addr, token, video=video, cert_sha256=cert_sha):
        self._last_offer, self._last_offer_t = offer, now

    if self._read is not None and self.share.available_cameras:
      cam = self._read('camera_stream.json')
      if cam is not None and cam != self._last_cam:
        self._last_cam = cam
        for s in (self.lan.session, ble):
          if self.share.send_camera_stream(s, cam):
            break

  def start(self) -> None:
    if self._thread is not None:
      return
    self._running = True
    self._thread = threading.Thread(target=self._loop, daemon=True, name='plp_link')
    self._thread.start()
    if self.send_scene is not None:
      self._scene_thread = threading.Thread(target=self._scene_loop, daemon=True, name='plp_scene')
      self._scene_thread.start()

  def _scene_loop(self) -> None:
    """perception.scene: 20 Hz with lane geometry on the LAN, 2 Hz compact on BLE. Drops, never queues."""
    import cereal.messaging as messaging
    from exopilot.system.plp.scene import build_scene
    from exopilot.system.plp.scene_tracks import SceneTracker, dominant_colour
    tracker = SceneTracker()
    last_colour = 0.0
    services = ['modelV2', 'radarState', 'carState', 'sideDetections', 'rearDetections', 'radar4d', 'monoDetections']
    sm = messaging.SubMaster(services, ignore_alive=services, ignore_valid=services)
    last_ble = 0.0
    from exopilot.system.plp.link_share import FLAG_REALITY_VIEW, FLAG_TRAFFIC, FLAG_TRIP_LOG
    from exopilot.system.plp.trip_log import TripLog
    trips = TripLog(self.trip_dir) if self.trip_dir else None
    while self._running:
      t0 = self.clock()
      traffic = self.flags.get(FLAG_TRAFFIC, True)
      lan, ble, log = scene_route(self.lan.session, self._ble_session(), self.flags.get(FLAG_REALITY_VIEW, True),
                                  self.flags.get(FLAG_TRIP_LOG, True), trips is not None)
      if lan is None and ble is None and not log:
        if trips is not None:
          trips.close()
        time.sleep(0.5)
        continue
      sm.update(0)
      def fresh(name: str):
        return sm[name] if sm.recv_frame[name] > 0 and sm.alive[name] else None
      try:
        cs = fresh('carState')
        if cs is None:                 # offroad (or carState gone): nothing to show or record
          if trips is not None:
            trips.close()
          time.sleep(0.2)
          continue
        scene = build_scene(model=fresh('modelV2'), radar_state=fresh('radarState'), side=fresh('sideDetections'),
                            rear=fresh('rearDetections'), radar4d=fresh('radar4d'), car_state=cs,
                            tracker=tracker, now=t0, mono=fresh('monoDetections'), traffic=traffic)
        if lan is not None:
          self.send_scene(lan, scene)
        elif ble is not None and t0 - last_ble >= 0.5:
          last_ble = t0
          compact = {k: v for k, v in scene.items() if k not in ('laneLines', 'roadEdges', 'path')}
          compact['actors'] = compact.get('actors', [])[:8]
          self.send_scene(ble, compact)
        if log and trips is not None:
          trips.add(scene)
        elif trips is not None:
          trips.close()
        wanted = tracker.colour_wanted()
        if wanted and t0 - last_colour >= COLOUR_PERIOD_S:
          last_colour = t0
          road = self._road_frame()
          if road is not None:
            for tid, box in wanted[:2]:
              crop = crop_box(road, box)
              if crop is not None:
                tracker.set_colour(tid, dominant_colour(crop))
      except Exception:
        logger.exception('scene frame failed')
      time.sleep(max(0.0, 0.05 - (self.clock() - t0)))
    if trips is not None:
      trips.close()

  def _road_frame(self):
    """Latest road frame as BGR, half size, for vehicle colours. None when v4l2d is not serving."""
    import cv2
    import numpy as np
    from msgq.visionipc import VisionIpcClient, VisionStreamType
    if self._road_vipc is None:
      c = VisionIpcClient('v4l2d', VisionStreamType.VISION_STREAM_ROAD, True)
      if not c.connect(False):
        return None
      self._road_vipc = c
    c = self._road_vipc
    buf = c.recv(timeout_ms=10)
    if buf is None:
      return None
    h, w, stride = c.height, c.width, getattr(buf, 'stride', c.width)
    yuv = np.frombuffer(buf.data, dtype=np.uint8)[:stride * h * 3 // 2].reshape((h * 3 // 2, stride))[:, :w]
    return cv2.cvtColor(np.ascontiguousarray(yuv), cv2.COLOR_YUV2BGR_NV12)

  def _loop(self) -> None:
    while self._running:
      try:
        self.step()
      except Exception:
        logger.exception('link runner step failed')    # the step never handles a secret in its messages
      time.sleep(PERIOD_S)

  def stop(self) -> None:
    self._running = False
    self.lan.stop()
    if self._scene_thread is not None:
      self._scene_thread.join(timeout=3.0)
      self._scene_thread = None
    if self._thread is not None:
      self._thread.join(timeout=3.0)
      self._thread = None

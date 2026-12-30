#!/usr/bin/env python3
"""camstreamd: show a side or rear camera on NavPilot over the Wi-Fi LAN (owner request 2026-12-30).

When the left or right blinker is on, the matching side camera streams; in reverse, the rear camera.
NavPilot can also ask for a view (`perception.camera_request`, side cameras only while parked).

Kept away from driving: its own low-priority process (nice 19, little cores), reads frames uvcd already
publishes (no camera of its own), never blocks: at most one frame is in flight, and a frame the socket
cannot take right away is dropped. It never publishes anything openpilot drives on.

Wire (TLS, VIDEO_PORT, bound to the Wi-Fi address, the same pinned certificate as the PLP port; NavPilot
contract WIFI_SHARE_AND_LAN_LINK.md sections 5 and 6): inside TLS the phone sends the 16-byte LAN token first, then
reads frames, each a 16-byte header `EOPV`, camera u8, flags u8 (bit 0 keyframe), u16 0, pts_ms u32,
length u32, then the payload.
Camera ids: 0 side_left, 1 side_right, 2 rear, 3 road, 4 wide_road, 5 stereo_left, 6 stereo_right.
A `front` request sends the front cameras (road, wide, stereo pair) in turn, one per frame, for NavPilot's reality
view. Side and rear never go into it (owner, 2026-12-30: their mounting angles are not known).
Codec: MJPEG on this branch (every frame is a keyframe). H.264 from the
RK3588 hardware encoder is the next step and needs a board test.

Link files (written by bluetoothd, directory LINK_DIR, 0700, files 0600):
  lan.json             {"ip", "token", "certSha256", "certDir", "camera"}   where to listen, the token to require
                                                and the TLS pair bluetoothd made (camstreamd only loads it)
  camera_request.json  {"camera", "on", "t"}    a view NavPilot asked for
  camera_stream.json   {...}                    what we stream now; bluetoothd forwards it to NavPilot
"""
from __future__ import annotations

import json
import os
import select
import socket
import struct
import time

from exopilot.system.plp import lan_tls
from exopilot.system.plp.lan import read_token, token_ok
from exopilot.system.plp.link_share import CAMERAS, FRONT, FRONT_CAMERAS, VIDEO_PORT

LINK_DIR = os.environ.get('EOP_LINK_DIR', '/dev/shm/eop_link')
MAGIC = b'EOPV'
HEADER = struct.Struct('<4sBBHII')
CAMERA_ID = {name: i for i, name in enumerate(CAMERAS)}
HOLD_S = 2.0                  # keep the view this long after the trigger ends
REQUEST_TTL_S = 120.0         # a manual view ends by itself
WIDTH, HEIGHT, FPS = 640, 360, 15
JPEG_QUALITY = 60


def pack_frame(camera: str, pts_ms: int, payload: bytes, keyframe: bool = True) -> bytes:
  return HEADER.pack(MAGIC, CAMERA_ID[camera], 1 if keyframe else 0, 0, pts_ms & 0xFFFFFFFF, len(payload)) + payload


def unpack_header(raw: bytes) -> tuple[str, bool, int, int]:
  magic, cam, flags, _r, pts, length = HEADER.unpack(raw[:HEADER.size])
  if magic != MAGIC:
    raise ValueError('bad magic')
  return CAMERAS[cam], bool(flags & 1), pts, length


def front_order(available: tuple[str, ...], tick: int) -> str | None:
  """Reality view: the front cameras, one per frame in turn, so the load stays that of one stream."""
  front = [c for c in FRONT_CAMERAS if c in available]
  return front[tick % len(front)] if front else None


class Trigger:
  """Which camera to show, from blinkers, gear and a manual request. Pure, so it is tested on the host."""

  def __init__(self, available: tuple[str, ...]) -> None:
    self.available = available
    self.camera: str | None = None
    self.reason = ''
    self._hold_until = 0.0

  def update(self, now: float, left: bool, right: bool, reverse: bool, request: tuple[str, bool, float] | None) -> tuple[str | None, str]:
    want, reason = None, ''
    if reverse and 'rear' in self.available:
      want, reason = 'rear', 'reverse'
    elif left and not right and 'side_left' in self.available:
      want, reason = 'side_left', 'blinker'
    elif right and not left and 'side_right' in self.available:
      want, reason = 'side_right', 'blinker'
    elif request is not None and request[1] and now - request[2] < REQUEST_TTL_S and request[0] == FRONT and any(c in self.available for c in FRONT_CAMERAS):
      want, reason = FRONT, 'request'
    elif request is not None and request[1] and now - request[2] < REQUEST_TTL_S and request[0] in self.available:
      want, reason = request[0], 'request'
    if want is not None:
      self.camera, self.reason, self._hold_until = want, reason, now + HOLD_S
    elif self.camera is not None and (now >= self._hold_until or (request is not None and not request[1] and self.reason == 'request')):
      self.camera, self.reason = None, ''
    return self.camera, self.reason


def read_json(name: str) -> dict | None:
  try:
    with open(os.path.join(LINK_DIR, name)) as f:
      d = json.load(f)
    return d if isinstance(d, dict) else None
  except (OSError, ValueError):
    return None


def write_json(name: str, body: dict) -> None:
  os.makedirs(LINK_DIR, mode=0o700, exist_ok=True)
  path = os.path.join(LINK_DIR, name)
  tmp = path + '.tmp'
  fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
  with os.fdopen(fd, 'w') as f:
    json.dump(body, f)
  os.replace(tmp, path)


def send_or_drop(sock: socket.socket, data: bytes) -> bool:
  """Send a whole frame only if the socket can take it now; otherwise drop it (never queue)."""
  _, writable, _ = select.select([], [sock], [], 0)
  if not writable:
    return False
  sock.settimeout(0.2)
  sock.sendall(data)
  return True


class CamStreamD:
  def __init__(self) -> None:
    from openpilot.common.params import Params
    from openpilot.system.hardware import HARDWARE
    params = Params()
    available = []
    if params.get_bool('SideCamerasEnabled') and getattr(HARDWARE, 'has_side_cameras', lambda: False)():
      available += ['side_left', 'side_right']
    if params.get_bool('RearCameraEnabled') and getattr(HARDWARE, 'has_rear_camera', lambda: False)():
      available.append('rear')
    available += ['road', 'wide_road', 'stereo_left', 'stereo_right']     # v4l2d on every ExoPilot board
    self.trigger = Trigger(tuple(available))
    self.listener: socket.socket | None = None
    self.bound = ''
    self.client: socket.socket | None = None
    self.vipc: dict = {}
    self.tls = None                # SSLContext for the certificate bluetoothd advertised
    self.tls_sha = ''

  def _load_tls(self, sha: str, cert_dir: str) -> None:
    """Load the pair once per advertised hash; a pair that does not match the hash is never served."""
    if sha == self.tls_sha:
      return
    got = lan_tls.load_context(cert_dir) if sha else None
    self.tls, self.tls_sha = (got[0], sha) if got is not None and got[1] == sha else (None, '')

  def _listen(self, ip: str) -> None:
    if ip == self.bound:
      return
    for s in (self.client, self.listener):
      if s is not None:
        s.close()
    self.client = self.listener = None
    self.bound = ''
    if not ip:
      return
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
      s.bind((ip, VIDEO_PORT))
    except OSError:
      s.close()
      return
    s.listen(1)
    s.setblocking(False)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
    self.listener, self.bound = s, ip

  def _accept(self, token: bytes | None) -> None:
    if self.listener is None:
      return
    try:
      raw, _ = self.listener.accept()
    except (BlockingIOError, OSError):
      return
    if self.tls is None:
      raw.close()
      return
    conn = None
    try:
      conn = lan_tls.wrap_server(self.tls, raw, 1.0)
      ok = token_ok(read_token(conn, timeout=1.0), token)
    except (OSError, ValueError):
      (conn if conn is not None else raw).close()
      return
    if not ok:
      conn.close()
      return
    if self.client is not None:
      self.client.close()
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 256 * 1024)
    self.client = conn

  def _frame(self, camera: str):
    """BGR frame: uvcd serves BGR (side, rear); v4l2d serves NV12 (road, wide, stereo)."""
    import cv2
    import numpy as np
    from msgq.visionipc import VisionIpcClient, VisionStreamType
    streams = {'side_left': ('uvcd', VisionStreamType.VISION_STREAM_SIDE_LEFT),
               'side_right': ('uvcd', VisionStreamType.VISION_STREAM_SIDE_RIGHT),
               'rear': ('uvcd', VisionStreamType.VISION_STREAM_REAR),
               'road': ('v4l2d', VisionStreamType.VISION_STREAM_ROAD),
               'wide_road': ('v4l2d', VisionStreamType.VISION_STREAM_WIDE_ROAD),
               'stereo_left': ('v4l2d', VisionStreamType.VISION_STREAM_STEREO_LEFT),
               'stereo_right': ('v4l2d', VisionStreamType.VISION_STREAM_STEREO_RIGHT)}
    c = self.vipc.get(camera)
    if c is None:
      server, stream = streams[camera]
      c = VisionIpcClient(server, stream, False)
      if not c.connect(False):
        return None
      self.vipc[camera] = c
    buf = c.recv(timeout_ms=20)
    if buf is None:
      return None
    if streams[camera][0] == 'uvcd':
      return np.frombuffer(buf.data, dtype=np.uint8).reshape((c.height, c.width, 3))
    h, w, stride = c.height, c.width, getattr(buf, 'stride', c.width)
    yuv = np.frombuffer(buf.data, dtype=np.uint8)[:stride * h * 3 // 2].reshape((h * 3 // 2, stride))[:, :w]
    return cv2.cvtColor(np.ascontiguousarray(yuv), cv2.COLOR_YUV2BGR_NV12)

  def run(self) -> None:
    import cv2
    import cereal.messaging as messaging
    sm = messaging.SubMaster(['carState'])
    period, last_state, last_files = 1.0 / FPS, None, 0.0
    token: bytes | None = None
    request = None
    tick = 0
    while True:
      t0 = time.monotonic()
      sm.update(0)
      if t0 - last_files > 1.0:
        last_files = t0
        lan = read_json('lan.json') or {}
        try:
          token = bytes.fromhex(lan.get('token', '')) or None
        except ValueError:
          token = None
        self._load_tls(str(lan.get('certSha256', '')), str(lan.get('certDir', lan_tls.CERT_DIR)))
        # NavPilotCameraView off, or no TLS pair yet: no port (plain TCP video is never served)
        self._listen(str(lan.get('ip', '')) if lan.get('camera', True) and self.tls is not None else '')
        r = read_json('camera_request.json')
        request = (r['camera'], bool(r['on']), float(r['t'])) if r and r.get('camera') in (*CAMERAS, FRONT) and 't' in r else None
      self._accept(token)
      cs = sm['carState']
      camera, reason = self.trigger.update(t0, bool(cs.leftBlinker), bool(cs.rightBlinker),
                                           str(cs.gearShifter) == 'reverse', request)
      state = {'camera': camera or '', 'active': camera is not None and self.client is not None, 'reason': reason,
               'codec': 'mjpeg', 'width': WIDTH, 'height': HEIGHT, 'fps': FPS}
      if state != last_state:
        write_json('camera_stream.json', state)
        last_state = state
      tick += 1
      if camera == FRONT:
        camera = front_order(self.trigger.available, tick)
      if camera is not None and self.client is not None:
        img = self._frame(camera)
        if img is not None:
          small = cv2.resize(img, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA)
          ok, jpg = cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
          if ok:
            try:
              send_or_drop(self.client, pack_frame(camera, int(t0 * 1000), jpg.tobytes()))
            except OSError:
              self.client.close()
              self.client = None
      time.sleep(max(0.0, period - (time.monotonic() - t0)))


def main() -> None:
  try:
    os.nice(19)
  except OSError:
    pass
  try:
    from openpilot.common.core_config import set_daemon_affinity
    set_daemon_affinity('camstreamd')
  except Exception:
    pass
  CamStreamD().run()


if __name__ == '__main__':
  main()

"""Trip log NavPilot can replay as a 3D drive in its reality view (owner request 2026-12-30).

Format: one gzip JSON-lines file per drive, `scene_<UTC yyyymmdd-HHMMSS>.jsonl.gz`. Line 1 is a header
`{"format": "eop-scene-log", "version": 1, "hz": 5}`; every other line is `{"t": seconds since the start,
"scene": <perception.scene body>}`. The same body NavPilot draws live, so its renderer replays it as is.

Kept small: 5 frames a second, at most MAX_FILES drives and MAX_BYTES in all (oldest deleted first, our own
files only). Written by bluetoothd's scene thread, off the driving loop. Fetched over the LAN with
`system.trip_list` and `system.trip_chunk` (base64 chunks), never over BLE.
"""
from __future__ import annotations

import base64
import datetime
import gzip
import json
import os
import re
import time

LOG_DIR = os.environ.get('EOP_SCENE_LOG_DIR', '/data/media/scene_trips')
HZ = 5.0
GAP_S = 60.0                # no frame for this long ends a drive
FLUSH_S = 5.0               # a power cut at car-off loses at most this much: gzip sync-flushes, the tail stays readable
MAX_FILES = 30
MAX_BYTES = 300 * 1024 * 1024
CHUNK_BYTES = 32 * 1024
_NAME = re.compile(r'^scene_\d{8}-\d{6}\.jsonl\.gz$')


class TripLog:
  def __init__(self, directory: str = LOG_DIR, clock=time.monotonic, wall=None) -> None:
    self.dir = directory
    self.clock = clock
    self.wall = wall or (lambda: datetime.datetime.now(datetime.UTC))
    self._f = None
    self._start = 0.0
    self._last = -1e9
    self._flushed = 0.0
    self.path = ''

  def add(self, scene: dict) -> bool:
    """Record one frame if 1/HZ has passed; returns True when written."""
    now = self.clock()
    if now - self._last < 1.0 / HZ:
      return False
    if self._f is None or now - self._last > GAP_S:
      self._open(now)
    self._last = now
    assert self._f is not None
    self._f.write(json.dumps({'t': round(now - self._start, 2), 'scene': scene}, separators=(',', ':')) + '\n')
    if now - self._flushed >= FLUSH_S:
      self._f.flush()                 # Z_SYNC_FLUSH: everything up to here decompresses after a hard power cut
      self._sync()
      self._flushed = now
    return True

  def _open(self, now: float) -> None:
    self.close()
    os.makedirs(self.dir, exist_ok=True)
    self.prune()
    name = self.wall().strftime('scene_%Y%m%d-%H%M%S.jsonl.gz')
    self.path = os.path.join(self.dir, name)
    self._f = gzip.open(self.path, 'wt', compresslevel=5)
    self._f.write(json.dumps({'format': 'eop-scene-log', 'version': 1, 'hz': HZ}) + '\n')
    self._start = now

  def _sync(self) -> None:
    """Put the flushed bytes on the disk itself: the car cuts power at car-off, page cache would be lost."""
    try:
      os.fsync(self._f.buffer.fileobj.fileno())
    except (AttributeError, OSError, ValueError):
      pass

  def close(self) -> None:
    if self._f is not None:
      self._f.close()
      self._f = None

  def prune(self) -> None:
    files = sorted(list_trips(self.dir), key=lambda t: t['name'])
    total = sum(t['bytes'] for t in files)
    while files and (len(files) >= MAX_FILES or total > MAX_BYTES):
      old = files.pop(0)
      total -= old['bytes']
      try:
        os.remove(os.path.join(self.dir, old['name']))
      except OSError:
        pass


def list_trips(directory: str = LOG_DIR) -> list[dict]:
  try:
    names = [n for n in os.listdir(directory) if _NAME.match(n)]
  except OSError:
    return []
  out = []
  for n in sorted(names):
    try:
      out.append({'name': n, 'bytes': os.path.getsize(os.path.join(directory, n))})
    except OSError:
      pass
  return out


def read_chunk(name: str, offset: int, directory: str = LOG_DIR) -> dict:
  """One base64 chunk of a trip file. Only names that look like our files are served (no paths)."""
  if not isinstance(name, str) or not _NAME.match(name) or not isinstance(offset, int) or offset < 0:
    raise ValueError('trip_chunk: bad name or offset')
  path = os.path.join(directory, name)
  with open(path, 'rb') as f:
    f.seek(offset)
    data = f.read(CHUNK_BYTES)
    size = os.fstat(f.fileno()).st_size
  return {'name': name, 'offset': offset, 'data': base64.b64encode(data).decode(), 'eof': offset + len(data) >= size}

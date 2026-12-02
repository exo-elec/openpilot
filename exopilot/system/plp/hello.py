"""The PLP hello: each side says what it speaks, and both settle on the intersection.

The hello is the first message on a link (service core, message hello, request then response). Before it, and on links whose peer does not answer it, the link is NCP v4.1.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from exopilot.system.plp import registry
from exopilot.system.plp.frame import ENC_JSON, VERSION


@dataclass(frozen=True)
class Hello:
  min_version: int = VERSION
  max_version: int = VERSION
  encodings: tuple[int, ...] = (ENC_JSON,)
  max_payload: int = 4096                     # largest frame payload this side accepts
  max_message: int = 1 << 20                  # largest reassembled message
  services: tuple[tuple[str, int, int], ...] = ()   # (service name, lowest, highest message set version)
  link: str = 'ble'
  payload_crc: bool = True                    # "frames sent to me need a payload CRC": True on BLE, False on USB and TCP, which protect the payload themselves

  def to_json(self) -> bytes:
    return json.dumps({'version': [self.min_version, self.max_version], 'encodings': list(self.encodings), 'max_payload': self.max_payload,
                       'max_message': self.max_message, 'payload_crc': self.payload_crc, 'services': {n: [lo, hi] for n, lo, hi in self.services}, 'link': self.link},
                      separators=(',', ':'), sort_keys=True).encode()

  @classmethod
  def parse(cls, raw: bytes) -> Hello:
    try:
      d = json.loads(raw)
      if not isinstance(d, dict):
        raise TypeError('hello must be a JSON object')
      ver = d['version']
      if not isinstance(ver, (list, tuple)) or len(ver) != 2:
        raise ValueError('version must be [min, max]')
      lo, hi = int(ver[0]), int(ver[1])
      raw_svcs = d.get('services', {})
      if not isinstance(raw_svcs, dict):
        raise TypeError('services must be a JSON object')
      svc_list = []
      for n, v in sorted(raw_svcs.items()):
        if not isinstance(v, (list, tuple)) or len(v) != 2:
          raise ValueError(f'service {n} version range must be [lo, hi]')
        svc_list.append((str(n), int(v[0]), int(v[1])))
      max_payload = int(d['max_payload'])
      max_message = int(d['max_message'])
      if max_payload < 1 or max_message < 1:
        raise ValueError('max_payload and max_message must be >= 1')
      return cls(lo, hi, tuple(int(e) for e in d.get('encodings', [ENC_JSON])), max_payload, max_message,
                 tuple(svc_list), str(d.get('link', 'ble')), bool(d.get('payload_crc', True)))
    except (ValueError, KeyError, TypeError, IndexError) as e:
      raise ValueError(f'unreadable hello: {e}') from e


@dataclass(frozen=True)
class Agreed:
  version: int
  encodings: tuple[int, ...]
  max_payload: int                       # frames sent to the peer stay within the peer's limit
  max_message: int
  services: dict[str, int]               # service name -> message set version both speak
  link: str
  send_payload_crc: bool = True          # whether frames we send need a payload CRC (the peer's request)


def negotiate(local: Hello, remote: Hello) -> Agreed | None:
  """None when there is no common version: the link stays NCP v4.1."""
  version = min(local.max_version, remote.max_version)
  if version < max(local.min_version, remote.min_version):
    return None
  encodings = tuple(e for e in local.encodings if e in remote.encodings) or (ENC_JSON,)
  mine = {n: (lo, hi) for n, lo, hi in local.services}
  common: dict[str, int] = {}
  for n, lo, hi in remote.services:
    if n in mine and n in registry.SERVICES:
      top = min(mine[n][1], hi)
      if top >= max(mine[n][0], lo):
        common[n] = top
  return Agreed(version, encodings, min(local.max_payload, remote.max_payload), min(local.max_message, remote.max_message), common, remote.link, remote.payload_crc)

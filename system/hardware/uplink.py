"""Which uplink openpilot is on, and whether it is metered (owner, 2026-12-30).

ExoPilot may have no modem at all and use the T-Box's SIM hotspot (shared by NavPilot over BLE, see
`exopilot/system/plp/link_share.py`) as its internet. A phone or box hotspot is metered: Android marks it, and
NetworkManager reports it as `yes (guessed)`; a network NavPilot offered as metered is saved with
`connection.metered yes`. Cellular on our own modem is always metered. When the answer is unknown, it is metered:
the safe side for a data plan. Nothing here touches driving.
"""
from __future__ import annotations

import subprocess

CELL_PREFIXES = ('wwan', 'usb', 'ppp', 'rmnet')


def _run(args: list[str]) -> tuple[int, str]:
  try:
    p = subprocess.run(args, capture_output=True, text=True, timeout=3, check=False)
  except (OSError, subprocess.TimeoutExpired):
    return 1, ''
  return p.returncode, p.stdout


def default_route_iface(route_text: str) -> str:
  """Interface of the lowest-metric default route in `ip route show default` output; '' when there is none."""
  best, best_metric = '', None
  for line in route_text.splitlines():
    f = line.split()
    if not f or f[0] != 'default' or 'dev' not in f:
      continue
    dev = f[f.index('dev') + 1] if f.index('dev') + 1 < len(f) else ''
    metric = int(f[f.index('metric') + 1]) if 'metric' in f and f[f.index('metric') + 1].isdigit() else 0
    if dev and (best_metric is None or metric < best_metric):
      best, best_metric = dev, metric
  return best


def metered_from(iface: str, nm_metered: str) -> bool:
  """Cellular is always metered; otherwise NetworkManager's GENERAL.METERED (yes, yes (guessed), no, unknown)."""
  if not iface:
    return True
  if iface.startswith(CELL_PREFIXES):
    return True
  word = nm_metered.strip().lower()
  return not word.startswith('no')          # 'unknown' or unreadable counts as metered


def current() -> tuple[str, bool]:
  """(interface, metered) for the uplink in use now."""
  rc, routes = _run(['ip', 'route', 'show', 'default'])
  iface = default_route_iface(routes) if rc == 0 else ''
  if not iface:
    return '', True
  rc, out = _run(['nmcli', '-g', 'GENERAL.METERED', 'device', 'show', iface])
  return iface, metered_from(iface, out if rc == 0 else '')

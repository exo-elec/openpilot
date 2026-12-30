"""NetworkManager Wi-Fi backend for `link_share` (nmcli, no D-Bus binding needed).

Secrets: a password goes to nmcli on stdin (`--ask`), never on the command line where `ps` would show it,
and is read back only with `--show-secrets` into memory. Nothing here logs command output or arguments.
NetworkManager stores the joined network in its own root-only keyfile, as for a network joined in Settings.
"""
from __future__ import annotations

import subprocess

from exopilot.system.plp.link_share import WifiCredential, WifiState

NMCLI = 'nmcli'
TIMEOUT_S = 25.0


def _run(args: list[str], stdin: str | None = None, timeout: float = 5.0) -> tuple[int, str]:
  try:
    p = subprocess.run([NMCLI, *args], input=stdin, capture_output=True, text=True, timeout=timeout, check=False)
  except (OSError, subprocess.TimeoutExpired):
    return 1, ''
  return p.returncode, p.stdout


def _split_terse(line: str) -> list[str]:
  """Split one `nmcli -t` line on ':' honouring the '\\:' escape."""
  out, cur, esc = [], [], False
  for ch in line:
    if esc:
      cur.append(ch)
      esc = False
    elif ch == '\\':
      esc = True
    elif ch == ':':
      out.append(''.join(cur))
      cur = []
    else:
      cur.append(ch)
  out.append(''.join(cur))
  return out


def security_of(key_mgmt: str) -> str:
  """NetworkManager key-mgmt to the wire's security word; '' for enterprise and anything else not shared."""
  return {'': 'open', 'none': 'open', 'sae': 'wpa3', 'wpa-psk': 'wpa2'}.get(key_mgmt, '')


class NmWifi:
  def __init__(self, iface: str = 'wlan0') -> None:
    self.iface = iface

  def _active_connection(self) -> tuple[str, str] | None:
    """(connection name, mode) of the Wi-Fi connection active on our interface."""
    rc, out = _run(['-t', '-f', 'NAME,TYPE,DEVICE', 'connection', 'show', '--active'])
    if rc != 0:
      return None
    for line in out.splitlines():
      f = _split_terse(line)
      if len(f) >= 3 and f[1] == '802-11-wireless' and f[2] == self.iface:
        rc2, mode = _run(['-g', '802-11-wireless.mode', 'connection', 'show', 'id', f[0]])
        return f[0], (mode.strip() if rc2 == 0 else '')
    return None

  def state(self) -> WifiState:
    rc, out = _run(['-t', '-f', 'ACTIVE,SSID,FREQ,BSSID', 'device', 'wifi', 'list', 'ifname', self.iface, '--rescan', 'no'])
    ssid, band, bssid = '', '', ''
    if rc == 0:
      for line in out.splitlines():
        f = _split_terse(line)
        if len(f) >= 3 and f[0] == 'yes':
          ssid = f[1]
          freq = f[2].split()[0] if f[2] else ''
          band = '5' if freq.isdigit() and int(freq) >= 4900 else ('2.4' if freq.isdigit() else '')
          bssid = f[3].lower() if len(f) >= 4 else ''
          break
    active = self._active_connection()
    is_hotspot = active is not None and active[1] == 'ap'
    security = ''
    if active is not None:
      rc_k, km = _run(['-g', '802-11-wireless-security.key-mgmt', 'connection', 'show', 'id', active[0]])
      security = security_of(km.strip()) if rc_k == 0 else ''
    rc, ip = _run(['-g', 'IP4.ADDRESS', 'device', 'show', self.iface])
    addr = ip.split('|')[0].strip().split('/')[0] if rc == 0 else ''
    rc_m, metered = _run(['-g', 'GENERAL.METERED', 'device', 'show', self.iface])
    rc_c, conn = _run(['networking', 'connectivity'])
    connected = bool(ssid) and bool(addr)
    return WifiState(connected=connected, ssid=ssid, band=band, ip=addr, is_hotspot=is_hotspot, security=security,
                     metered=rc_m == 0 and metered.strip().startswith('yes'), internet=rc_c == 0 and conn.strip() == 'full',
                     bssid=bssid)

  def secret_for(self, ssid: str) -> WifiCredential | None:
    active = self._active_connection()
    if active is None or active[1] == 'ap':
      return None
    name = active[0]
    fields = ','.join(('802-11-wireless.ssid', '802-11-wireless-security.key-mgmt', '802-11-wireless-security.psk',
                       '802-11-wireless.hidden'))
    rc, out = _run(['-s', '-g', fields, 'connection', 'show', 'id', name])
    if rc != 0:
      return None
    lines = out.splitlines() + ['', '', '', '']
    conn_ssid, key_mgmt, psk, hidden = (x.strip() for x in lines[:4])
    if conn_ssid != ssid:
      return None
    security = security_of(key_mgmt)
    if not security:
      return None          # enterprise and others are not shared
    if security != 'open' and not psk:
      return None
    return WifiCredential(ssid=ssid, psk=psk if security != 'open' else '', security=security, hidden=hidden == 'yes')

  def join(self, cred: WifiCredential) -> tuple[bool, str]:
    args = ['--wait', str(int(TIMEOUT_S)), 'device', 'wifi', 'connect', cred.ssid, 'ifname', self.iface]
    if cred.hidden:
      args += ['hidden', 'yes']
    stdin = None
    if cred.security != 'open':
      args = ['--ask', *args]
      stdin = cred.psk + '\n'
    rc, _ = _run(args, stdin=stdin, timeout=TIMEOUT_S + 5.0)
    if rc != 0:
      return False, 'join_failed'
    if cred.metered:
      # A phone or box hotspot: NetworkManager reports it metered, so nothing uploads or updates over it.
      active = self._active_connection()
      if active is not None:
        _run(['connection', 'modify', 'id', active[0], 'connection.metered', 'yes'])
    return True, ''

"""PLP over the Wi-Fi LAN: a TLS server on the device's Wi-Fi address for NavPilot (owner request 2026-12-30).

Built from the retired cable transport (same framing, header CRC, one phone at a time). The LAN may be a hotspot
others join, so it is wrapped in TLS with the device's pinned certificate (`lan_tls.py`), and inside TLS each
connection must start with the 16-byte token that bluetoothd sent sealed to the bonded phone over BLE
(`net.lan_offer`); anything else is dropped before a PLP byte is parsed. Bound to the Wi-Fi address only, never
0.0.0.0. BLE stays up as the fallback and is the only path for Wi-Fi credentials (NavPilot contract,
WIFI_SHARE_AND_LAN_LINK.md sections 3 and 5).
"""
from __future__ import annotations

import hmac
import logging
import socket
import ssl
import threading
import time
from collections.abc import Callable

from exopilot.system.plp.hello import Hello
from exopilot.system.plp.link_share import LAN_PORT, TOKEN_BYTES
from exopilot.system.plp.session import PlpSession

logger = logging.getLogger('plp.lan')

RECV_BYTES = 65536
TOKEN_TIMEOUT_S = 3.0
POLL_S = 0.02            # TLS reads and writes share one lock; a read waits at most this long for data
SEND_TIMEOUT_S = 2.0


def _hard_close(sock: socket.socket | None) -> None:
  if sock is None:
    return
  # The base-class shutdown first: SSLSocket.shutdown/close drop the SSL object before the fd, and a send from
  # another thread in that gap would go out in clear. After this a send fails (EPIPE) instead.
  for action in (lambda: socket.socket.shutdown(sock, socket.SHUT_RDWR), sock.close):
    try:
      action()
    except OSError:
      pass


def read_token(conn: socket.socket, timeout: float = TOKEN_TIMEOUT_S) -> bytes:
  conn.settimeout(timeout)
  got = b''
  while len(got) < TOKEN_BYTES:
    chunk = conn.recv(TOKEN_BYTES - len(got))
    if not chunk:
      break
    got += chunk
  conn.settimeout(None)
  return got


def token_ok(got: bytes, expected: bytes | None) -> bool:
  return expected is not None and len(got) == TOKEN_BYTES and hmac.compare_digest(got, expected)


def _with_timeout(sock: socket.socket, timeout: float) -> socket.socket:
  sock.settimeout(timeout)
  return sock


class LanPLP:
  """`setup(session)` registers handlers on each new connection; `token()` returns the current token or None.

  `tls()` returns the server context; with None nothing is accepted (a plain-TCP PLP is never served).
  """

  def __init__(self, hello: Hello, setup: Callable[[PlpSession], None], token: Callable[[], bytes | None],
               port: int = LAN_PORT, tls: Callable[[], ssl.SSLContext | None] | None = None) -> None:
    self.hello = hello
    self.setup = setup
    self.token = token
    self.tls = tls or (lambda: None)
    self.port = port
    self.bind_addr = ''
    self.session: PlpSession | None = None
    self._listener: socket.socket | None = None
    self._client: socket.socket | None = None
    self._send_lock = threading.Lock()
    self._thread: threading.Thread | None = None
    self._running = False

  @property
  def bound_port(self) -> int | None:
    try:
      return self._listener.getsockname()[1] if self._listener is not None else None
    except OSError:
      return None

  def serve_on(self, ip: str) -> None:
    """Listen on `ip` (the Wi-Fi address); '' stops. A changed address restarts the listener."""
    if ip == self.bind_addr and (self._thread is not None or not ip):
      return
    self.stop()
    if not ip:
      return
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
      s.bind((ip, self.port))
    except OSError as e:
      logger.warning('plp lan: cannot bind %s:%d (%s)', ip, self.port, e)
      s.close()
      return
    s.listen(1)
    s.settimeout(0.5)
    self.bind_addr, self._listener, self._running = ip, s, True
    self._thread = threading.Thread(target=self._serve, daemon=True, name='plp_lan')
    self._thread.start()

  def stop(self) -> None:
    self._running = False
    _hard_close(self._listener)
    self._listener = None
    _hard_close(self._client)
    self._client = None
    if self._thread is not None and self._thread is not threading.current_thread():
      self._thread.join(timeout=2.0)
    self._thread = None
    self.bind_addr = ''
    self.session = None

  def _serve(self) -> None:
    while self._running and self._listener is not None:
      try:
        conn, _peer = self._listener.accept()
      except TimeoutError:
        continue
      except OSError:
        return
      threading.Thread(target=self._handle, args=(conn,), daemon=True, name='plp_lan_conn').start()

  def _handle(self, raw_conn: socket.socket) -> None:
    ctx = self.tls()
    if ctx is None:
      _hard_close(raw_conn)
      return
    conn = None
    try:
      conn = ctx.wrap_socket(_with_timeout(raw_conn, TOKEN_TIMEOUT_S), server_side=True)
      got = read_token(conn)
    except (OSError, ValueError):
      _hard_close(conn if conn is not None else raw_conn)
      return
    if not token_ok(got, self.token()):
      _hard_close(conn)
      return
    _hard_close(self._client)                 # a new phone connection replaces the old one
    self._client = conn
    io_lock = threading.Lock()                # one SSL object: never read and write it at the same time

    def send(data: bytes) -> None:
      with self._send_lock, io_lock:
        try:
          conn.settimeout(SEND_TIMEOUT_S)
          conn.sendall(data)
        except OSError:
          _hard_close(conn)
        finally:
          try:
            conn.settimeout(POLL_S)
          except OSError:
            pass

    session = PlpSession(self.hello, send, role='device')
    self.setup(session)
    self.session = session
    conn.settimeout(POLL_S)
    try:
      while self._running:
        with io_lock:
          try:
            data = conn.recv(RECV_BYTES)
          except (TimeoutError, ssl.SSLWantReadError):
            data = None
        if data is None:
          time.sleep(0.001)                   # let a waiting sender take the lock
          continue
        if not data:
          break
        session.feed(data)
    except (OSError, ValueError):
      pass
    finally:
      _hard_close(conn)
      if self._client is conn:
        self._client = None
        self.session = None

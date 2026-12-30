"""Per-connection sealing for the PLP `net` service (NavPilot contract, WIFI_SHARE_AND_LAN_LINK.md section 3).

Each side makes one X25519 key pair and a 16-byte nonce per BLE connection and sends them in `net.key`.
key = HKDF-SHA256(ikm=X25519(own, peer), salt=nonce_device || nonce_navpilot, info="plp-net-seal-v1", 32 bytes).
A sealed field is {"n": 12-byte nonce b64, "c": ciphertext+tag b64} from ChaCha20-Poly1305 (IETF) with
AAD "plp-net-seal-v1|<message>|<sender role>" (role "d" openpilot, "p" NavPilot); the plaintext is compact
UTF-8 JSON. Keys are never stored. Errors never contain opened text (it may hold a password).

Only pyca `cryptography` (already in openpilot's lock file); no crypto of our own.
"""
from __future__ import annotations

import base64
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

INFO = 'plp-net-seal-v1'
ROLE_DEVICE, ROLE_NAVPILOT = 'd', 'p'


class SealError(ValueError):
  """A sealed field could not be opened. The message never contains opened content."""


def b64(data: bytes) -> str:
  return base64.b64encode(data).decode('ascii')


def unb64(text: object, size: int | None = None, what: str = 'field') -> bytes:
  if not isinstance(text, str):
    raise SealError(f'net: {what} must be base64 text')
  try:
    raw = base64.b64decode(text, validate=True)
  except (ValueError, TypeError):
    raise SealError(f'net: {what} is not base64') from None
  if size is not None and len(raw) != size:
    raise SealError(f'net: {what} must be {size} bytes')
  return raw


class NetKeyPair:
  """One side's per-connection key: X25519 private key and a 16-byte nonce. Never stored or logged."""

  def __init__(self, private: bytes | None = None, nonce: bytes | None = None) -> None:
    self._private = X25519PrivateKey.from_private_bytes(private) if private is not None else X25519PrivateKey.generate()
    self.public = self._private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    self.nonce = nonce if nonce is not None else os.urandom(16)
    if len(self.nonce) != 16:
      raise ValueError('net.key nonce must be 16 bytes')

  def __repr__(self) -> str:
    return 'NetKeyPair(<hidden>)'

  def body(self) -> dict:
    return {'pub': b64(self.public), 'nonce': b64(self.nonce)}

  def shared(self, peer_pub: bytes) -> bytes:
    return self._private.exchange(X25519PublicKey.from_public_bytes(peer_pub))


class NetSeal:
  def __init__(self, key: bytes, own_role: str) -> None:
    if own_role not in (ROLE_DEVICE, ROLE_NAVPILOT):
      raise ValueError('role is d or p')
    self._aead = ChaCha20Poly1305(key)
    self._key = key
    self.own_role = own_role

  def __repr__(self) -> str:
    return f'NetSeal(role={self.own_role})'

  @property
  def peer_role(self) -> str:
    return ROLE_NAVPILOT if self.own_role == ROLE_DEVICE else ROLE_DEVICE

  def key_bytes(self) -> bytes:       # test vectors only
    return self._key

  @classmethod
  def derive(cls, own: NetKeyPair, own_role: str, peer_body: object) -> tuple[NetSeal, bytes]:
    """Seal from the peer's `net.key` body; returns (seal, peer public key)."""
    if not isinstance(peer_body, dict):
      raise SealError('net.key: body must be an object')
    peer_pub = unb64(peer_body.get('pub'), 32, 'pub')
    peer_nonce = unb64(peer_body.get('nonce'), 16, 'nonce')
    try:
      shared = own.shared(peer_pub)
    except ValueError:                       # pyca refuses an all-zero result (low-order point)
      raise SealError('net.key: weak peer key') from None
    if shared == bytes(32):
      raise SealError('net.key: weak peer key')
    dev_nonce, nav_nonce = (own.nonce, peer_nonce) if own_role == ROLE_DEVICE else (peer_nonce, own.nonce)
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=dev_nonce + nav_nonce, info=INFO.encode()).derive(shared)
    return cls(key, own_role), peer_pub

  @staticmethod
  def _aad(message: str, role: str) -> bytes:
    return f'{INFO}|{message}|{role}'.encode()

  def seal(self, message: str, plain: dict, nonce: bytes | None = None) -> dict:
    n = nonce if nonce is not None else os.urandom(12)
    text = json.dumps(plain, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return {'n': b64(n), 'c': b64(self._aead.encrypt(n, text, self._aad(message, self.own_role)))}

  def open(self, message: str, box: object) -> dict:
    """Open a field the peer sealed for `message`. Raises SealError on any mismatch."""
    if not isinstance(box, dict):
      raise SealError('net: sealed field must be {n, c}')
    n = unb64(box.get('n'), 12, 'n')
    c = unb64(box.get('c'), None, 'c')
    if len(c) < 16:
      raise SealError('net: sealed field has a bad size')
    try:
      clear = self._aead.decrypt(n, c, self._aad(message, self.peer_role))
    except InvalidTag:
      raise SealError('net: seal check failed') from None
    try:
      d = json.loads(clear.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
      raise SealError('net: sealed body is not JSON') from None
    if not isinstance(d, dict):
      raise SealError('net: sealed body is not an object')
    return d

"""TLS for the NavPilot LAN ports 5601 (PLP) and 5602 (video) (NavPilot contract, WIFI_SHARE_AND_LAN_LINK.md section 5).

One self-signed ECDSA P-256 certificate is made once and kept on the device; NavPilot pins its SHA-256 (of the DER
certificate), which it gets sealed in `net.lan_offer` over the bonded BLE link. TLS 1.2 or newer.

Power cuts: the key and certificate are written to temporary files, fsynced and renamed, so a cut leaves either the
old pair or the new one. A pair that does not load (half-written by an older build, disk error) is made again; the
new hash reaches NavPilot in the next `lan_offer`. Only bluetoothd makes the pair (`ensure_cert`); camstreamd only
loads it (`load_context`), so both ports always show the same certificate.
"""
from __future__ import annotations

import datetime
import hashlib
import os
import ssl

CERT_DIR = os.environ.get('EOP_LAN_CERT_DIR', '/persist/plp_lan')
CERT_FILE, KEY_FILE = 'lan_cert.pem', 'lan_key.pem'


def _write_atomic(path: str, data: bytes, mode: int) -> None:
  tmp = path + '.tmp'
  fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
  try:
    os.write(fd, data)
    os.fsync(fd)
  finally:
    os.close(fd)
  os.replace(tmp, path)


def _fsync_dir(directory: str) -> None:
  try:
    fd = os.open(directory, os.O_RDONLY)
  except OSError:
    return
  try:
    os.fsync(fd)
  except OSError:
    pass
  finally:
    os.close(fd)


def cert_sha256(cert_pem: bytes) -> str:
  der = ssl.PEM_cert_to_DER_cert(cert_pem.decode('ascii'))
  return hashlib.sha256(der).hexdigest()


def _make_pair() -> tuple[bytes, bytes]:
  from cryptography import x509
  from cryptography.hazmat.primitives import hashes, serialization
  from cryptography.hazmat.primitives.asymmetric import ec
  from cryptography.x509.oid import NameOID
  key = ec.generate_private_key(ec.SECP256R1())
  name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'ExoPilot LAN')])
  # Fixed, wide validity: the device clock may be unset at boot and NavPilot pins the hash, not the dates.
  cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number())
          .not_valid_before(datetime.datetime(2020, 1, 1, tzinfo=datetime.UTC))
          .not_valid_after(datetime.datetime(2099, 12, 31, tzinfo=datetime.UTC))
          .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
          .sign(key, hashes.SHA256()))
  key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
  return cert.public_bytes(serialization.Encoding.PEM), key_pem


def _paths(directory: str) -> tuple[str, str]:
  return os.path.join(directory, CERT_FILE), os.path.join(directory, KEY_FILE)


def load_context(directory: str = CERT_DIR) -> tuple[ssl.SSLContext, str] | None:
  """Server context and certificate hash, or None when the pair is missing or broken."""
  cert_path, key_path = _paths(directory)
  try:
    with open(cert_path, 'rb') as f:
      sha = cert_sha256(f.read())
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert_path, key_path)
  except (OSError, ValueError, ssl.SSLError):
    return None
  return ctx, sha


def ensure_cert(directory: str = CERT_DIR) -> tuple[ssl.SSLContext, str] | None:
  """Load the stored pair, making it first when it is missing or does not load. None if the disk refuses."""
  got = load_context(directory)
  if got is not None:
    return got
  try:
    os.makedirs(directory, mode=0o700, exist_ok=True)
    cert_pem, key_pem = _make_pair()
    cert_path, key_path = _paths(directory)
    _write_atomic(key_path, key_pem, 0o600)
    _write_atomic(cert_path, cert_pem, 0o644)
    _fsync_dir(directory)
  except OSError:
    return None
  return load_context(directory)


def wrap_server(ctx: ssl.SSLContext, conn, timeout: float):
  """TLS handshake on an accepted socket within `timeout`; raises OSError (ssl.SSLError is one) on failure."""
  conn.settimeout(timeout)
  return ctx.wrap_socket(conn, server_side=True)

#!/usr/bin/env python3
"""Fetch openpilot 1.0's Chestnut artifacts: the Springbok big driving model and its frame warps.

comma ships these only as compiled tinygrad artifacts (no ONNX), built by the tinygrad that
`tinygrad_repo` is pinned to. Upstream keeps them in its LFS; here they are downloaded from the
commaai/openpilot v1.0 tag and checked against upstream's SHA-256 and size before install.
Without them, modeld runs the on-device model and never tries the Chestnut
(helpers.chestnut_compiled()).

  python3 selfdrive/modeld/fetch_big_model.py            # install into selfdrive/modeld/models/
  python3 selfdrive/modeld/fetch_big_model.py --check    # exit 0 if installed and intact
"""
import argparse
import hashlib
import os
import sys
import urllib.request
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent / 'models'
URL = 'https://media.githubusercontent.com/media/commaai/openpilot/v1.0/openpilot/selfdrive/modeld/models/{}'
# name: (sha256, size), from upstream v1.0's LFS pointers
ARTIFACTS = {
  'big_driving_tinygrad.pkl': ('165e00a350b6361bf8fb06c296fb8e5f1f5b65464b48836bb88080f32d2b1ed0', 764648487),
  'big_driving_warp_1344x760_tinygrad.pkl': ('03e239d1ab9775c3e329a181199b0f9e5b0e905c0e891c67e86722827308c879', 463324),
  'big_driving_warp_1928x1208_tinygrad.pkl': ('1e8b4e7be07b2b3040a33c0abdd9798b55514ee9bae2069c9babdec506cdd360', 463325),
}
CHUNK = 1 << 20


def sha256_of(path: Path) -> str:
  h = hashlib.sha256()
  with open(path, 'rb') as f:
    while chunk := f.read(CHUNK):
      h.update(chunk)
  return h.hexdigest()


def intact(path: Path) -> bool:
  sha, size = ARTIFACTS[path.name]
  return path.is_file() and path.stat().st_size == size and sha256_of(path) == sha


def fetch(dest: Path) -> None:
  sha, size = ARTIFACTS[dest.name]
  tmp = dest.with_suffix('.part')
  h = hashlib.sha256()
  with urllib.request.urlopen(URL.format(dest.name), timeout=60) as r, open(tmp, 'wb') as f:
    while chunk := r.read(CHUNK):
      f.write(chunk)
      h.update(chunk)
  if tmp.stat().st_size != size or h.hexdigest() != sha:
    tmp.unlink(missing_ok=True)
    raise RuntimeError(f'{dest.name}: size or SHA-256 does not match the v1.0 release')
  os.replace(tmp, dest)


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument('--check', action='store_true', help='only verify the installed files')
  parser.add_argument('--models-dir', type=Path, default=MODELS_DIR)
  args = parser.parse_args()
  ok = True
  for name, (_, size) in ARTIFACTS.items():
    dest = args.models_dir / name
    if intact(dest):
      print(f'{dest}: installed, SHA-256 ok')
    elif args.check:
      print(f'{dest}: missing or corrupt', file=sys.stderr)
      ok = False
    else:
      print(f'fetching {name} ({size / 1e6:.1f} MB) from the commaai/openpilot v1.0 release')
      fetch(dest)
      print(f'{dest}: installed, SHA-256 ok')
  return 0 if ok else 1


if __name__ == '__main__':
  sys.exit(main())

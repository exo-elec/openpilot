"""The shared list of device controls (controls.json): one source for both settings screens and for the device-side check of a setting_set request."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

KINDS = {'choice', 'slider', 'toggle', 'action', 'group'}


@dataclass(frozen=True)
class Control:
  id: str
  label: str
  kind: str
  parked_only: bool
  confirm: bool


def load() -> dict[str, Control]:
  with open(Path(__file__).with_name('controls.json')) as f:
    raw = json.load(f)
  out: dict[str, Control] = {}
  for c in raw['controls']:
    if c['id'] in out or c['kind'] not in KINDS:
      raise ValueError(f"bad control {c['id']}")
    out[c['id']] = Control(c['id'], c['label'], c['kind'], c['parked_only'], c['confirm'])
  return out


CONTROLS = load()

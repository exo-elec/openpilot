"""The shared list of device controls (`controls.json`): one source for both settings screens
and for the device-side authority check of a PLP `device.setting_set` request."""
from __future__ import annotations

import json
import math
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
  choices: tuple[str, ...] | None = None
  min: int | float | None = None
  max: int | float | None = None
  step: int | float | None = None


@dataclass(frozen=True)
class SettingDecision:
  accepted: bool
  reason: str
  control_id: str
  value: object = None


def load() -> dict[str, Control]:
  with open(Path(__file__).with_name('controls.json')) as f:
    raw = json.load(f)
  out: dict[str, Control] = {}
  for c in raw['controls']:
    if c['id'] in out or c['kind'] not in KINDS:
      raise ValueError(f"bad control {c['id']}")
    choices = tuple(c['choices']) if 'choices' in c and c['choices'] is not None else None
    out[c['id']] = Control(
      id=c['id'],
      label=c['label'],
      kind=c['kind'],
      parked_only=bool(c['parked_only']),
      confirm=bool(c['confirm']),
      choices=choices,
      min=c.get('min'),
      max=c.get('max'),
      step=c.get('step'),
    )
  return out


CONTROLS = load()


def validate_setting_set(
  control_id: str,
  value: object = None,
  *,
  parked: bool,
  confirmed: bool = False,
  controls: dict[str, Control] = CONTROLS,
) -> SettingDecision:
  """Device-side authority check for `device.setting_set`.

  Invariant: `disengage` is NEVER refused regardless of speed or confirmation state.
  """
  if not isinstance(control_id, str) or control_id not in controls:
    return SettingDecision(False, 'unknown_control', str(control_id), value)
  ctrl = controls[control_id]
  if ctrl.id == 'disengage':
    return SettingDecision(True, 'ok', ctrl.id, value)
  if ctrl.parked_only and not parked:
    return SettingDecision(False, 'parked_only', ctrl.id, value)
  if ctrl.confirm and not confirmed:
    return SettingDecision(False, 'confirm_required', ctrl.id, value)

  if ctrl.kind == 'toggle':
    if not isinstance(value, bool):
      return SettingDecision(False, 'invalid_type', ctrl.id, value)
  elif ctrl.kind == 'choice':
    if not isinstance(value, str) or not value:
      return SettingDecision(False, 'invalid_type', ctrl.id, value)
    if ctrl.choices is not None and value not in ctrl.choices:
      return SettingDecision(False, 'invalid_choice', ctrl.id, value)
  elif ctrl.kind == 'slider':
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
      return SettingDecision(False, 'invalid_type', ctrl.id, value)
    num = float(value)
    if (ctrl.min is not None and num < ctrl.min) or (ctrl.max is not None and num > ctrl.max):
      return SettingDecision(False, 'out_of_range', ctrl.id, value)
  return SettingDecision(True, 'ok', ctrl.id, value)

"""Side units: one side of the vehicle is one unit, a side camera plus a front radar and a rear radar.

The BLE radars still arrive as four corners on the wire (0 FL, 1 FR, 2 RL, 3 RR). Vehicle logic should not reason about
"corners" but about a side and the role a radar plays on it:

    left unit  = left side camera  + FRONT radar (corner 0) + REAR radar (corner 2)
    right unit = right side camera + FRONT radar (corner 1) + REAR radar (corner 3)

This module is the one place that knows that mapping (the radar2d side numbering is mapped here too, and
tests/test_side_units.py checks it against ble_central.CORNER_TO_SIDE). It answers three questions:

* Which radars are installed on each side? From the persisted pair set (BLECornerPairs, written by ble_central).
  A corner that was never paired is not installed; it is not "failed".
* Is a side a gateway side? A CornerPilot gateway serves BOTH radars of a side from ONE BLE address, so the same address
  holding the front and the rear corner means their track ids are one pair-local id space and an object keeps its id
  when it moves from one radar to the other. Separate addresses (ESP32 nodes) have independent id spaces: never joined.
* Is a side's radar coverage known? An installed radar that is not reporting (Radar2DReturn.stale, or no radar2d at all)
  makes its side UNKNOWN. UNKNOWN is never "clear".

Pure Python: no cereal, no Params, no I/O.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from enum import IntEnum

from openpilot.selfdrive.controls.radar_corner_geometry import (
  CORNER_TRACK_TAG, corner_id_from_track_id, is_corner_track_id)


class Side(IntEnum):
  LEFT = 0
  RIGHT = 1


class Role(IntEnum):
  FRONT = 0
  REAR = 1


class SideHealth(IntEnum):
  ABSENT = 0   # no radar installed on this side: not a failure, nothing to report
  OK = 1       # every installed radar on this side is reporting
  UNKNOWN = 2  # an installed radar is not reporting: coverage is unknown, never "clear"


# Wire corner id (0 FL, 1 FR, 2 RL, 3 RR) -> (side, role).
CORNER_UNIT: dict[int, tuple[Side, Role]] = {
  0: (Side.LEFT, Role.FRONT),
  1: (Side.RIGHT, Role.FRONT),
  2: (Side.LEFT, Role.REAR),
  3: (Side.RIGHT, Role.REAR),
}

# cereal Radar2DReturn.side (0 LF, 1 LR, 2 RF, 3 RR) -> (side, role). Different numbering from the wire corner id.
RADAR2D_SIDE_UNIT: dict[int, tuple[Side, Role]] = {
  0: (Side.LEFT, Role.FRONT),
  1: (Side.LEFT, Role.REAR),
  2: (Side.RIGHT, Role.FRONT),
  3: (Side.RIGHT, Role.REAR),
}

_GATEWAY_KEY_FLAG = 0x80  # marks a joined (gateway) key in the corner byte; real corner ids are 0..3 and 0xFF
_ID_MASK = 0x0000FFFFFFFFFFFF


def parse_corner_pairs(raw) -> dict[str, frozenset[int]]:
  """Parse the BLECornerPairs param ({address: corner | [corners]}) into {address: corners}.

  Anything malformed yields fewer entries, never an exception: an unreadable pair set means "nothing installed".
  """
  try:
    data = json.loads(raw.decode() if isinstance(raw, bytes) else raw) if isinstance(raw, str | bytes) else raw
  except (ValueError, UnicodeDecodeError):
    return {}
  if not isinstance(data, dict):
    return {}
  pairs: dict[str, frozenset[int]] = {}
  for address, value in data.items():
    if not isinstance(address, str):
      continue
    items = value if isinstance(value, list) else [value]
    corners = frozenset(int(c) for c in items if isinstance(c, int) and not isinstance(c, bool) and c in CORNER_UNIT)
    if corners:
      pairs[address] = corners
  return pairs


class SideUnits:
  """The installed radars of each side, and which sides are served by one gateway."""

  def __init__(self, pairs: dict[str, Iterable[int]] | None = None):
    self._installed: dict[Side, set[Role]] = {Side.LEFT: set(), Side.RIGHT: set()}
    self._gateway_sides: set[Side] = set()
    for corners in (pairs or {}).values():
      units = [CORNER_UNIT[c] for c in corners if c in CORNER_UNIT]
      for side, role in units:
        self._installed[side].add(role)
      for side in Side:
        if {role for s, role in units if s == side} == {Role.FRONT, Role.REAR}:
          self._gateway_sides.add(side)

  def installed_roles(self, side: Side) -> frozenset[Role]:
    return frozenset(self._installed[side])

  def is_gateway(self, side: Side) -> bool:
    """True when one BLE address serves both the front and the rear radar of this side."""
    return side in self._gateway_sides

  def health(self, radar2d_returns: Iterable, fresh: bool) -> dict[Side, SideHealth]:
    """Per-side coverage state from the latest radar2d returns (objects with .side and .stale).

    fresh=False means there is no usable radar2d message at all; every installed side is then UNKNOWN.
    """
    reporting: dict[tuple[Side, Role], bool] = {}
    if fresh:
      for ret in radar2d_returns:
        unit = RADAR2D_SIDE_UNIT.get(int(ret.side))
        if unit is not None:
          reporting[unit] = not bool(ret.stale)
    result = {}
    for side in Side:
      roles = self._installed[side]
      if not roles:
        result[side] = SideHealth.ABSENT
      elif all(reporting.get((side, role), False) for role in roles):
        result[side] = SideHealth.OK
      else:
        result[side] = SideHealth.UNKNOWN
    return result

  def health_from_submaster(self, sm, service: str = 'radar2d') -> dict[Side, SideHealth]:
    """health() from a SubMaster-like object (sm.alive, sm.valid, sm[service].returns).

    A service that is not alive and valid is "no radar2d at all": every installed side is UNKNOWN.
    """
    fresh = bool(sm.alive[service] and sm.valid[service])
    return self.health(sm[service].returns if fresh else (), fresh)

  def track_key(self, track_id: int) -> int:
    """Identity for motion history. A gateway side keeps one key through front<->rear handover.

    Only corner tracks of a gateway side are rewritten (corner byte replaced by a side marker). Every other id,
    including every track of an ESP32 side with independent id spaces, is returned unchanged.
    """
    track_id = int(track_id)
    if not is_corner_track_id(track_id):
      return track_id
    unit = CORNER_UNIT.get(corner_id_from_track_id(track_id))
    if unit is None or unit[0] not in self._gateway_sides:
      return track_id
    return CORNER_TRACK_TAG | ((_GATEWAY_KEY_FLAG | int(unit[0])) << 48) | (track_id & _ID_MASK)

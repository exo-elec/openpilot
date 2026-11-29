"""BlindSpot (0x0602) JSON payload for the navpilot phone app. Pure: no cereal, no I/O.

Split out of ncp_session.py unchanged except for the additive `radarUnknown` field, so it can be tested without the
compiled cereal stack. ncp_session re-exports every name here.
"""
from __future__ import annotations

import math

from openpilot.selfdrive.controls.lib.side_units import RADAR2D_SIDE_UNIT, SideUnits

# radar2d legacy-return side → navpilot payload key (cereal side: 0=LF,1=LR,2=RF,3=RR)
_RADAR_SIDE_KEYS = {0: 'frontLeft', 1: 'rearLeft', 2: 'frontRight', 3: 'rearRight'}


RADAR_SOURCES = ('radar2d', 'radarCornerTracks')


def radar_source(alive) -> str | None:
    """Which service feeds the radar part of the payload: radar2d while it is published, else radarCornerTracks.

    radar2d is the planar view built by the radar4d daemon (ignition_on). radarCornerTracks is the same Radar2D
    message straight from ble_central (bluetoothd, always_run), with the same `returns` and `stale` fields, so presence
    and radarUnknown keep working while the car is parked. None means neither is alive.
    """
    for name in RADAR_SOURCES:
        if alive.get(name):
            return name
    return None


def _blindspot_side(bsa, prefix: str) -> dict:
    """One side of the BlindSpot payload. distance/relativeSpeed are null when
    nothing is detected — radar_zones' ZoneState.off uses distance_m=inf as
    its absence sentinel, so non-finite values also map to null."""
    detected = bool(getattr(bsa, f'{prefix}Detected'))
    distance = float(getattr(bsa, f'{prefix}Distance'))
    v_rel = float(getattr(bsa, f'{prefix}RelativeSpeed'))
    return {
        'alertLevel': int(getattr(bsa, f'{prefix}AlertLevel')),
        'detected': detected,
        'distanceM': round(distance, 2) if detected and math.isfinite(distance) else None,
        'relativeSpeedMps': round(v_rel, 2) if detected and math.isfinite(v_rel) else None,
    }


def build_blindspot_payload(bsa, radar2d, decision_valid: bool, units: SideUnits | None = None) -> dict:
    """BlindSpot (0x0602) JSON payload — CROSS-REPO WIRE CONTRACT with the
    navpilot Flutter app: do not rename fields.

    decision_valid=False is the parked / walk-around mode: controlsd runs
    ignition_on only, so blindSpotAlert goes stale when parked while
    bluetoothd (always_run) keeps receiving radar2d — the decision fields are
    then nulled but radarPresence is STILL populated.

    radarUnknown (additive, 2026-11-29): same four keys as radarPresence. True means that radar is installed (paired,
    from `units`) and NOT reporting, so its radarPresence=False means "unknown", never "clear". Old apps ignore it.
    With units=None nothing is known to be installed and every value is False.
    radar2d here is whichever Radar2D message radar_source() chose. radar2d itself is published by the radar4d daemon
    (ignition_on); while parked the feed falls back to radarCornerTracks from ble_central (always_run). Only when neither
    exists is radarPresence all False and every installed radar radarUnknown=True.
    """
    null_side = {'alertLevel': 0, 'detected': False, 'distanceM': None, 'relativeSpeedMps': None}
    valid = decision_valid and bsa is not None
    payload = {
        'valid': valid,
        'left': _blindspot_side(bsa, 'left') if valid else dict(null_side),
        'right': _blindspot_side(bsa, 'right') if valid else dict(null_side),
        # cereal carries a single rearCrossTrafficDetected (no per-side split) —
        # both keys faithfully mirror it
        'rearCrossTraffic': {
            'left': bool(bsa.rearCrossTrafficDetected) if valid else False,
            'right': bool(bsa.rearCrossTrafficDetected) if valid else False,
        },
        'lcaBlocked': {
            'left': bool(bsa.lcaBlockedLeft) if valid else False,
            'right': bool(bsa.lcaBlockedRight) if valid else False,
        },
        'radarPresence': {'frontLeft': False, 'frontRight': False,
                          'rearLeft': False, 'rearRight': False},
        'radarUnknown': {'frontLeft': False, 'frontRight': False,
                         'rearLeft': False, 'rearRight': False},
    }
    if radar2d is not None:
        for ret in radar2d.returns:
            if getattr(ret, 'stale', False):
                continue
            key = _RADAR_SIDE_KEYS.get(int(ret.side))
            if key:
                payload['radarPresence'][key] = payload['radarPresence'][key] or bool(ret.present)
    if units is not None:
        unit_keys = {RADAR2D_SIDE_UNIT[side]: key for side, key in _RADAR_SIDE_KEYS.items()}
        returns = radar2d.returns if radar2d is not None else ()
        for unit in units.unknown_radars(returns, radar2d is not None):
            payload['radarUnknown'][unit_keys[unit]] = True
    return payload

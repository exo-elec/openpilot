#!/usr/bin/env python3
"""Tests for the BlindSpot (0x0602) NCP feed — blindSpotAlert decision +
radar2d corner presence → navpilot payload.

Builds synthetic cereal messages and verifies the emitted payload schema
(the cross-repo wire contract with the navpilot Flutter app). No D-Bus.
"""
import math

from openpilot.selfdrive.controls.lib.side_units import Side
from openpilot.system.bluetoothd import protocol
from openpilot.system.bluetoothd.ncp_session import (
    NCPSession, build_blindspot_payload,
)


def make_bsa(**overrides) -> dict:
    """Plain-attribute stand-in for a blindSpotAlert reader (capnp builders
    need msgq context in unit tests; getattr-based mapping works on both)."""
    class _Bsa:
        leftAlertLevel = 0
        rightAlertLevel = 0
        leftDetected = False
        rightDetected = False
        leftDistance = math.inf      # radar_zones ZoneState.off absence sentinel
        rightDistance = math.inf
        leftRelativeSpeed = 0.0
        rightRelativeSpeed = 0.0
        rearCrossTrafficDetected = False
        lcaBlockedLeft = False
        lcaBlockedRight = False
    bsa = _Bsa()
    for k, v in overrides.items():
        setattr(bsa, k, v)
    return bsa


def make_radar2d(side_present: dict[int, bool]):
    """Plain-attribute stand-in for a radar2d reader with legacy returns."""

    class _Return:
        def __init__(self, side, present):
            self.side = side
            self.present = present

    class _Radar2D:
        def __init__(self, returns):
            self.returns = returns

    return _Radar2D([_Return(side, present) for side, present in side_present.items()])


class TestMessageType:
    """protocol.py — 0x0602 reclaims the reserved v3.x slot."""

    def test_blind_spot_value(self):
        assert protocol.MessageType.BLIND_SPOT == 0x0602

    def test_frame_round_trip_16bit_type(self):
        frame = protocol.Frame.from_json(protocol.MessageType.BLIND_SPOT, {'valid': True})
        decoded, consumed = protocol.Frame.decode(frame.encode())
        assert decoded is not None
        assert consumed == len(frame.encode())
        assert decoded.msg_type == protocol.MessageType.BLIND_SPOT
        assert decoded.to_json() == {'valid': True}


class TestBuildBlindspotPayload:
    """build_blindspot_payload — field mapping, parked-degraded mode."""

    def test_valid_path_mapping(self):
        bsa = make_bsa(
            leftAlertLevel=2, leftDetected=True,
            leftDistance=3.25, leftRelativeSpeed=-2.5,
            rightAlertLevel=1, rightDetected=False,  # not detected → floats null
            rearCrossTrafficDetected=True,
            lcaBlockedLeft=True,
        )
        p = build_blindspot_payload(bsa, None, decision_valid=True)
        assert p['valid'] is True
        assert p['left'] == {'alertLevel': 2, 'detected': True,
                             'distanceM': 3.25, 'relativeSpeedMps': -2.5}
        assert p['right'] == {'alertLevel': 1, 'detected': False,
                              'distanceM': None, 'relativeSpeedMps': None}
        # cereal has a single rearCrossTrafficDetected — both keys mirror it
        assert p['rearCrossTraffic'] == {'left': True, 'right': True}
        assert p['lcaBlocked'] == {'left': True, 'right': False}
        assert p['radarPresence'] == {'frontLeft': False, 'frontRight': False,
                                      'rearLeft': False, 'rearRight': False}

    def test_detected_with_inf_distance_maps_null(self):
        bsa = make_bsa(leftDetected=True, leftDistance=math.inf, leftRelativeSpeed=1.0)
        p = build_blindspot_payload(bsa, None, decision_valid=True)
        assert p['left']['detected'] is True
        assert p['left']['distanceM'] is None            # inf = absent
        assert p['left']['relativeSpeedMps'] == 1.0

    def test_stale_decision_parked_mode_radar_still_sent(self):
        # blindSpotAlert stale (parked) → valid=false, decision fields nulled,
        # radarPresence STILL populated from radar2d (walk-around mode)
        radar2d = make_radar2d({0: True, 1: False, 2: True, 3: False})
        p = build_blindspot_payload(None, radar2d, decision_valid=False)
        assert p['valid'] is False
        assert p['left'] == {'alertLevel': 0, 'detected': False,
                             'distanceM': None, 'relativeSpeedMps': None}
        assert p['right'] == p['left']
        assert p['rearCrossTraffic'] == {'left': False, 'right': False}
        assert p['lcaBlocked'] == {'left': False, 'right': False}
        assert p['radarPresence'] == {'frontLeft': True, 'rearLeft': False,
                                      'frontRight': True, 'rearRight': False}

    def test_radar2d_side_key_mapping_all_corners(self):
        radar2d = make_radar2d({0: True, 1: True, 2: True, 3: True})
        p = build_blindspot_payload(None, radar2d, decision_valid=False)
        assert p['radarPresence'] == {'frontLeft': True, 'rearLeft': True,
                                      'frontRight': True, 'rearRight': True}

    def test_radar_presence_none_when_no_radar2d(self):
        p = build_blindspot_payload(None, None, decision_valid=False)
        assert all(v is False for v in p['radarPresence'].values())

    def test_payload_schema_keys_exact(self):
        # the wire contract with navpilot — pin the exact key set
        p = build_blindspot_payload(make_bsa(), make_radar2d({0: True}),
                                    decision_valid=True)
        assert set(p) == {'valid', 'left', 'right', 'rearCrossTraffic',
                          'lcaBlocked', 'radarPresence', 'radarUnknown'}   # radarUnknown: additive 2026-11-29
        assert set(p['left']) == {'alertLevel', 'detected', 'distanceM', 'relativeSpeedMps'}
        assert set(p['rearCrossTraffic']) == {'left', 'right'}
        assert set(p['lcaBlocked']) == {'left', 'right'}
        assert set(p['radarPresence']) == {'frontLeft', 'frontRight', 'rearLeft', 'rearRight'}
        assert set(p['radarUnknown']) == set(p['radarPresence'])


class TestNCPSessionWiring:
    """Session subscribes to both source services (single shared SubMaster)."""

    def test_submaster_services(self):
        session = NCPSession(params=None)
        if session.sm is None:
            return  # cereal.messaging unavailable in this environment
        assert 'blindSpotAlert' in session.sm.services
        assert 'radar2d' in session.sm.services
        assert 'radarCornerTracks' in session.sm.services     # parked fallback

    def test_side_units_come_from_the_pair_set_and_survive_a_failed_read(self):
        class _Params:
            def __init__(self):
                self.raw = '{"L": [0, 2]}'
                self.fail = False

            def get_bool(self, key):
                assert key == 'BluetoothRadarEnabled'
                return True

            def get(self, key):
                assert key == 'BLECornerPairs'
                if self.fail:
                    raise OSError('params unavailable')
                return self.raw

        params = _Params()
        session = NCPSession(params=params)
        units = session._side_units(100.0)
        assert units.is_gateway(Side.LEFT) and not units.is_gateway(Side.RIGHT)
        params.fail = True
        assert session._side_units(105.0) is units          # an unreadable pair set keeps the last good value
        assert NCPSession(params=None)._side_units(0.0).installed_roles(Side.LEFT) == frozenset()

    def test_parked_blind_spot_frame_is_fed_from_radar_corner_tracks(self):
        from types import SimpleNamespace

        class _FakeSm:
            def __init__(self, alive):
                self.alive = alive
                self.valid = {'blindSpotAlert': False, 'radar2d': False, 'radarCornerTracks': True}
                self.updated = {'radarCornerTracks': True}
                ret = lambda side, present, stale: SimpleNamespace(side=side, present=present, stale=stale)  # noqa: E731
                self._msgs = {'radarCornerTracks': SimpleNamespace(returns=[
                    ret(0, True, False), ret(1, False, True), ret(2, False, False), ret(3, False, False)])}

            def __getitem__(self, key):
                return self._msgs[key]

        class _Params:
            def get_bool(self, key):
                return True

            def get(self, key):
                return '{"L": [0, 2], "R": [1, 3]}'

        session = NCPSession(params=_Params())
        session.sm = _FakeSm({'blindSpotAlert': False, 'radar2d': False, 'radarCornerTracks': True})
        frames = []
        session._send_frame = lambda msg_type, data: frames.append(data)
        session._send_blind_spot()
        assert len(frames) == 1
        frame = frames[0]
        assert frame['valid'] is False                                   # parked: no controlsd decision
        assert frame['radarPresence']['frontLeft'] is True               # presence still streams
        assert frame['radarUnknown'] == {'frontLeft': False, 'frontRight': False, 'rearLeft': True, 'rearRight': False}

        session.sm.alive['radarCornerTracks'] = False                    # nothing alive at all
        frames.clear()
        session._send_blind_spot()
        assert not any(frames[0]['radarPresence'].values()) and all(frames[0]['radarUnknown'].values())

    def test_maybe_send_blind_spot_emits_unknown_when_last_radar_source_dies(self):
        from types import SimpleNamespace

        class _FakeSm:
            def __init__(self):
                self.alive = {'blindSpotAlert': False, 'radar2d': False, 'radarCornerTracks': True}
                self.valid = {'blindSpotAlert': False, 'radar2d': False, 'radarCornerTracks': True}
                self.updated = {'blindSpotAlert': False, 'radar2d': False, 'radarCornerTracks': True}
                ret = lambda side, present, stale: SimpleNamespace(side=side, present=present, stale=stale)  # noqa: E731
                self._msgs = {'radarCornerTracks': SimpleNamespace(returns=[
                    ret(0, True, False), ret(1, False, False), ret(2, False, False), ret(3, False, False)])}

            def __getitem__(self, key):
                return self._msgs[key]

        class _Params:
            def get_bool(self, key):
                return True

            def get(self, key):
                return '{"L": [0, 2], "R": [1, 3]}'

        session = NCPSession(params=_Params())
        session.sm = _FakeSm()
        frames = []
        session._send_frame = lambda msg_type, data: frames.append(data)

        assert session._maybe_send_blind_spot() is True
        assert len(frames) == 1 and not any(frames[0]['radarUnknown'].values())

        # Daemon stops publishing: updated is False everywhere, alive drops to False.
        session.sm.updated['radarCornerTracks'] = False
        session.sm.alive['radarCornerTracks'] = False
        assert session._maybe_send_blind_spot() is True
        assert len(frames) == 2
        assert all(frames[1]['radarUnknown'].values()) and not any(frames[1]['radarPresence'].values())

        # Subsequent idle ticks stay quiet until state changes again.
        assert session._maybe_send_blind_spot() is False
        assert len(frames) == 2


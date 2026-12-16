#!/usr/bin/env python3
"""Tests for BLE central object-datagram codec, corner→side mapping, and the
persistent corner pair set.

Pure-python tests — no D-Bus / BlueZ needed (mirrors the DBUS_AVAILABLE
guard in ble_central.py).
"""
import logging
import struct
import time

import pytest

try:
    from hal.drivers.radar.radar_ble import (
        HEADER_STRUCT, OBJECT_STRUCT, MAX_OBJECTS_PER_DATAGRAM,
        decode_object_datagram,
    )
except ImportError:
    pytest.skip("hal.drivers.radar.radar_ble not available on this platform", allow_module_level=True)

from openpilot.system.bluetoothd.ble_central import (
    GATT_CHAR_IFACE,
    ESPRESSIF_COMPANY_ID, PAIR_DWELL_S, PAIR_RSSI_DBM,
    corner_to_side,
    address_from_char_path, CornerPairTable, BLECentral,
    parse_wifi_mac_from_mfg_data, load_wifi_roster, check_learn_eligibility,
)


class FakeParams:
    """In-memory stand-in for openpilot.common.params.Params (get/put only)."""

    def __init__(self, store: dict | None = None):
        self.store = dict(store or {})

    def get(self, key, **_kwargs):
        v = self.store.get(key)
        return v.encode() if v else None

    def get_bool(self, key, **_kwargs):
        return self.store.get(key) in ('1', 1, True)

    def put(self, key, dat):
        self.store[key] = dat


def encode_datagram(corner_id: int, seq: int, capture_time_us: int,
                    objects: list[dict]) -> bytes:
    """Test-side encoder mirroring the ESP32 wire format (see ble_central
    docstring): 8-byte header + 14-byte records (track_id, range_cm,
    vel_mps_x100, azimuth_deg_x10, elevation_deg_x10, snr_db_x10) -- the
    2026-09-16 vendor-alike layout, no existence/flags/ttc fields."""
    data = HEADER_STRUCT.pack(corner_id, len(objects), seq, capture_time_us)
    for o in objects:
        data += OBJECT_STRUCT.pack(
            o['trackId'],
            int(round(o['rangM'] * 100)),
            int(round(o['vRel'] * 100)),
            int(round(o['azimuthDeg'] * 10)),
            int(round(o.get('elevationDeg', 0.0) * 10)),
            int(round(o['snrDb'] * 10)),
        )
    return data


class TestDecodeObjectDatagram:
    """Round-trip encode→decode of the radar object datagram."""

    def test_round_trip_single_object(self):
        objs = [{
            'trackId': 42, 'rangM': 12.34, 'vRel': -3.21, 'azimuthDeg': 25.5,
            'elevationDeg': -4.5, 'snrDb': 18.7,
        }]
        frame = decode_object_datagram(encode_datagram(0, 7, 123456, objs))
        assert frame is not None
        assert frame['corner_id'] == 0
        assert frame['count'] == 1
        assert frame['seq'] == 7
        assert frame['capture_time_us'] == 123456
        obj = frame['objects'][0]
        assert obj['trackId'] == 42
        assert obj['rangM'] == 12.34
        assert obj['vRel'] == -3.21
        assert obj['azimuthDeg'] == 25.5
        assert obj['elevationDeg'] == -4.5
        assert obj['snrDb'] == 18.7

    def test_record_is_14_bytes(self):
        """2026-09-16 vendor-alike record: id/range/velocity/azimuth/elevation/SNR."""
        assert OBJECT_STRUCT.size == 14
        assert HEADER_STRUCT.size == 8

    def test_removed_fields_absent(self):
        """existenceProb/measured/isStatic/ttc left the wire 2026-09-16 --
        the decoder must not invent them (ble_central fills its own
        honest defaults at publish time)."""
        objs = [{'trackId': 5, 'rangM': 10.0, 'vRel': -5.0, 'azimuthDeg': 0.0,
                 'snrDb': 20.0}]
        obj = decode_object_datagram(encode_datagram(0, 1, 1, objs))['objects'][0]
        for gone in ('existenceProb', 'measured', 'isStatic', 'ttcS'):
            assert gone not in obj

    def test_round_trip_max_objects(self):
        objs = [{
            'trackId': 1000 + i, 'rangM': 1.0 + i, 'vRel': 0.0, 'azimuthDeg': -45.0,
            'elevationDeg': float(i), 'snrDb': 10.0,
        } for i in range(MAX_OBJECTS_PER_DATAGRAM)]
        raw = encode_datagram(3, 65535, 0, objs)
        assert len(raw) == HEADER_STRUCT.size + MAX_OBJECTS_PER_DATAGRAM * OBJECT_STRUCT.size
        frame = decode_object_datagram(raw)
        assert frame is not None
        assert frame['corner_id'] == 3
        assert frame['count'] == MAX_OBJECTS_PER_DATAGRAM
        assert frame['seq'] == 65535
        assert [o['trackId'] for o in frame['objects']] == [1000 + i for i in range(MAX_OBJECTS_PER_DATAGRAM)]
        assert [o['elevationDeg'] for o in frame['objects']] == \
            [float(i) for i in range(MAX_OBJECTS_PER_DATAGRAM)]

    def test_empty_frame(self):
        frame = decode_object_datagram(encode_datagram(2, 0, 42, []))
        assert frame is not None
        assert frame['count'] == 0
        assert frame['objects'] == []

    def test_elevation_sign(self):
        """Elevation is always on the wire now; +up / -down must survive."""
        objs = [{'trackId': 1, 'rangM': 1.0, 'vRel': 0.0, 'azimuthDeg': 0.0,
                 'elevationDeg': 12.3, 'snrDb': 0.0},
                {'trackId': 2, 'rangM': 1.0, 'vRel': 0.0, 'azimuthDeg': 0.0,
                 'elevationDeg': -12.3, 'snrDb': 0.0}]
        frame = decode_object_datagram(encode_datagram(1, 1, 1, objs))
        assert [o['elevationDeg'] for o in frame['objects']] == [12.3, -12.3]

    def test_i16_saturation_values(self):
        objs = [{'trackId': 0xFFFFFFFF, 'rangM': 327.67, 'vRel': -327.68,
                 'azimuthDeg': -3276.8, 'elevationDeg': 3276.7, 'snrDb': 3276.7}]
        frame = decode_object_datagram(encode_datagram(0, 0, 0, objs))
        obj = frame['objects'][0]
        assert obj['trackId'] == 0xFFFFFFFF
        assert obj['rangM'] == 327.67
        assert obj['vRel'] == -327.68


class TestMalformedDatagrams:
    """Malformed-length rejection."""

    def test_too_short(self):
        assert decode_object_datagram(b'') is None
        assert decode_object_datagram(b'\x00' * (HEADER_STRUCT.size - 1)) is None

    def test_count_exceeds_max(self):
        raw = HEADER_STRUCT.pack(0, MAX_OBJECTS_PER_DATAGRAM + 1, 0, 0)
        raw += b'\x00' * OBJECT_STRUCT.size * (MAX_OBJECTS_PER_DATAGRAM + 1)
        assert decode_object_datagram(raw) is None

    def test_length_count_mismatch_short(self):
        # count=2 but only 1 record present
        objs = [{'trackId': 1, 'rangM': 1.0, 'vRel': 0.0, 'azimuthDeg': 0.0,
                 'snrDb': 0.0}]
        raw = bytearray(encode_datagram(0, 0, 0, objs))
        raw[1] = 2
        assert decode_object_datagram(bytes(raw)) is None

    def test_length_count_mismatch_long(self):
        # count=0 but trailing bytes present
        raw = encode_datagram(0, 0, 0, []) + b'\xAA\xBB'
        assert decode_object_datagram(raw) is None

    def test_truncated_record(self):
        objs = [{'trackId': 1, 'rangM': 1.0, 'vRel': 0.0, 'azimuthDeg': 0.0,
                 'snrDb': 0.0}]
        raw = encode_datagram(0, 0, 0, objs)[:-1]
        assert decode_object_datagram(raw) is None


class TestCornerToSide:
    """ESP32 corner ID (0=FL,1=FR,2=RL,3=RR) → Radar2DReturn.side (0=LF,1=LR,2=RF,3=RR)."""

    def test_front_left(self):
        assert corner_to_side(0) == 0  # FL → LF

    def test_rear_left(self):
        assert corner_to_side(2) == 1  # RL → LR

    def test_front_right(self):
        assert corner_to_side(1) == 2  # FR → RF

    def test_rear_right(self):
        assert corner_to_side(3) == 3  # RR → RR

    def test_unknown_corner(self):
        assert corner_to_side(0xFF) is None
        assert corner_to_side(4) is None

    def test_bijective(self):
        sides = {corner_to_side(c) for c in range(4)}
        assert sides == {0, 1, 2, 3}


class TestModuleImportWithoutDbus:
    """ble_central must import and decode with no BlueZ on the machine."""

    def test_decode_callable_without_dbus(self):
        raw = struct.pack('<BBHI', 1, 0, 0, 0)
        frame = decode_object_datagram(raw)
        assert frame is not None and frame['corner_id'] == 1


class TestAddressFromCharPath:
    """Sender address extraction from BlueZ characteristic object paths."""

    def test_typical_path(self):
        path = '/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF/service000c/char000f'
        assert address_from_char_path(path) == 'AA:BB:CC:DD:EE:FF'

    def test_lowercase_normalized(self):
        path = '/org/bluez/hci0/dev_aa_bb_cc_dd_ee_ff/char0001'
        assert address_from_char_path(path) == 'AA:BB:CC:DD:EE:FF'

    def test_no_device_in_path(self):
        assert address_from_char_path('/org/bluez/hci0') is None
        assert address_from_char_path(None) is None
        assert address_from_char_path('') is None


class TestCornerPairTable:
    """Persistent BLE address → corner_id pair set."""

    ADDR_FL = 'AA:BB:CC:DD:EE:01'
    ADDR_FR = 'AA:BB:CC:DD:EE:02'
    ADDR_NEW = 'AA:BB:CC:DD:EE:09'

    def test_unknown_first_contact_learn(self):
        params = FakeParams()
        table = CornerPairTable(params)
        table.learn(self.ADDR_FL, 0)
        assert table.as_dict() == {self.ADDR_FL: 0}
        # saved to params on change
        assert params.store[CornerPairTable.PARAM_KEY] == f'{{"{self.ADDR_FL}": 0}}'

    def test_learn_is_idempotent_no_rewrite(self):
        params = FakeParams()
        table = CornerPairTable(params)
        table.learn(self.ADDR_FL, 0)
        saved = params.store[CornerPairTable.PARAM_KEY]
        table.learn(self.ADDR_FL, 0)  # same mapping again
        assert table.as_dict() == {self.ADDR_FL: 0}
        assert params.store[CornerPairTable.PARAM_KEY] == saved

    def test_persist_round_trip(self):
        params = FakeParams()
        table = CornerPairTable(params)
        table.learn(self.ADDR_FL, 0)
        table.learn(self.ADDR_FR, 1)
        # reload from the same backing store (simulates restart)
        reloaded = CornerPairTable(FakeParams(params.store))
        assert reloaded.as_dict() == {self.ADDR_FL: 0, self.ADDR_FR: 1}

    def test_second_corner_same_address_is_kept(self, caplog):
        # a paired-radar gateway serves two corners from one address
        params = FakeParams()
        table = CornerPairTable(params)
        table.learn(self.ADDR_FL, 0)
        with caplog.at_level(logging.WARNING, 'bluetoothd.ble_central'):
            table.learn(self.ADDR_FL, 2)
        assert table.corners_of(self.ADDR_FL) == [0, 2]
        assert table.all_pairs() == [(self.ADDR_FL, 0), (self.ADDR_FL, 2)]
        assert table.as_dict() == {self.ADDR_FL: 2}   # most recently learned
        assert any('multi-corner' in r.message for r in caplog.records)
        assert params.store[CornerPairTable.PARAM_KEY] == f'{{"{self.ADDR_FL}": [0, 2]}}'
        # alternating frames from both corners never rewrite the param
        saved = params.store[CornerPairTable.PARAM_KEY]
        for c in (0, 2, 0, 2):
            table.learn(self.ADDR_FL, c)
        assert params.store[CornerPairTable.PARAM_KEY] == saved
        # round trip, and the old single-int format still loads
        assert CornerPairTable(FakeParams(params.store)).corners_of(self.ADDR_FL) == [0, 2]
        old = FakeParams({CornerPairTable.PARAM_KEY: f'{{"{self.ADDR_FL}": 3}}'})
        assert CornerPairTable(old).corners_of(self.ADDR_FL) == [3]

    def test_duplicate_corner_claim_keeps_both(self, caplog):
        params = FakeParams()
        table = CornerPairTable(params)
        table.learn(self.ADDR_FL, 1)
        with caplog.at_level(logging.WARNING, 'bluetoothd.ble_central'):
            table.learn(self.ADDR_NEW, 1)
        assert table.as_dict() == {self.ADDR_FL: 1, self.ADDR_NEW: 1}
        assert any('also claims corner' in r.message for r in caplog.records)

    def test_empty_and_corrupt_param(self, caplog):
        assert CornerPairTable(FakeParams()).as_dict() == {}
        with caplog.at_level(logging.WARNING, 'bluetoothd.ble_central'):
            table = CornerPairTable(FakeParams({CornerPairTable.PARAM_KEY: '{not json'}))
        assert table.as_dict() == {}
        assert any('corrupt' in r.message for r in caplog.records)

    def test_invalid_corner_ids_filtered_on_load(self):
        params = FakeParams({CornerPairTable.PARAM_KEY:
                             f'{{"{self.ADDR_FL}": 0, "{self.ADDR_FR}": 7, "{self.ADDR_NEW}": -1}}'})
        assert CornerPairTable(params).as_dict() == {self.ADDR_FL: 0}

    def test_learn_rejects_bad_inputs(self):
        params = FakeParams()
        table = CornerPairTable(params)
        table.learn(None, 0)
        table.learn(self.ADDR_FL, 0xFF)   # strap-unresolved
        table.learn(self.ADDR_FL, 4)
        assert table.as_dict() == {}
        assert CornerPairTable.PARAM_KEY not in params.store  # never written

    def test_describe_startup_line(self):
        params = FakeParams()
        table = CornerPairTable(params)
        assert table.describe() == '(empty)'
        table.learn(self.ADDR_FL.lower(), 0)  # addresses normalize to upper
        table.learn(self.ADDR_FR, 1)
        desc = table.describe()
        assert f'{self.ADDR_FL}→FL' in desc
        assert f'{self.ADDR_FR}→FR' in desc


class TestAuthorizationPredicate:
    """CornerPairTable.is_allowed — paired / bootstrap / pairing-window."""

    KNOWN = 'AA:BB:CC:DD:EE:01'
    UNKNOWN = 'AA:BB:CC:DD:EE:09'

    def _table(self, params=None):
        return CornerPairTable(FakeParams(params))

    def test_bootstrap_empty_table_admits_anything(self):
        t = self._table()
        assert t.is_allowed(self.UNKNOWN, pairing_open=False) is True

    def test_enforcement_rejects_unknown_window_closed(self):
        t = self._table({CornerPairTable.PARAM_KEY: f'{{"{self.KNOWN}": 0}}'})
        assert t.is_allowed(self.UNKNOWN, pairing_open=False) is False

    def test_window_open_admits_unknown(self):
        t = self._table({CornerPairTable.PARAM_KEY: f'{{"{self.KNOWN}": 0}}'})
        assert t.is_allowed(self.UNKNOWN, pairing_open=True) is True

    def test_known_address_always_admitted(self):
        t = self._table({CornerPairTable.PARAM_KEY: f'{{"{self.KNOWN}": 0}}'})
        assert t.is_allowed(self.KNOWN, pairing_open=False) is True
        assert t.is_allowed(self.KNOWN.lower(), pairing_open=False) is True
        assert t.is_allowed(self.KNOWN, pairing_open=True) is True

    def test_unidentifiable_address_never_allowed(self):
        t = self._table()
        assert t.is_allowed(None, pairing_open=True) is False
        assert t.is_allowed('', pairing_open=True) is False


class TestFramePathAuthorization:
    """BLECentral._on_properties_changed — the frame-path enforcement gate.

    Exercised directly (no D-Bus): the handler only needs the signal args."""

    ADDR = 'AA:BB:CC:DD:EE:01'
    PATH = '/org/bluez/hci0/dev_AA_BB_CC_DD_EE_01/service000c/char000f'
    WIFI_MAC = '02:00:00:00:00:01'

    def _feed(self, central: BLECentral, corner: int = 0, path: str | None = None):
        raw = encode_datagram(corner, 1, 100, [{
            'trackId': 7, 'rangM': 5.0, 'vRel': -1.0, 'azimuthDeg': 10.0,
            'snrDb': 20.0,
        }])
        central._on_properties_changed(
            GATT_CHAR_IFACE, {'Value': raw}, [], path=path or self.PATH)

    def _seed_candidate(self, central: BLECentral, addr: str | None = None,
                        dwell_s: float = PAIR_DWELL_S + 1.0,
                        rssi: int = -50, wifi_mac: str | None = WIFI_MAC):
        """Make `addr` an eligible candidate without the D-Bus discovery path."""
        now = time.monotonic()
        central._candidates[(addr or self.ADDR).upper()] = {
            'first_seen': now - dwell_s, 'last_seen': now,
            'rssi': rssi, 'wifi_mac': wifi_mac,
        }

    def test_bootstrap_frame_learns_and_creates_state(self):
        params = FakeParams()
        central = BLECentral(params)
        central._wifi_roster = None  # degraded mode: dwell+RSSI only
        self._seed_candidate(central)
        self._feed(central)
        assert 0 in central._corners
        assert central._pairs.as_dict() == {self.ADDR: 0}

    def test_unauthorized_frame_dropped_no_corner_state(self, caplog):
        # non-empty pair set, window closed, sender not in it → drop
        params = FakeParams({CornerPairTable.PARAM_KEY: '{"AA:BB:CC:DD:EE:02": 1}'})
        central = BLECentral(params)
        with caplog.at_level(logging.WARNING, 'bluetoothd.ble_central'):
            self._feed(central)
        assert central._corners == {}
        assert central._pairs.as_dict() == {'AA:BB:CC:DD:EE:02': 1}  # no learn
        assert any('unauthorized' in r.message for r in caplog.records)

    def test_unauthorized_warning_rate_limited(self, caplog):
        params = FakeParams({CornerPairTable.PARAM_KEY: '{"AA:BB:CC:DD:EE:02": 1}'})
        central = BLECentral(params)
        with caplog.at_level(logging.WARNING, 'bluetoothd.ble_central'):
            self._feed(central)
            self._feed(central)
            self._feed(central)
        warnings = [r for r in caplog.records if 'unauthorized' in r.message]
        assert len(warnings) == 1  # rate-limited, not one per frame

    def test_window_open_frame_learns(self):
        params = FakeParams({
            CornerPairTable.PARAM_KEY: '{"AA:BB:CC:DD:EE:02": 1}',
            'BLERadarPairingOpen': '1',
        })
        central = BLECentral(params)
        central._wifi_roster = None
        self._seed_candidate(central)
        self._feed(central)
        assert 0 in central._corners
        assert central._pairs.as_dict() == {'AA:BB:CC:DD:EE:02': 1, self.ADDR: 0}

    def test_pairing_open_param_reread_on_toggle(self):
        params = FakeParams({'BLERadarPairingOpen': '0'})
        central = BLECentral(params)
        assert central._pairing_open() is False
        # toggle without restart — cached within TTL, picked up after expiry
        params.store['BLERadarPairingOpen'] = '1'
        assert central._pairing_open() is False  # still cached
        central._pairing_open_cache = (False, 0.0)  # force TTL expiry
        assert central._pairing_open() is True


class TestParseWifiMac:
    """parse_wifi_mac_from_mfg_data — ESP32 identity proof extraction."""

    def test_good_payload(self):
        mfg = {ESPRESSIF_COMPANY_ID: bytes([0x02, 0x11, 0x22, 0x33, 0x44, 0x55])}
        assert parse_wifi_mac_from_mfg_data(mfg) == '02:11:22:33:44:55'

    def test_longer_payload_uses_first_6(self):
        mfg = {ESPRESSIF_COMPANY_ID: bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF, 0x00, 0x00])}
        assert parse_wifi_mac_from_mfg_data(mfg) == 'AA:BB:CC:DD:EE:FF'

    def test_wrong_company_id(self):
        assert parse_wifi_mac_from_mfg_data({0x004C: b'\x01\x02\x03\x04\x05\x06'}) is None

    def test_short_payload(self):
        assert parse_wifi_mac_from_mfg_data({ESPRESSIF_COMPANY_ID: b'\x01\x02\x03'}) is None

    def test_empty_or_none(self):
        assert parse_wifi_mac_from_mfg_data({}) is None
        assert parse_wifi_mac_from_mfg_data(None) is None


class TestLoadWifiRoster:
    """load_wifi_roster — tolerant parsing, missing-file degrade."""

    def test_tolerant_parsing(self, tmp_path):
        f = tmp_path / 'ap0.accept'
        f.write_text('# our vehicle corners\n' +
                     '02:11:22:33:44:55\n' +
                     '\n' +
                     'aa:bb:cc:dd:ee:ff   # trailing comment\n' +
                     'not-a-mac\n')
        assert load_wifi_roster(str(f)) == {'02:11:22:33:44:55', 'AA:BB:CC:DD:EE:FF'}

    def test_missing_file_degrades(self, tmp_path):
        assert load_wifi_roster(str(tmp_path / 'nope')) is None


class TestCheckLearnEligibility:
    """Eligibility: dwell + WiFi-roster identity. RSSI is advisory-only."""

    NOW = 1000.0
    MAC = '02:11:22:33:44:55'

    def _candidate(self, dwell_s=PAIR_DWELL_S + 1.0, rssi=-50, wifi_mac=MAC):
        return {'first_seen': self.NOW - dwell_s, 'last_seen': self.NOW,
                'rssi': rssi, 'wifi_mac': wifi_mac}

    def test_dwell_and_roster_eligible(self):
        ok, reason = check_learn_eligibility(self._candidate(), {self.MAC}, self.NOW)
        assert ok and reason == 'ok'

    def test_not_yet_observed(self):
        ok, _ = check_learn_eligibility(None, {self.MAC}, self.NOW)
        assert not ok

    def test_dwell_too_short(self):
        ok, reason = check_learn_eligibility(
            self._candidate(dwell_s=PAIR_DWELL_S - 1.0), {self.MAC}, self.NOW)
        assert not ok and 'dwell' in reason

    def test_rssi_never_gates(self):
        # Design correction: RSSI is advisory-only (BLE RSSI error is 1-10 m,
        # RSSI is not distance) — a weak-but-own node is still eligible
        ok, reason = check_learn_eligibility(
            self._candidate(rssi=PAIR_RSSI_DBM - 30), {self.MAC}, self.NOW)
        assert ok and reason == 'ok'
        # missing RSSI likewise never holds eligibility
        ok, _ = check_learn_eligibility(self._candidate(rssi=None), {self.MAC}, self.NOW)
        assert ok

    def test_mac_not_in_roster(self):
        ok, reason = check_learn_eligibility(
            self._candidate(wifi_mac='02:99:99:99:99:99'), {self.MAC}, self.NOW)
        assert not ok and 'roster' in reason
        # no identity claim at all also fails when roster is loaded
        ok, _ = check_learn_eligibility(self._candidate(wifi_mac=None), {self.MAC}, self.NOW)
        assert not ok

    def test_degraded_no_roster_dwell_only(self):
        ok, _ = check_learn_eligibility(self._candidate(wifi_mac=None), None, self.NOW)
        assert ok
        # even with terrible RSSI — degraded mode is dwell-only
        ok, _ = check_learn_eligibility(self._candidate(rssi=-90, wifi_mac=None), None, self.NOW)
        assert ok


class TestLearnEligibilityIntegration:
    """Eligibility wired into BLECentral — dwell reset, paired bypass."""

    ADDR = 'AA:BB:CC:DD:EE:01'
    PATH = '/org/bluez/hci0/dev_AA_BB_CC_DD_EE_01/service000c/char000f'
    WIFI_MAC = '02:00:00:00:00:01'

    def _feed(self, central: BLECentral):
        raw = encode_datagram(0, 1, 100, [])
        central._on_properties_changed(
            GATT_CHAR_IFACE, {'Value': raw}, [], path=self.PATH)

    def _central(self, store=None):
        central = BLECentral(FakeParams(store))
        central._wifi_roster = {self.WIFI_MAC}
        return central

    def test_dwell_reset_on_disappearance(self):
        central = self._central()
        now = time.monotonic()
        observed = {self.ADDR: {'rssi': -50, 'wifi_mac': self.WIFI_MAC}}
        central._update_candidates(observed, now)
        first = central._candidates[self.ADDR]['first_seen']
        assert first == now
        # disappears → entry dropped; reappearing restarts the dwell clock
        central._update_candidates({}, now + 1.0)
        assert self.ADDR not in central._candidates
        central._update_candidates(observed, now + 2.0)
        assert central._candidates[self.ADDR]['first_seen'] == now + 2.0

    def test_ineligible_candidate_frame_held(self, caplog):
        # bootstrap (empty table) but dwell not yet satisfied → held, no learn
        central = self._central()
        now = time.monotonic()
        central._candidates[self.ADDR] = {
            'first_seen': now, 'last_seen': now, 'rssi': -50, 'wifi_mac': self.WIFI_MAC}
        with caplog.at_level(logging.WARNING, 'bluetoothd.ble_central'):
            self._feed(central)
        assert central._corners == {}
        assert central._pairs.as_dict() == {}
        assert any('not learn-eligible' in r.message for r in caplog.records)

    def test_roster_mismatch_frame_held(self):
        # neighbor's node: claims a MAC in the NEIGHBOR's roster, not ours
        central = self._central()
        now = time.monotonic()
        central._candidates[self.ADDR] = {
            'first_seen': now - PAIR_DWELL_S - 1, 'last_seen': now,
            'rssi': -50, 'wifi_mac': '02:99:99:99:99:99'}
        self._feed(central)
        assert central._corners == {}
        assert central._pairs.as_dict() == {}

    def test_paired_address_bypasses_eligibility(self):
        # already-paired unit: no candidate evidence needed — identity was
        # proven when learned
        central = self._central({CornerPairTable.PARAM_KEY: f'{{"{self.ADDR}": 0}}'})
        self._feed(central)
        assert 0 in central._corners

    def test_degraded_no_roster_admits_on_dwell(self):
        central = self._central()
        central._wifi_roster = None  # roster unreadable → dwell-only
        now = time.monotonic()
        central._candidates[self.ADDR] = {
            'first_seen': now - PAIR_DWELL_S - 1, 'last_seen': now,
            'rssi': -50, 'wifi_mac': None}
        self._feed(central)
        assert 0 in central._corners
        assert central._pairs.as_dict() == {self.ADDR: 0}

    def test_weak_rssi_eligible_but_anomaly_logged(self, caplog):
        # RSSI below the advisory threshold: frame is NOT held (RSSI never
        # gates), but a rate-limited anomaly warning is emitted
        central = self._central()
        now = time.monotonic()
        central._candidates[self.ADDR] = {
            'first_seen': now - PAIR_DWELL_S - 1, 'last_seen': now,
            'rssi': PAIR_RSSI_DBM - 15, 'wifi_mac': self.WIFI_MAC}
        with caplog.at_level(logging.WARNING, 'bluetoothd.ble_central'):
            self._feed(central)
            self._feed(central)  # second frame: warning must be rate-limited
        assert 0 in central._corners
        assert central._pairs.as_dict() == {self.ADDR: 0}
        anomalies = [r for r in caplog.records if 'weak signal' in r.message]
        assert len(anomalies) == 1


class TestSnrUnavailable:
    """CornerPilot gateway sends snr_db_x10 = -32768 when SNR is not reported."""

    PATH = '/org/bluez/hci0/dev_AA_BB_CC_DD_EE_01/service000c/char000f'

    def test_marker_becomes_nan_in_receive_path(self):
        import math
        central = BLECentral(FakeParams({CornerPairTable.PARAM_KEY: '{"AA:BB:CC:DD:EE:01": 0}'}))
        data = HEADER_STRUCT.pack(0, 2, 1, 0) + \
            OBJECT_STRUCT.pack(7, 500, 0, 0, 0, -32768) + \
            OBJECT_STRUCT.pack(8, 500, 0, 0, 0, 123)
        central._on_properties_changed(GATT_CHAR_IFACE, {'Value': data}, [], path=self.PATH)
        objs = central._corners[0]['objects']
        assert math.isnan(objs[0]['snrDb'])
        assert objs[1]['snrDb'] == 12.3

    def test_pair_gateway_two_corners_one_address(self):
        central = BLECentral(FakeParams({CornerPairTable.PARAM_KEY: '{"AA:BB:CC:DD:EE:01": 0}'}))
        for corner in (0, 2):
            data = HEADER_STRUCT.pack(corner, 1, 1, 0) + OBJECT_STRUCT.pack(5, 500, 0, 0, 0, 100)
            central._on_properties_changed(GATT_CHAR_IFACE, {'Value': data}, [], path=self.PATH)
        assert central._pairs.corners_of('AA:BB:CC:DD:EE:01') == [0, 2]
        # the same pair track id in both corners stays two separate corner entries
        assert central._corners[0]['objects'][0]['trackId'] == 5
        assert central._corners[2]['objects'][0]['trackId'] == 5



# ── Stale corner is UNKNOWN, not clear (CornerPilot fail-safe, 2026-11-02) ────

class _FakeList(list):
    pass


class _FakeReturn:
    side = 0
    present = False
    vRel = 0.0
    stale = False


class _FakeR2D:
    def init(self, name, n):
        if name == 'returns':
            self.returns = _FakeList(_FakeReturn() for _ in range(n))
            return self.returns
        setattr(self, name, _FakeList())
        return getattr(self, name)


class _FakeMsg:
    def __init__(self):
        self.radarCornerTracks = _FakeR2D()


class _FakePm:
    def __init__(self):
        self.sent = []

    def send(self, name, msg):
        self.sent.append((name, msg))


def test_publish_marks_silent_corner_stale(monkeypatch):
    import threading
    from openpilot.system.bluetoothd import ble_central as bc

    class _Messaging:
        @staticmethod
        def new_message(_name):
            return _FakeMsg()

    monkeypatch.setattr(bc, 'messaging', _Messaging, raising=False)
    c = BLECentral.__new__(BLECentral)
    c._running = True
    c._lock = threading.Lock()
    c._pm = _FakePm()
    c._has_objects_field = False  # legacy returns only
    now = time.monotonic()
    c._corners = {
        0: {'objects': [], 'last_rx': now, 'seq': 1},          # reporting, nothing seen: clear
        1: {'objects': [], 'last_rx': now - 5.0, 'seq': 1},    # silent for 5 s: unknown
    }
    assert c._publish() is True
    msg = c._pm.sent[0][1].radarCornerTracks
    by_side = {r.side: r for r in msg.returns}
    s0 = bc.CORNER_TO_SIDE[0]
    s1 = bc.CORNER_TO_SIDE[1]
    assert by_side[s0].present is False and by_side[s0].stale is False
    assert by_side[s1].present is False and by_side[s1].stale is True
    # a corner that never reported at all is also unknown
    s2 = bc.CORNER_TO_SIDE[2]
    assert by_side[s2].stale is True


class TestCornerPilotEfr32Hardware:
    """CornerPilot IWR6843AOP + EFR32MG26 gateway support:
    - Public BLE MAC roster authorization (no Espressif Wi-Fi mfg-data)
    - Dynamic BLERadarRoster param reload without restarting bluetoothd
    - 36-byte Link Status v3 (353C5CD0) wire decoder
    - 64-byte CPG1 (5B2C6C9E) CRC32 codec and parked-only commissioning guard
    - Fresh reporting_corner_count() accessor for unified AccessoryStatus
    """

    EFR_MAC = 'B4:35:22:AA:BB:CC'
    EFR_PATH = '/org/bluez/hci0/dev_B4_35_22_AA_BB_CC/service000c/char000f'

    def test_efr32_public_ble_mac_admitted_without_wifi_mfg_data(self):
        params = FakeParams({'BLERadarRoster': f'["{self.EFR_MAC}"]'})
        central = BLECentral(params)
        now = time.monotonic()
        central._update_candidates({self.EFR_MAC: {'rssi': -58, 'wifi_mac': None}}, now - PAIR_DWELL_S - 2.0)
        raw = encode_datagram(0, 1, 100, [])
        central._on_properties_changed(GATT_CHAR_IFACE, {'Value': raw}, [], path=self.EFR_PATH)
        assert central._pairs.corners_of(self.EFR_MAC) == [0]
        raw2 = encode_datagram(2, 2, 200, [])
        central._on_properties_changed(GATT_CHAR_IFACE, {'Value': raw2}, [], path=self.EFR_PATH)
        assert central._pairs.corners_of(self.EFR_MAC) == [0, 2]
        assert central.reporting_corner_count() == 2

    def test_dynamic_roster_param_reload(self):
        params = FakeParams({'BLERadarRoster': '["11:22:33:44:55:66"]'})
        central = BLECentral(params)
        now = time.monotonic()
        central._update_candidates({self.EFR_MAC: {'rssi': -55, 'wifi_mac': None}}, now - PAIR_DWELL_S - 2.0)
        ok, reason = central._learn_eligible(self.EFR_MAC)
        assert not ok and 'roster' in reason

        params.put('BLERadarRoster', f'["11:22:33:44:55:66","{self.EFR_MAC}"]')
        central.invalidate_roster_cache()
        ok, reason = central._learn_eligible(self.EFR_MAC)
        assert ok and reason == 'ok'

    def test_decode_link_status_v3(self):
        from openpilot.system.bluetoothd.ble_central import LINK_STATUS_V3_STRUCT, decode_link_status_v3
        blob = LINK_STATUS_V3_STRUCT.pack(3, 2, 12, 251, 247, 500, 1, 2, 3, 1, 1, 0x05, 0x20, 0, 1)
        assert len(blob) == 36
        d = decode_link_status_v3(blob)
        assert d is not None
        assert d['version'] == 3 and d['phy'] == 2 and d['intervalMs'] == 15.0
        assert d['pdu'] == 251 and d['mtu'] == 247 and d['notified'] == 500
        assert d['droppedIdle'] == 1 and d['droppedBusy'] == 2 and d['droppedUnhealthy'] == 3
        assert d['slotHealth'] == [1, 1] and d['faultEdges'] == [0, 1]
        assert d['calibrated'] is True and d['upsideDown'] is False and d['fromBlob'] is True
        assert d['corners'] == [0, 2]
        assert decode_link_status_v3(b'\x00' * 10) is None

    def test_cpg1_commissioning_codec_and_parked_guard(self):
        from openpilot.system.bluetoothd.ble_central import (
            CPG1_BODY_STRUCT, CPG1_SIZE, build_cpg1_commissioning_blob, validate_cpg1_blob,
        )
        # Default vehicle-frame commissioning (+30/+120 left, -30/-120 right) enables EFR32 35B582CD ego projection
        blob_left = build_cpg1_commissioning_blob(side='left', calibrated=True, upside_down=False)
        assert len(blob_left) == CPG1_SIZE and validate_cpg1_blob(blob_left) is True
        fields_l = CPG1_BODY_STRUCT.unpack(blob_left[:60])
        assert (fields_l[3], fields_l[4]) == (0, 2)
        assert (fields_l[5], fields_l[11]) == (3000, 12000)

        # Right side inferred from corners=[1, 3] when side is omitted
        blob_right = build_cpg1_commissioning_blob(corners=[1, 3], calibrated=True, upside_down=False)
        assert validate_cpg1_blob(blob_right) is True
        fields_r = CPG1_BODY_STRUCT.unpack(blob_right[:60])
        assert (fields_r[3], fields_r[4]) == (1, 3)
        assert (fields_r[5], fields_r[11]) == (-3000, -12000)

        # Legacy pair-frame mode remains opt-in via vehicle_frame=False
        blob_pair = build_cpg1_commissioning_blob(side='left', vehicle_frame=False, calibrated=True)
        fields_p = CPG1_BODY_STRUCT.unpack(blob_pair[:60])
        assert (fields_p[5], fields_p[11]) == (0, 9000)

        # Mounting trim yaw_offset_deg shifts both radars around vehicle-frame base keeping 90 deg separation
        blob = build_cpg1_commissioning_blob(side='left', yaw_offset_deg=2.5, calibrated=True, upside_down=False)
        assert len(blob) == CPG1_SIZE
        assert validate_cpg1_blob(blob) is True
        fields_t = CPG1_BODY_STRUCT.unpack(blob[:60])
        assert (fields_t[5], fields_t[11]) == (3250, 12250)
        corrupt = bytearray(blob)
        corrupt[10] ^= 0x01
        assert validate_cpg1_blob(bytes(corrupt)) is False

        written = []

        class _FakeChar:
            def WriteValue(self, data, _opts):
                written.append(bytes(data))

        central = BLECentral(FakeParams())
        central._devices[self.EFR_PATH] = {
            'connected': True, 'address': self.EFR_MAC, 'commission_char': _FakeChar(),
        }
        with pytest.raises(ValueError, match='parked'):
            central.write_commissioning_blob(self.EFR_MAC, blob, parked=False)
        assert written == []

        res = central.write_commissioning_blob(self.EFR_MAC, blob, parked=True)
        assert res['ok'] is True and res['written'] is True
        assert written == [blob]


class TestCompactPointsDatagram:
    """CornerPilot compact 4D point-dot BLE characteristic (8A4E2F10):
    12 B header (<BBBBHIH) + count * 8 B points (<HhbbBB), max 20 points = 172 B."""

    EFR_MAC = 'B4:35:22:AA:BB:CD'
    OBJ_PATH = '/org/bluez/hci0/dev_B4_35_22_AA_BB_CD/service000c/char000f'
    PTS_PATH = '/org/bluez/hci0/dev_B4_35_22_AA_BB_CD/service000c/char0014'

    @staticmethod
    def _encode_points(corner_id: int, seq: int, capture_us: int, points: list[dict],
                       dropped: int = 0, flags: int = 1) -> bytes:
        from openpilot.system.bluetoothd.ble_central import POINTS_HEADER_STRUCT, POINTS_RECORD_STRUCT
        out = bytearray(POINTS_HEADER_STRUCT.pack(corner_id, len(points), dropped, flags, seq, capture_us, 0))
        for p in points:
            pt_flags = (1 if p.get('isStatic') else 0) | (2 if p.get('tracked') else 0)
            out += POINTS_RECORD_STRUCT.pack(
                int(round(p['rangM'] * 100)),
                int(round(p['azimuthDeg'] * 10)),
                int(round(p.get('elevationDeg', 0.0))),
                int(round(p['vRel'] * 2)),
                int(p.get('snrDb', 20)),
                pt_flags,
            )
        return bytes(out)

    def test_decode_round_trip_including_130kmh_guardrail(self):
        from openpilot.system.bluetoothd.ble_central import (
            MAX_POINTS_PER_DATAGRAM, decode_point_datagram,
        )
        pts = [
            {'rangM': 14.50, 'azimuthDeg': 35.2, 'elevationDeg': -2.0, 'vRel': -36.0, 'snrDb': 24, 'isStatic': True},
            {'rangM': 22.00, 'azimuthDeg': -18.4, 'elevationDeg': 3.0, 'vRel': 12.5, 'snrDb': 19, 'tracked': True},
        ]
        raw = self._encode_points(0, 77, 987654, pts, dropped=5)
        assert len(raw) == 12 + 2 * 8
        frame = decode_point_datagram(raw)
        assert frame is not None
        assert frame['corner_id'] == 0 and frame['count'] == 2 and frame['dropped'] == 5
        assert frame['seq'] == 77 and frame['capture_time_us'] == 987654
        p0, p1 = frame['points']
        assert p0['rangM'] == 14.5 and p0['azimuthDeg'] == 35.2 and p0['elevationDeg'] == -2.0
        assert p0['vRel'] == -36.0 and p0['snrDb'] == 24.0 and p0['isStatic'] is True and p0['tracked'] is False
        assert p1['vRel'] == 12.5 and p1['isStatic'] is False and p1['tracked'] is True

        # Max 20 points fits 244 B ATT payload (172 B)
        full = self._encode_points(1, 1, 1, [pts[0]] * MAX_POINTS_PER_DATAGRAM)
        assert len(full) == 172
        assert decode_point_datagram(full)['count'] == MAX_POINTS_PER_DATAGRAM
        # Empty valid frame (clear road) is accepted
        empty = self._encode_points(2, 2, 2, [])
        assert len(empty) == 12 and decode_point_datagram(empty)['points'] == []

    def test_decode_rejects_malformed_datagrams(self):
        from openpilot.system.bluetoothd.ble_central import (
            MAX_POINTS_PER_DATAGRAM, POINTS_HEADER_STRUCT, decode_point_datagram,
        )
        assert decode_point_datagram(b'') is None
        assert decode_point_datagram(b'\x00' * 11) is None
        # flags=0 (invalid)
        assert decode_point_datagram(self._encode_points(0, 1, 1, [], flags=0)) is None
        # count > max
        too_many = POINTS_HEADER_STRUCT.pack(0, MAX_POINTS_PER_DATAGRAM + 1, 0, 1, 0, 0, 0) + b'\x01' * (8 * 21)
        assert decode_point_datagram(too_many) is None
        # truncated
        valid = self._encode_points(0, 1, 1, [{'rangM': 5.0, 'azimuthDeg': 0.0, 'vRel': 0.0, 'isStatic': True}])
        assert decode_point_datagram(valid[:-1]) is None
        # range_cm == 0 rejected
        bad_r = self._encode_points(0, 1, 1, [{'rangM': 0.0, 'azimuthDeg': 0.0, 'vRel': 0.0}])
        assert decode_point_datagram(bad_r) is None
        # azimuth out of [-180, +180] rejected
        bad_az = self._encode_points(0, 1, 1, [{'rangM': 5.0, 'azimuthDeg': 190.0, 'vRel': 0.0}])
        assert decode_point_datagram(bad_az) is None

    def test_points_routing_auth_gate_and_publish(self, monkeypatch):
        import cereal.messaging as real_messaging
        from openpilot.system.bluetoothd import ble_central as bc

        # Unauthorized sender must be dropped before touching _corner_points
        params = FakeParams({CornerPairTable.PARAM_KEY: '{"11:22:33:44:55:66": 0}'})
        unauth = BLECentral(params)
        unauth._points_char_paths.add(self.PTS_PATH)
        raw = self._encode_points(0, 5, 1000, [
            {'rangM': 6.0, 'azimuthDeg': 20.0, 'elevationDeg': -1.0, 'vRel': -10.0, 'snrDb': 22, 'isStatic': True},
        ])
        unauth._on_properties_changed(GATT_CHAR_IFACE, {'Value': raw}, [], path=self.PTS_PATH)
        assert unauth._corner_points == {}

        # Paired sender accepted via characteristic path routing and published into radarCornerTracks.points
        paired = BLECentral(FakeParams({CornerPairTable.PARAM_KEY: f'{{"{self.EFR_MAC}": 0}}'}))
        paired._points_char_paths.add(self.PTS_PATH)
        paired._running = True
        paired._pm = _FakePm()
        monkeypatch.setattr(bc, 'messaging', real_messaging, raising=False)
        paired._on_properties_changed(GATT_CHAR_IFACE, {'Value': encode_datagram(0, 5, 1000, [])}, [], path=self.OBJ_PATH)
        paired._on_properties_changed(GATT_CHAR_IFACE, {'Value': raw}, [], path=self.PTS_PATH)
        assert paired._publish() is True
        name, msg = paired._pm.sent.pop()
        assert name == 'radarCornerTracks'
        pts = msg.radarCornerTracks.points
        assert len(pts) == 1
        assert pts[0].corner == 0 and pts[0].source == 1 and pts[0].isStatic is True
        assert pts[0].rangM == pytest.approx(6.0, abs=1e-3) and pts[0].azimuth == pytest.approx(20.0, abs=1e-3)
        assert pts[0].vRel == pytest.approx(-10.0, abs=1e-3) and pts[0].trackId == 0

        # If tracks stream goes stale (e.g. radar health revoked), points are withheld too
        paired._corners[0]['last_rx'] -= bc.CORNER_STALE_S + 1.0
        assert paired._publish() is True
        _, msg2 = paired._pm.sent.pop()
        assert len(msg2.radarCornerTracks.points) == 0

#!/usr/bin/env python3
"""Shared cereal pm/sm hub for bluetoothd plus live PLP v5 telemetry/blind-spot builders.

NavPilot uses PLP v5 over BLE only. `publish_vehicle_data()`, the blind-spot
payload builder, and the radar-pair-status builder feed the live PLP v5 sink;
SPPD shares this class's single PubMaster/SubMaster for its ELM327 RFCOMM bridge.
"""
from __future__ import annotations

import logging
import threading
import time

try:
    import cereal.messaging as messaging
    from openpilot.common.params import Params
    from openpilot.common.realtime import Ratekeeper
except ImportError:
    messaging = None
    Params = None
    Ratekeeper = None

from exopilot.system.plp.companion import build_adas_state, build_vehicle_telemetry, motion_fields

logger = logging.getLogger('bluetoothd.plp')

from openpilot.selfdrive.controls.lib.side_units import SideUnits, SideUnitsCache, read_installed_pairs
from openpilot.system.bluetoothd.blindspot_payload import (  # noqa: F401  (re-exported: tests and callers import from here)
    _RADAR_SIDE_KEYS, _blindspot_side, build_blindspot_payload, radar_source)

RADAR_PAIR_STATUS_HZ = 1.0  # status cadence while the pairing window is open


def build_radar_pair_status(ble_central, now: float | None = None, *, extended: bool = False) -> dict | None:
    """PLP 5.3 (`perception.radar_pair_status`) payload — CROSS-REPO WIRE CONTRACT
    with NavPilot. Default (`extended=False`) preserves the pinned 3-key core shape;
    `extended=True` adds CornerPilot EFR32MG26 gateway `corners`, `hardware`,
    `linkStatus`, `parked`, and `roster` fields for PLP v5."""
    if ble_central is None:
        return None
    if not extended:
        return {
            'windowOpen': ble_central.pairing_window_open(),
            'pairs': ble_central.pairs_dump(),
            'candidates': ble_central.candidates_dump(now),
        }
    return {
        'windowOpen': ble_central.pairing_window_open(),
        'parked': ble_central.is_parked() if hasattr(ble_central, 'is_parked') else True,
        'roster': ble_central.roster_dump() if hasattr(ble_central, 'roster_dump') else [],
        'pairs': ble_central.pairs_dump(extended=True),
        'candidates': ble_central.candidates_dump(now, extended=True),
    }


class PlpSession:
    """Shared pm/sm cereal hub for bluetoothd feeding the BLE PLP v5 sink.

    Usage:
        session = PlpSession(params, ble_central=..., plp_sink=...)
        session.start()   # start telemetry thread (feeds PLP; SPPD shares pm/sm)
        session.stop()    # clean shutdown
    """

    TELEMETRY_RATE = 10.0  # Hz

    def __init__(self, params: Params | None = None, ble_central=None, plp_sink=None):
        self.params = params or (Params() if Params else None)
        # Installed radars per side (BLECornerPairs, written by ble_central), re-read at most once per second.
        self._side_units_cache = SideUnitsCache()
        self._last_blindspot_liveness: tuple[bool, str | None] | None = None
        self._plp_sink = plp_sink
        self._last_plp_session = None
        self._name = 'plp_hub'  # used in log messages only

        # CornerPilot pairing service tool — BLECentral owned by bluetoothd; None when not wired
        self._ble_central = ble_central
        self._pair_status_fingerprint = None   # last emitted (windowOpen, pairs)
        self._pair_status_last_emit = 0.0
        self._parked: bool = True

        # ONE pm/sm for the whole process — msgq rejects multiple publishers
        if messaging:
            self.pm = messaging.PubMaster(['obdCommand', 'voiceCommandRequest', 'vehicleData'])
            self.sm = messaging.SubMaster([
                'carState', 'obdState', 'livePose',
                'selfdriveState', 'controlsState',
                'blindSpotAlert', 'radar2d', 'radarCornerTracks',
            ])
        else:
            self.pm = None
            self.sm = None

        self._running = False
        self._telem_thread: threading.Thread | None = None

    def is_parked(self) -> bool:
        """True when vehicle is stationary/parked (tracks carState even when corner radars are off)."""
        return bool(self._parked)

    def _plp_connected(self) -> bool:
        return self._plp_sink is not None and self._plp_sink.is_connected()

    def publish_vehicle_data(self, data: dict) -> None:
        """Build and publish the `vehicleData` cereal message from an
        interpreted-OBD JSON body (PLP v5 `vehicle.data`)."""
        if not self.pm or not messaging:
            return
        msg = messaging.new_message('vehicleData')
        vd = msg.vehicleData
        vd.valid             = data.get('valid', True)
        vd.batterySoc        = data.get('batterySoc', -1.0)
        vd.batterySoh        = data.get('batterySoh', -1.0)
        vd.batteryVoltage    = data.get('batteryVoltage', -1.0)
        vd.batteryCurrent    = data.get('batteryCurrent', 0.0)
        vd.batteryTempMax    = data.get('batteryTempMax', -273.0)
        vd.batteryTempMin    = data.get('batteryTempMin', -273.0)
        vd.batteryPower      = data.get('batteryPower', 0.0)
        vd.chargingStatus    = data.get('chargingStatus', 0)
        vd.chargingPower     = data.get('chargingPower', 0.0)
        vd.rangeRemaining    = data.get('rangeRemaining', -1.0)
        vd.motorRpm          = data.get('motorRpm', -1.0)
        vd.motorTemp         = data.get('motorTemp', -273.0)
        vd.inverterTemp      = data.get('inverterTemp', -273.0)
        vd.auxBatteryVoltage = data.get('auxBatteryVoltage', -1.0)
        vd.engineRpm         = data.get('engineRpm', -1.0)
        vd.coolantTemp       = data.get('coolantTemp', -273.0)
        vd.throttlePos       = data.get('throttlePos', -1.0)
        vd.engineLoad        = data.get('engineLoad', -1.0)
        vd.fuelLevel         = data.get('fuelLevel', -1.0)
        vd.vehicleSpeed      = data.get('vehicleSpeed', -1.0)
        vd.odometer          = data.get('odometer', -1.0)
        vd.vin               = data.get('vin', '')
        vd.vehicleType       = data.get('vehicleType', '')
        vd.timestamp         = data.get('timestamp', int(time.time() * 1e9))  # noqa: TID251
        self.pm.send('vehicleData', msg)

    def _send_blind_spot(self) -> None:
        """Build and send one PLP `perception.blind_spot` frame from current cereal state."""
        decision_valid = bool(self.sm.valid['blindSpotAlert'] and self.sm.alive['blindSpotAlert'])
        bsa = self.sm['blindSpotAlert'] if decision_valid else None
        source = radar_source(self.sm.alive)
        radar2d = self.sm[source] if source else None
        bs_payload = build_blindspot_payload(bsa, radar2d, decision_valid, self._side_units(time.monotonic()))
        if self._plp_connected():
            self._plp_sink.send_blind_spot(bs_payload)

    def _maybe_send_blind_spot(self) -> bool:
        """Emit BlindSpot on any source update or source liveness transition (including all radar feeds going silent)."""
        liveness = (
            bool(self.sm.valid.get('blindSpotAlert') and self.sm.alive.get('blindSpotAlert')),
            radar_source(self.sm.alive),
        )
        updated = any(self.sm.updated.get(name) for name in ('blindSpotAlert', 'radar2d', 'radarCornerTracks'))
        transitioned = self._last_blindspot_liveness is not None and liveness != self._last_blindspot_liveness
        if not updated and not transitioned:
            return False
        self._last_blindspot_liveness = liveness
        self._send_blind_spot()
        return True

    def _side_units(self, now: float) -> SideUnits:
        """Which CornerPilot units are installed on each side, for NavPilot's radarUnknown field."""
        return self._side_units_cache.get(lambda: read_installed_pairs(self.params), now)

    def _maybe_send_radar_pair_status(self) -> None:
        """CornerPilot pair-status cadence: ~1 Hz while the window is open, plus one
        frame on any windowOpen / pair-set transition — quiet otherwise."""
        if self._ble_central is None:
            return
        try:
            payload = build_radar_pair_status(self._ble_central)
            fingerprint = (payload['windowOpen'],
                           tuple((p['address'], p['corner']) for p in payload['pairs']))
            now = time.monotonic()
            due = payload['windowOpen'] and \
                  (now - self._pair_status_last_emit) >= 1.0 / RADAR_PAIR_STATUS_HZ
            changed = fingerprint != self._pair_status_fingerprint
            if due or changed:
                self._pair_status_last_emit = now
                self._pair_status_fingerprint = fingerprint
                if self._plp_connected():
                    plp_payload = build_radar_pair_status(self._ble_central, extended=True)
                    self._plp_sink.send_radar_pair_status(plp_payload)
        except Exception as e:
            logger.debug('%s: radar pair status error: %s', self._name, e)

    # ── Telemetry ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        if self._running:
            return  # idempotent — safe to call from both bluetoothd and SPPD standalone
        self._running = True
        self._telem_thread = threading.Thread(
            target=self._telemetry_loop, daemon=True, name=f'{self._name}_telem',
        )
        self._telem_thread.start()

    def stop(self) -> None:
        self._running = False
        if self._telem_thread:
            self._telem_thread.join(timeout=2.0)
            self._telem_thread = None

    def _telemetry_loop(self) -> None:
        if not Ratekeeper:
            return
        rk = Ratekeeper(self.TELEMETRY_RATE)
        while self._running:
            plp_session = getattr(self._plp_sink, 'session', None) if self._plp_sink is not None else None
            if plp_session is not self._last_plp_session:
                self._last_plp_session = plp_session
                self._last_blindspot_liveness = None
            if self._plp_connected():
                try:
                    self._send_telemetry()
                except Exception as e:
                    logger.debug('%s: telemetry error: %s', self._name, e)
            elif self.sm:
                try:
                    self.sm.update(0)
                    if self.sm.updated['carState']:
                        self._update_parked(self.sm['carState'])
                except Exception as e:
                    logger.debug('%s: parked state update error: %s', self._name, e)
            rk.keep_time()

    def _yaw_rate(self) -> dict:
        """livePose's yaw rate (device z, positive turning right) when it is fresh and valid, else nothing."""
        try:
            if not (self.sm.alive.get('livePose') and self.sm.valid.get('livePose')):
                return {}
            lp = self.sm['livePose']
            av = lp.angularVelocityDevice
            if not (lp.inputsOK and av.valid):
                return {}
            return {'yaw_rate_radps': float(av.z), 'yaw_rate_std': float(av.zStd)}
        except (AttributeError, KeyError):
            return {}

    def _update_parked(self, cs) -> None:
        speed = abs(float(getattr(cs, 'vEgo', 0.0)))
        gear = str(getattr(cs, 'gearShifter', 'unknown')).lower()
        self._parked = bool(getattr(cs, 'standstill', speed < 0.05)) and gear in ('park', 'neutral', 'unknown')

    def _send_telemetry(self) -> None:
        if not self.sm:
            return
        self.sm.update(0)

        if self.sm.updated['carState'] or self.sm.updated.get('obdState'):
            try:
                cs = self.sm['carState']
                if self.sm.updated['carState']:
                    self._update_parked(cs)
                obd = self.sm['obdState'] if self.sm.updated.get('obdState') else None
                extra: dict = {}
                if obd is not None and obd.obdConnected:
                    if obd.engineRpm > 0:
                      extra['engineRpm']      = round(obd.engineRpm, 1)
                    if obd.coolantTemp > -40:
                      extra['coolantTemp']    = round(obd.coolantTemp, 1)
                    if obd.fuelLevel >= 0:
                      extra['fuelLevel']      = round(obd.fuelLevel, 1)
                    if obd.throttlePos >= 0:
                      extra['throttlePos']    = round(obd.throttlePos, 1)
                    if obd.odometer > 0:
                      extra['odometer']       = round(obd.odometer, 1)
                    if obd.batterySoc >= 0:
                      extra['batterySoc']     = round(obd.batterySoc, 1)
                    if obd.batteryVoltage > 0:
                      extra['batteryVoltage'] = round(obd.batteryVoltage, 1)
                    if obd.batteryCurrent != 0:
                      extra['batteryCurrent'] = round(obd.batteryCurrent, 1)
                    if obd.batteryTempMax > -40:
                      extra['batteryTempMax'] = round(obd.batteryTempMax, 1)
                    if obd.rangeRemaining > 0:
                      extra['rangeRemaining'] = round(obd.rangeRemaining, 1)
                    if obd.motorTemp > -40:
                      extra['motorTemp']      = round(obd.motorTemp, 1)
                    if obd.inverterTemp > -40:
                      extra['inverterTemp']   = round(obd.inverterTemp, 1)
                extra.update(motion_fields(standstill=bool(getattr(cs, 'standstill', False)),
                                           monotonic_ms=int(time.monotonic() * 1000),
                                           **self._yaw_rate()))
                if self._plp_connected():
                    self._plp_sink.send_vehicle_telemetry(
                        build_vehicle_telemetry(
                            speed_mps=float(cs.vEgo),
                            steering_angle_deg=float(cs.steeringAngleDeg),
                            gear=str(cs.gearShifter),
                            left_turn_signal=bool(getattr(cs, 'leftBlinker', False)),
                            right_turn_signal=bool(getattr(cs, 'rightBlinker', False)),
                            timestamp_ms=int(time.time() * 1000),  # noqa: TID251
                            extra=extra or None,
                        )
                    )
            except Exception as e:
                logger.debug('%s: carState telem error: %s', self._name, e)

        if self.sm.updated['selfdriveState'] or self.sm.updated['controlsState']:
            try:
                ss = self.sm['selfdriveState']
                cs_ctrl = self.sm['controlsState']
                engaged = bool(getattr(ss, 'active', getattr(cs_ctrl, 'active', False)))
                cs_v = self.sm['carState'] if 'carState' in self.sm.updated else None
                v_cruise = float(getattr(cs_ctrl, 'vCruise', getattr(cs_v, 'vCruise', 0.0) if cs_v is not None else 0.0))
                lat_active = bool(getattr(cs_ctrl, 'latActive', engaged))
                long_active = bool(getattr(cs_ctrl, 'longActive', engaged))
                if self._plp_connected():
                    self._plp_sink.send_adas_state(
                        build_adas_state(
                            enabled=bool(ss.enabled),
                            state=str(ss.state),
                            engaged=engaged,
                            v_cruise=v_cruise,
                            lat_active=lat_active,
                            long_active=long_active,
                        )
                    )
            except Exception as e:
                logger.debug('%s: ADAS telem error: %s', self._name, e)

        # Blind-spot feed — fused decision from controlsd (ignition_on only) plus corner presence from radar2d, or from
        # radarCornerTracks while radar2d is not published (parked, see radar_source). Emitted at telemetry cadence
        # whenever a source updates or loses liveness so radarUnknown=True is delivered even when all radar feeds stop.
        try:
            self._maybe_send_blind_spot()
        except Exception as e:
            logger.debug('%s: blindspot telem error: %s', self._name, e)

        # CornerPilot pairing status — self-throttling (1 Hz open / transitions)
        self._maybe_send_radar_pair_status()

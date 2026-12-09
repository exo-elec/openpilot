#!/usr/bin/env python3
"""NCP session — shared NCP v4.1 protocol logic (now dormant for the
companion link) plus the pm/sm cereal hub this process shares.

NavPilot is PLP-only now (BLE GATT's legacy NCP service is retired; see
plp_gatt.py), so handle_frame()'s command dispatch is unreachable in
production. Kept rather than deleted: existing tests (test_radar_pair.py,
test_protocol.py, test_blindspot.py) call it directly, and
publish_vehicle_data()/the radar-pair-status and blind-spot builders below
are still live, shared with the PLP path. SPPD still shares this class for
its pm/sm (one PubMaster/SubMaster per process) — not as an NCP transport.

Transport layer calls add_transport/remove_transport; telemetry is broadcast
to all active transports, but nothing registers one anymore, so that path
is a no-op kept for the same reason as handle_frame.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

try:
    import cereal.messaging as messaging
    from openpilot.common.params import Params
    from openpilot.common.realtime import Ratekeeper
except ImportError:
    messaging = None
    Params = None
    Ratekeeper = None

from openpilot.system.bluetoothd import protocol
from exopilot.system.plp.companion import build_adas_state, build_vehicle_telemetry

logger = logging.getLogger('bluetoothd.ncp')

from openpilot.selfdrive.controls.lib.side_units import SideUnits, SideUnitsCache, read_installed_pairs
from openpilot.system.bluetoothd.blindspot_payload import (  # noqa: F401  (re-exported: tests and callers import from here)
    _RADAR_SIDE_KEYS, _blindspot_side, build_blindspot_payload, radar_source)

RADAR_PAIR_STATUS_HZ = 1.0  # status cadence while the pairing window is open


def build_radar_pair_status(ble_central, now: float | None = None) -> dict | None:
    """RADAR_PAIR_STATUS (0x0611) payload — CROSS-REPO WIRE CONTRACT with the
    navpilot Flutter app: do not rename fields. Returns None when no
    BLECentral is wired (corner-radar feature absent)."""
    if ble_central is None:
        return None
    return {
        'windowOpen': ble_central.pairing_window_open(),
        'pairs': ble_central.pairs_dump(),
        'candidates': ble_central.candidates_dump(now),
    }


class NCPSession:
    """Shared pm/sm cereal hub for bluetoothd, plus the surviving half of the
    NCP v4.1 protocol handler (publish_vehicle_data, blind-spot and
    radar-pair-status builders — shared with the PLP path). See the module
    docstring for why this class still exists despite NCP's own transports
    and command dispatch being retired.

    Usage:
        session = NCPSession(params, ble_central=..., plp_sink=...)
        session.start()   # start telemetry thread (feeds PLP, SPP's ELM327
                           # bridge shares session.pm/sm — see spp.py)
        session.stop()     # clean shutdown
    """

    TELEMETRY_RATE = 10.0  # Hz

    def __init__(self, params: Params | None = None, ble_central=None, plp_sink=None):
        self.params = params or (Params() if Params else None)
        # Installed radars per side (BLECornerPairs, written by ble_central), re-read at most once per second.
        self._side_units_cache = SideUnitsCache()
        self._last_blindspot_liveness: tuple[bool, str | None] | None = None
        self._plp_sink = plp_sink
        self._last_plp_session = None
        self._name = 'ncp'  # used in log messages only

        # Radar pairing service tool (RADAR_PAIR_CONTROL/STATUS) — the
        # BLECentral instance owned by bluetoothd; None when not wired
        self._ble_central = ble_central
        self._pair_status_fingerprint = None   # last emitted (windowOpen, pairs)
        self._pair_status_last_emit = 0.0

        # Active transports: name → thread-safe send_fn
        # Key = transport name ('spp', 'gatt'); removed on disconnect.
        self._transports: dict[str, Callable[[bytes], None]] = {}
        self._transport_lock = threading.Lock()

        # Protocol state (shared across transports — one logical session)
        self._last_route_id: int | None = None

        # ONE pm/sm for the whole process — msgq rejects multiple publishers
        if messaging:
            self.pm = messaging.PubMaster(['obdCommand', 'voiceCommandRequest', 'vehicleData'])
            self.sm = messaging.SubMaster([
                'carState', 'navInstruction', 'navRoute', 'obdState',
                'selfdriveState', 'controlsState', 'deviceState', 'alertDebug',
                'blindSpotAlert', 'radar2d', 'radarCornerTracks',
            ])
        else:
            self.pm = None
            self.sm = None

        self._running = False
        self._telem_thread: threading.Thread | None = None

    # ── Transport registration ────────────────────────────────────────────────

    def add_transport(self, name: str, send_fn: Callable[[bytes], None]) -> None:
        """Register a transport. Call when a phone connects on any channel."""
        with self._transport_lock:
            self._transports[name] = send_fn
        # Reset per-session route state so the new client gets a fresh route push
        self._last_route_id = None
        self._last_blindspot_liveness = None
        logger.info('NCP: transport "%s" connected (%d active)', name, len(self._transports))

    def remove_transport(self, name: str) -> None:
        """Deregister a transport. Call when a phone disconnects."""
        with self._transport_lock:
            self._transports.pop(name, None)
            count = len(self._transports)
        logger.info('NCP: transport "%s" disconnected (%d remaining)', name, count)

    def is_connected(self) -> bool:
        with self._transport_lock:
            return bool(self._transports)

    def _plp_connected(self) -> bool:
        return self._plp_sink is not None and self._plp_sink.is_connected()

    # ── Send ─────────────────────────────────────────────────────────────────

    def _broadcast(self, data: bytes) -> None:
        """Send encoded frame data to ALL currently active transports."""
        with self._transport_lock:
            fns = list(self._transports.values())
        for fn in fns:
            try:
                fn(data)
            except Exception as e:
                logger.debug('NCP broadcast error: %s', e)

    def _send_frame(self, msg_type: int, data: dict) -> None:
        """Broadcast a JSON frame to all active transports (used by telemetry)."""
        if not self.is_connected():
            return
        try:
            self._broadcast(protocol.Frame.from_json(msg_type, data).encode())
        except Exception as e:
            logger.debug('NCP send_frame error: %s', e)

    # ── Command handlers ──────────────────────────────────────────────────────
    # handle_frame() and its NCP command dispatch (CMD_NAVIGATE, CMD_PAIR,
    # RADAR_PAIR_CONTROL, etc.) were deleted here — unreachable in production
    # since nothing registers an NCP transport anymore (see module docstring).
    # publish_vehicle_data() below is the one handler still live, shared with
    # the PLP v5 vehicle.data path.

    def publish_vehicle_data(self, data: dict) -> None:
        """Build and publish the `vehicleData` cereal message from an
        interpreted-OBD JSON body. Called from the PLP v5 `vehicle.data`
        path (`CompanionHandlers.on_vehicle_data`, wired in `bluetoothd.py`)
        — the only path left; the raw-NCP-frame path that used to share
        this method was deleted along with handle_frame().
        """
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
        """Build and send one BlindSpot (0x0602 / PLP perception.blind_spot) frame from current cereal state."""
        decision_valid = bool(self.sm.valid['blindSpotAlert'] and self.sm.alive['blindSpotAlert'])
        bsa = self.sm['blindSpotAlert'] if decision_valid else None
        source = radar_source(self.sm.alive)
        radar2d = self.sm[source] if source else None
        bs_payload = build_blindspot_payload(bsa, radar2d, decision_valid, self._side_units(time.monotonic()))
        self._send_frame(protocol.MessageType.BLIND_SPOT, {
            'protocolVersion': protocol.PROTOCOL_VERSION,
            'msgType': 'BlindSpot',
            **bs_payload,
        })
        if self._plp_connected():
            self._plp_sink.send_blind_spot(bs_payload)

    def _maybe_send_blind_spot(self) -> bool:
        """Emit BlindSpot (0x0602) on any source update or source liveness transition (including all radar feeds going silent)."""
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
        """Which radars are installed on each side, for the phone's radarUnknown field."""
        return self._side_units_cache.get(lambda: read_installed_pairs(self.params), now)

    def _maybe_send_radar_pair_status(self) -> None:
        """RADAR_PAIR_STATUS cadence: ~1 Hz while the window is open, plus one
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
                self._send_frame(protocol.MessageType.RADAR_PAIR_STATUS, {
                    'protocolVersion': protocol.PROTOCOL_VERSION,
                    'msgType': 'RadarPairStatus',
                    **payload,
                })
                if self._plp_connected():
                    self._plp_sink.send_radar_pair_status(payload)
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
            if self.is_connected() or self._plp_connected():
                try:
                    self._send_telemetry()
                except Exception as e:
                    logger.debug('%s: telemetry error: %s', self._name, e)
            rk.keep_time()

    def _send_telemetry(self) -> None:
        if not self.sm:
            return
        self.sm.update(0)

        if self.sm.updated['carState'] or self.sm.updated.get('obdState'):
            try:
                cs = self.sm['carState']
                obd = self.sm['obdState'] if self.sm.updated.get('obdState') else None
                data: dict = {
                    'protocolVersion': protocol.PROTOCOL_VERSION,
                    'msgType': 'VehicleTelemetry',
                    'speed': round(cs.vEgo, 2),
                    'steering': round(cs.steeringAngleDeg, 2),
                    'gear': str(cs.gearShifter),
                }
                if obd is not None and obd.obdConnected:
                    if obd.engineRpm > 0:
                      data['engineRpm']      = round(obd.engineRpm, 1)
                    if obd.coolantTemp > -40:
                      data['coolantTemp']    = round(obd.coolantTemp, 1)
                    if obd.fuelLevel >= 0:
                      data['fuelLevel']      = round(obd.fuelLevel, 1)
                    if obd.throttlePos >= 0:
                      data['throttlePos']    = round(obd.throttlePos, 1)
                    if obd.odometer > 0:
                      data['odometer']       = round(obd.odometer, 1)
                    if obd.batterySoc >= 0:
                      data['batterySoc']     = round(obd.batterySoc, 1)
                    if obd.batteryVoltage > 0:
                      data['batteryVoltage'] = round(obd.batteryVoltage, 1)
                    if obd.batteryCurrent != 0:
                      data['batteryCurrent'] = round(obd.batteryCurrent, 1)
                    if obd.batteryTempMax > -40:
                      data['batteryTempMax'] = round(obd.batteryTempMax, 1)
                    if obd.rangeRemaining > 0:
                      data['rangeRemaining'] = round(obd.rangeRemaining, 1)
                    if obd.motorTemp > -40:
                      data['motorTemp']      = round(obd.motorTemp, 1)
                    if obd.inverterTemp > -40:
                      data['inverterTemp']   = round(obd.inverterTemp, 1)
                self._send_frame(protocol.MessageType.TELEMETRY_VEHICLE, data)
                if self._plp_connected():
                    extra = {k: v for k, v in data.items() if k not in ('protocolVersion', 'msgType', 'speed', 'steering', 'gear')}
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

        if self.sm.updated['navInstruction']:
            try:
                nav = self.sm['navInstruction']
                self._send_frame(protocol.MessageType.TELEMETRY_NAV, {
                    'protocolVersion': protocol.PROTOCOL_VERSION,
                    'msgType': 'NavManeuver',
                    'instruction': nav.maneuverPrimaryText,
                    'secondaryInstruction': nav.maneuverSecondaryText,
                    'type': nav.maneuverType,
                    'modifier': nav.maneuverModifier,
                    'distanceM': round(nav.maneuverDistance, 1),
                    'distanceRemainingM': round(nav.distanceRemaining, 1),
                    'timeRemainingS': round(nav.timeRemaining, 1),
                    'speedLimitMs': round(nav.speedLimit, 2) if nav.speedLimit > 0 else None,
                    'showFull': nav.showFull,
                })
            except Exception as e:
                logger.debug('%s: navInstruction telem error: %s', self._name, e)

        if self.sm.updated['navRoute']:
            try:
                route = self.sm['navRoute']
                route_id = route.routeId
                if route_id != self._last_route_id and route.coordinates:
                    self._last_route_id = route_id
                    self._send_frame(protocol.MessageType.TELEMETRY_ROUTE, {
                        'protocolVersion': protocol.PROTOCOL_VERSION,
                        'msgType': 'NavRouteGeometry',
                        'routeId': route_id,
                        'coordinates': [
                            {'lat': round(c.latitude, 6), 'lon': round(c.longitude, 6)}
                            for c in route.coordinates
                        ],
                    })
            except Exception as e:
                logger.debug('%s: navRoute telem error: %s', self._name, e)

        if self.sm.updated['selfdriveState'] or self.sm.updated['controlsState']:
            try:
                ss = self.sm['selfdriveState']
                cs_ctrl = self.sm['controlsState']
                engaged = bool(getattr(ss, 'active', getattr(cs_ctrl, 'active', False)))
                cs_v = self.sm['carState'] if 'carState' in self.sm.updated else None
                v_cruise = float(getattr(cs_ctrl, 'vCruise', getattr(cs_v, 'vCruise', 0.0) if cs_v is not None else 0.0))
                lat_active = bool(getattr(cs_ctrl, 'latActive', engaged))
                long_active = bool(getattr(cs_ctrl, 'longActive', engaged))
                self._send_frame(protocol.MessageType.TELEMETRY_ADAS, {
                    'protocolVersion': protocol.PROTOCOL_VERSION,
                    'msgType': 'ADASState',
                    'enabled': ss.enabled,
                    'state': ss.state,
                    'engaged': engaged,
                    'vCruise': round(v_cruise, 2),
                    'latActive': lat_active,
                    'longActive': long_active,
                })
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

        if self.sm.updated['deviceState']:
            try:
                ds = self.sm['deviceState']
                self._send_frame(protocol.MessageType.TELEMETRY_SYSTEM, {
                    'protocolVersion': protocol.PROTOCOL_VERSION,
                    'msgType': 'SystemHealth',
                    'cpuTempC': round(ds.cpuTempC[0], 1) if ds.cpuTempC else None,
                    'gpuTempC': round(ds.gpuTempC[0], 1) if ds.gpuTempC else None,
                    'freeSpacePercent': round(ds.freeSpacePercent, 1) if hasattr(ds, 'freeSpacePercent') else None,
                    'memoryUsagePercent': round(ds.memoryUsagePercent, 1) if hasattr(ds, 'memoryUsagePercent') else None,
                })
            except Exception as e:
                logger.debug('%s: deviceState telem error: %s', self._name, e)

        if self.sm.updated.get('alertDebug'):
            try:
                alert = self.sm['alertDebug']
                if alert.active:
                    self._send_frame(protocol.MessageType.TELEMETRY_ALERT, {
                        'protocolVersion': protocol.PROTOCOL_VERSION,
                        'msgType': 'SafetyAlert',
                        'active': alert.active,
                        'severity': alert.severity,
                        'text1': alert.text1,
                        'text2': alert.text2,
                    })
            except Exception as e:
                logger.debug('%s: alert telem error: %s', self._name, e)

        # Blind-spot feed — fused decision from controlsd (ignition_on only) plus corner presence from radar2d, or from
        # radarCornerTracks while radar2d is not published (parked, see radar_source). Emitted at telemetry cadence
        # whenever a source updates or loses liveness so radarUnknown=True is delivered even when all radar feeds stop.
        try:
            self._maybe_send_blind_spot()
        except Exception as e:
            logger.debug('%s: blindspot telem error: %s', self._name, e)

        # Radar pairing service tool — self-throttling (1 Hz open / transitions)
        self._maybe_send_radar_pair_status()

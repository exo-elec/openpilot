"""plpd: serve PLP over the USB cable (iPhone mode) while the cable link is on.

Runs beside bigmodeld, which holds the USB port as a network gadget; this binds
the comma's end of that network and answers hello, ping, locate and companion
service messages. On a comma 3 (no BLE) this is the phone's only door to the
device apart from the big-model link. Android's bulk interface is not served
here (it carries the big-model protocol; see PLP_V5_SPEC.md, section 4.1).
Standard library plus the localization and PLP companion modules; cereal and
Params are imported lazily in `main()` when present.

No cereal output for locate yet: the phone's GNSS fix and map horizon are held
in `LocateSink` for localization once the output message is decided.
"""
from __future__ import annotations

import logging
import signal
import threading
import time

from exopilot.system.plp.cable import CablePLP
from exopilot.system.plp.companion import (
  CompanionHandlers,
  apply_profile_to_params,
  apply_radar_pair_open_to_params,
  build_adas_state,
  build_vehicle_telemetry,
)
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.locate import LocateSink
from exopilot.system.plp.session import PlpSession

log = logging.getLogger('exopilot.system.plp.plpd')

REPORT_PERIOD_S = 60.0
TELEMETRY_PERIOD_S = 0.1  # 10 Hz companion telemetry pump when cereal is present

SERVICES = (('core', 1, 1), ('locate', 1, 1))


def device_hello(companion: CompanionHandlers | None = None) -> Hello:
  services = SERVICES + (companion.advertised_services() if companion is not None else ())
  return Hello(max_payload=16384, max_message=1 << 20, services=services, link='usb', payload_crc=False)


def build(sink: LocateSink, companion: CompanionHandlers | None = None, **server_kw) -> CablePLP:
  def setup(session: PlpSession) -> None:
    sink.attach(session)
    if companion is not None:
      companion.attach(session)

  return CablePLP(device_hello(companion), setup, **server_kw)


def _detect_hardware() -> str:
  try:
    from openpilot.system.hardware import HARDWARE
    return str(HARDWARE.get_device_type())
  except Exception:
    return 'unknown'


def _open_params():
  try:
    from openpilot.common.params import Params
    return Params()
  except Exception:
    return None


def _open_telemetry_submaster():
  """Build a SubMaster over whichever companion telemetry services exist on this branch."""
  try:
    import cereal.messaging as messaging
    from cereal.services import SERVICE_LIST
  except Exception:
    return None, False, False

  base = [s for s in ('carState', 'carControl', 'selfdriveState') if s in SERVICE_LIST]
  perception = [s for s in ('blindSpotAlert', 'radar2d', 'radarCornerTracks') if s in SERVICE_LIST]
  services = base + perception
  if not services:
    return None, False, False
  return messaging.SubMaster(services), ('carState' in base), bool(perception)


def _pump_telemetry(sm, server: CablePLP, companion: CompanionHandlers, params, state: dict) -> None:
  session = server.session
  if session is None or session.agreed is None:
    state['last_session'] = None
    state['last_bs_liveness'] = None
    return
  if state.get('last_session') is not session:
    state['last_session'] = session
    state['last_bs_liveness'] = None
  sm.update(0)

  if 'carState' in sm.updated and sm.updated['carState']:
    try:
      cs = sm['carState']
      companion.send_vehicle_telemetry(
        session,
        build_vehicle_telemetry(
          speed_mps=float(cs.vEgo),
          steering_angle_deg=float(cs.steeringAngleDeg),
          gear=str(cs.gearShifter),
          left_turn_signal=bool(cs.leftBlinker),
          right_turn_signal=bool(cs.rightBlinker),
          timestamp_ms=int(time.time() * 1000),  # noqa: TID251
        ),
      )
    except Exception as e:
      log.debug('plpd: vehicle telemetry error: %s', e)

  if 'selfdriveState' in sm.updated and (
    sm.updated['selfdriveState'] or sm.updated.get('carControl', False)
  ):
    try:
      ss = sm['selfdriveState']
      cc = sm['carControl'] if 'carControl' in sm.updated else None
      cs = sm['carState'] if 'carState' in sm.updated else None
      v_cruise = float(cs.vCruise) if cs is not None else 0.0
      companion.send_adas_state(
        session,
        build_adas_state(
          enabled=bool(ss.enabled),
          state=str(ss.state),
          engaged=bool(ss.active),
          v_cruise=v_cruise,
          lat_active=bool(cc.latActive) if cc is not None else False,
          long_active=bool(cc.longActive) if cc is not None else False,
        ),
      )
    except Exception as e:
      log.debug('plpd: adas state error: %s', e)

  if companion.enable_perception:
    try:
      from openpilot.selfdrive.controls.lib.side_units import SideUnitsCache, read_installed_pairs
      from openpilot.system.bluetoothd.blindspot_payload import build_blindspot_payload, radar_source
      cache = state.setdefault('side_units_cache', SideUnitsCache())
      decision_valid = bool(sm.valid.get('blindSpotAlert') and sm.alive.get('blindSpotAlert'))
      source = radar_source(sm.alive)
      liveness = (decision_valid, source)
      updated = any(sm.updated.get(name) for name in ('blindSpotAlert', 'radar2d', 'radarCornerTracks'))
      prev = state.get('last_bs_liveness')
      transitioned = prev is not None and liveness != prev
      if updated or transitioned:
        state['last_bs_liveness'] = liveness
        bsa = sm['blindSpotAlert'] if decision_valid else None
        radar2d = sm[source] if source else None
        units = cache.get(lambda: read_installed_pairs(params), time.monotonic())
        companion.send_blind_spot(session, build_blindspot_payload(bsa, radar2d, decision_valid, units))
    except Exception as e:
      log.debug('plpd: blind spot telemetry error: %s', e)


def main() -> None:
  logging.basicConfig(level=logging.INFO)
  sink = LocateSink()
  params = _open_params()
  sm, has_vehicle, has_perception = _open_telemetry_submaster()
  companion = CompanionHandlers(
    hardware=_detect_hardware(),
    requires_pairing=False,
    is_paired=True,
    enable_vehicle=has_vehicle,
    enable_drive=(params is not None or sm is not None),
    enable_perception=has_perception,
    on_profile=(lambda cmd: apply_profile_to_params(params, cmd)) if params is not None else None,
    on_radar_pair_control=(
      (lambda open_window: apply_radar_pair_open_to_params(params, open_window))
      if (params is not None and has_perception) else None
    ),
  )
  server = build(sink, companion=companion)
  stop = threading.Event()
  signal.signal(signal.SIGTERM, lambda *_: stop.set())
  signal.signal(signal.SIGINT, lambda *_: stop.set())
  server.start()
  last_report = time.monotonic()
  pump_state: dict = {}
  try:
    if sm is None:
      while not stop.wait(REPORT_PERIOD_S):
        log.info('plpd: connected=%s horizons=%d fix=%s profiles=%d',
                 server.session is not None, sink.horizons_taken, sink.latest_fix is not None, companion.profile_updates)
    else:
      while not stop.wait(TELEMETRY_PERIOD_S):
        _pump_telemetry(sm, server, companion, params, pump_state)
        now = time.monotonic()
        if now - last_report >= REPORT_PERIOD_S:
          last_report = now
          log.info('plpd: connected=%s horizons=%d fix=%s profiles=%d',
                   server.session is not None, sink.horizons_taken, sink.latest_fix is not None, companion.profile_updates)
  finally:
    server.stop()


if __name__ == '__main__':
  main()

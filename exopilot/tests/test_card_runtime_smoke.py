"""The EOP-native vehicle path must publish state and pass requests through safety."""
from pathlib import Path

from cereal import car
from openpilot.system.socketd.vehicle.protocol import CanData
from openpilot.system.socketd.vehicle.car.card import Car


def _car(tmp_path, monkeypatch):
  import openpilot.selfdrive.controls.lib.surface_quality_db as sq
  monkeypatch.setattr(sq.SurfaceQualityDB, 'DB_PATH', tmp_path / 'surface.db')
  return Car()


def test_car_state_update_accepts_empty_and_real_batches(tmp_path, monkeypatch):
  c = _car(tmp_path, monkeypatch)
  for frames in ([], [CanData(0x118, bytes(8), 0), CanData(0x3f8, bytes(8), 1)]):
    CS = c.CS.update(frames)
  assert CS.vEgo == 0.0
  c.state_publish(CS)


def test_controls_update_runs_with_a_torque_actuator(tmp_path, monkeypatch):
  c = _car(tmp_path, monkeypatch)
  CS = c.CS.update([])
  CC = car.CarControl.new_message()
  CC.enabled = True
  CC.latActive = True
  CC.actuators.torque = 0.1
  CC.actuators.steeringAngleDeg = 1.0
  c.controls_update(CS, CC)


def test_set_speed_and_engagement_follow_the_cars_cruise(tmp_path, monkeypatch):
  """Upstream's Tesla port (pcmCruise): the gateway sends the set speed in DI_state and no cruise buttons."""
  from cereal import log
  from openpilot.selfdrive.selfdrived.events import ET
  from openpilot.system.socketd import can_list_to_can_capnp
  from openpilot.system.socketd.vehicle.car import card
  from openpilot.system.socketd.vehicle.car.events import VehicleEvents
  from openpilot.system.socketd.vehicle.tesla.values import CANBUS
  from openpilot.tools.sim.lib.simulated_car import SimulatedCar
  c = _car(tmp_path, monkeypatch)
  assert c.CP.pcmCruise
  sc = SimulatedCar()
  events = VehicleEvents(c.CP)
  CC = car.CarControl.new_message()
  prev, seen = car.CarState.new_message(), {}
  try:
    for name, state, kph in (('armed', 1, 72.0), ('engaged', 2, 72.0), ('raised', 2, 90.0), ('off', 1, 90.0)):
      frame = CanData(0x286, sc._pack_di_state(cruise_state=state, digital_speed=kph), CANBUS.party)
      monkeypatch.setattr(card.messaging, 'drain_sock_raw', lambda *a, frame=frame, **k: [can_list_to_can_capnp([frame]).to_bytes()])
      for _ in range(3):
        CS = c.state_update()
      ev = events.update(CS, prev, CC)
      seen[name] = (round(CS.vCruise), round(CS.vCruiseCluster), log.OnroadEvent.EventName.pcmEnable in ev.names,
                    ev.contains(ET.USER_DISABLE))
      prev = CS
  finally:
    sc.close()
  assert seen['engaged'] == (72, 72, True, False) and seen['raised'] == (90, 90, False, False)
  assert seen['off'][3] and not seen['armed'][2]


def test_openpilot_does_not_cancel_the_cruise_it_is_engaged_with(tmp_path, monkeypatch):
  CP = _car(tmp_path, monkeypatch).CP
  source = (Path(__file__).resolve().parents[2] / 'selfdrive/controls/controlsd.py').read_text()
  assert 'CC.cruiseControl.cancel = CS.cruiseState.enabled and (not CC.enabled or not self.CP.pcmCruise)' in source
  cancel = lambda cruise, engaged: cruise and (not engaged or not CP.pcmCruise)  # noqa: E731
  assert not cancel(True, True) and cancel(True, False)


def test_can_batches_decode_as_the_socket_delivers_them():
  """socketd's loop gets raw bytes; the decoder used to raise on every one of them."""
  from openpilot.system.socketd import can_capnp_to_list, can_list_to_can_capnp
  frames = [(0x286, bytes(range(8)), 0), (0x118, bytes(8), 2)]
  msg = can_list_to_can_capnp(frames)
  assert can_capnp_to_list([msg.to_bytes()] * 2) == frames * 2
  assert can_capnp_to_list(msg) == can_capnp_to_list(msg.as_reader()) == frames
  assert can_capnp_to_list([b'junk']) == []

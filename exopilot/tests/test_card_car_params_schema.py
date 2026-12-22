"""card.py's CarParams builder must only write members that exist in opendbc's car.capnp."""
from cereal import car
from openpilot.selfdrive.controls.lib.longcontrol import LongControl
from openpilot.system.socketd.vehicle.car.card import Car


class _Params:
  def get(self, key, *args, **kwargs):
    return None

  def get_bool(self, key, *args, **kwargs):
    return False


def _build(openpilot_enabled):
  card = Car.__new__(Car)
  card.params = _Params()
  if openpilot_enabled:
    card.params.get_bool = lambda key, *a, **k: key == "OpenpilotEnabledToggle"
  return Car._get_vehicle_params(card)


def test_car_params_build_and_serialise():
  cp = _build(openpilot_enabled=False)
  cp.to_bytes()
  assert cp.carFingerprint == "TESLA_MODEL_3"


def test_safety_model_stays_in_the_slot_the_fork_used_and_safety_configs_stay_empty():
  # selfdrived compares panda safety state against CP.safetyConfigs; populating it would add a mismatch check.
  cp = _build(openpilot_enabled=True)
  assert len(cp.safetyConfigs) == 0
  assert str(cp.deprecated.safetyModel) == "tesla"
  assert str(_build(openpilot_enabled=False).deprecated.safetyModel) == "noOutput"


def _long_control():
  # through bytes, as controlsd reads CarParams from the param store
  with car.CarParams.from_bytes(_build(openpilot_enabled=True).to_bytes()) as cp:
    return LongControl(cp.as_builder().as_reader())


def _drive(loc, a_target, should_stop, frames, v_ego=15.0, a_ego=0.0):
  cs = car.CarState.new_message(vEgo=v_ego, aEgo=a_ego)
  for _ in range(frames):
    out = loc.update(True, cs, a_target, should_stop, (-3.48, 2.0))
  return float(out)


def test_longitudinal_control_passes_the_planned_accel_through():
  # Upstream Tesla: feedforward 1.0, no P or I; the car closes the accel loop itself.
  for a_target in (1.0, 0.0, -1.5, -3.0):
    assert abs(_drive(_long_control(), a_target, False, 200, a_ego=0.4) - a_target) < 1e-6


def test_stopping_builds_up_and_holds_the_brake():
  out = _drive(_long_control(), 0.0, True, 1000, v_ego=0.0)
  assert -2.05 < out <= -2.0


def test_longitudinal_tuning_is_upstreams():
  cp = _build(openpilot_enabled=True)
  assert cp.stopAccel == -2.0
  assert abs(cp.longitudinalActuatorDelay - 0.15) < 1e-6

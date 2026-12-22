from types import SimpleNamespace

from exopilot.selfdrive.controls.lib.vtsc import VTSC, VTSCState

V_EGO = 25.0  # m/s, well above MIN_VELOCITY


def model(rate_z, v_x=None, n=10):
  velocities = v_x if v_x is not None else [V_EGO] * n
  return SimpleNamespace(
    orientationRate=SimpleNamespace(z=[rate_z] * n),
    velocity=SimpleNamespace(x=velocities),
  )


def feed(ctrl, rate_z, v_ego=V_EGO, n=30, enabled=True):
  result = None
  for _ in range(n):
    result = ctrl.update(v_ego, model(rate_z), enabled=enabled)
  return result


def test_straight_road_stays_enabled_with_no_target():
  ctrl = VTSC()
  result = feed(ctrl, rate_z=0.0)
  assert result.state == VTSCState.ENABLED
  assert result.target_speed is None


def test_sustained_curve_enters_turning_and_produces_target():
  ctrl = VTSC()
  # A steady high yaw rate at speed keeps predicted lat accel above the
  # entering/turning thresholds. One state transition per update() call:
  # call 1 DISABLED->ENABLED, call 2 ENABLED->ENTERING, call 3
  # ENTERING->TURNING (current=2.5 >= TURNING_LAT_ACC=1.6), then holds
  # TURNING for the remaining calls (current never drops to <= 1.3).
  result = feed(ctrl, rate_z=0.1, n=30)  # |0.1| * 25 m/s = 2.5 m/s^2 predicted
  assert result.state == VTSCState.TURNING
  assert result.target_speed is not None
  assert result.target_speed > 0.0


def test_disabled_forces_disabled_state_and_no_target():
  ctrl = VTSC()
  result = feed(ctrl, rate_z=0.1, enabled=False)
  assert result.state == VTSCState.DISABLED
  assert result.target_speed is None


def test_below_min_velocity_forces_disabled_state():
  ctrl = VTSC()
  result = feed(ctrl, rate_z=0.1, v_ego=VTSC.MIN_VELOCITY - 1.0)
  assert result.state == VTSCState.DISABLED
  assert result.target_speed is None


def test_leaving_curve_returns_toward_enabled():
  ctrl = VTSC()
  feed(ctrl, rate_z=0.1, n=30)  # get into TURNING (see test above)
  # curve ends: call 1 TURNING->LEAVING (current=0 <= LEAVING_LAT_ACC=1.3),
  # call 2 LEAVING->ENABLED (current=0 < ENABLED_LAT_ACC=1.1), then holds
  # ENABLED for the remaining calls.
  result = feed(ctrl, rate_z=0.0, n=5)
  assert result.state == VTSCState.ENABLED
  assert result.target_speed is None


def test_sees_a_curve_beyond_the_first_second_and_the_models_own_braking_does_not_hide_it():
  # straight for the first second, then a 50 m radius while the plan slows to 9 m/s
  v = [25.0] * 11 + [9.0] * 22
  m = SimpleNamespace(orientationRate=SimpleNamespace(z=[0.0] * 11 + [9.0 / 50] * 22), velocity=SimpleNamespace(x=v))
  ctrl = VTSC()
  for _ in range(5):
    result = ctrl.update(25.0, m, enabled=True)
  assert result.target_speed is not None and result.target_speed < 15.0


def test_yaw_noise_in_a_plan_that_stops_is_not_a_curve():
  v = [12.0 - 0.5 * i for i in range(22)] + [1.05] * 11
  m = SimpleNamespace(orientationRate=SimpleNamespace(z=[0.0] * 20 + [0.01] * 13), velocity=SimpleNamespace(x=v))
  ctrl = VTSC()
  for _ in range(10):
    result = ctrl.update(12.0, m, enabled=True)
  assert result.target_speed is None

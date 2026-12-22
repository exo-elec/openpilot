"""The rule channel steering and braking a MetaDrive 3D car next to a second, scripted 3D car.

Same loop as exopilot/tools/closed_loop_sim.py (SharedPathdHost -> capnp pathAdjust -> SubMaster -> apply_curvature /
apply_accel -> clip_curvature), but the plant is MetaDrive's Bullet vehicle and the other car is a second Bullet body moved at a scripted velocity.
Perception is ground truth turned into messages: comma's minimal MetaDrive wheel has no car meshes, so the second car
exists for physics only and no camera could see it. The driving policy is the same stand-in.

Needs MetaDrive and a display (headless: `xvfb-run -a`, with LIBGL_ALWAYS_INDIRECT unset). One test per process is safest:
a failed engine start makes the next one fail too.
"""
import os

import numpy as np
import pytest

pytest.importorskip('metadrive')
pytest.importorskip('msgq.ipc_pyx', reason='needs msgq (scons msgq_repo)')
if not os.environ.get('DISPLAY'):
  pytest.skip('MetaDrive needs a display (xvfb-run -a)', allow_module_level=True)

from exopilot.selfdrive.controls.lib import rule_channel
from exopilot.tests.test_closed_loop_sim import curvature_before_2707bd6c
from exopilot.tests.test_eop10_metadrive_model_loop import _steer_for_curvature
from exopilot.tools.closed_loop_sim import CEILINGS, DT_CTRL, FRAME, LANE_WIDTH, Scenario, World, simulate
from exopilot.tools.sim_scenarios import Actor

SPEED = 18.0                   # m/s; MetaDrive's default car tops out at 80 km/h
PRIMARY = CEILINGS['primary_both']


class MetaDriveWorld(World):
  """World with MetaDrive as the plant: state is read back from the engine every 50 ms, commands go in at 20 Hz."""

  def __init__(self, sc: Scenario, env):
    from exopilot.tests.test_eop10_metadrive_loop import _PedalPI, _warmup_to_speed
    super().__init__(sc)
    self.env, self.n, self.crashed, self.pedal = env, 0, False, _PedalPI()
    _warmup_to_speed(env, sc.speed, max_steps=300)
    self.lane = env.vehicle.lane
    self.s0 = float(self.lane.local_coordinates(env.vehicle.position)[0])
    self._read_ego()
    self.cars = [self._spawn(a) for a in self.actors]           # rigid bodies moved at a scripted velocity, not driven

  def _spawn(self, a: Actor):
    from metadrive.component.vehicle.vehicle_type import DefaultVehicle, XLVehicle
    s = self.s0 + a.x
    lat = -a.y                                                   # MetaDrive's lateral coordinate is right positive
    cfg = self.env.config['vehicle_config'].copy()
    cfg.update(dict(spawn_lane_index=self.lane.index, spawn_longitude=s, spawn_lateral=lat, enable_reverse=False))
    return self.env.engine.spawn_object(XLVehicle if a.name == 'truck' else DefaultVehicle, vehicle_config=cfg,
                                        position=self.lane.position(s, lat), heading=self.lane.heading_theta_at(s))

  def _read_ego(self):
    v = float(self.env.vehicle.speed)
    self.a, self.v = (v - self.v) / (DT_CTRL * FRAME) if self.n else 0.0, v
    s, lat = self.lane.local_coordinates(self.env.vehicle.position)
    psi = float(self.env.vehicle.heading_theta - self.lane.heading_theta_at(s))
    self.curv = -(psi - self.psi) / (DT_CTRL * FRAME) / max(v, 1.0) if self.n else 0.0
    self.s, self.e, self.psi = float(s) - self.s0, -float(lat), psi

  def step(self, curv_cmd: float, accel_cmd: float, t: float) -> None:
    self.n += 1
    if self.n % FRAME:
      return
    ahead, right = self.lane.direction, self.lane.direction_lateral
    for car, a in zip(self.cars, self.actors, strict=True):
      if a.cut_start is not None and t >= a.cut_start:
        a.vy = a.cut_vy if a.y > a.cut_stop_y else 0.0            # the test's car cuts in from the left
      velocity = ahead * a.v - right * a.vy
      car.set_velocity(velocity, float(np.linalg.norm(velocity)))
    self.env.step([_steer_for_curvature(curv_cmd), self.pedal.step(accel_cmd, self.a)])
    self.crashed |= bool(self.env.vehicle.crash_vehicle)
    self._read_ego()
    for car, a in zip(self.cars, self.actors, strict=True):
      s, lat = self.lane.local_coordinates(car.position)
      a.x, a.y = float(s) - self.s0, -float(lat)


def drive(actor: Actor, ceiling: int, seconds: float = 8.0) -> dict:
  from metadrive.envs.metadrive_env import MetaDriveEnv
  from exopilot.tests.test_eop10_metadrive_loop import _straight_env_config
  config = _straight_env_config()
  config['map_config']['lane_width'] = LANE_WIDTH
  env = MetaDriveEnv(config)
  try:
    env.reset()
    sc = Scenario([actor], SPEED, seconds=seconds)
    w = MetaDriveWorld(sc, env)
    r = simulate(sc, ceiling, world=w)
    r['crashed'] = w.crashed
    print(f"METADRIVE_REPORT EOP10 RULE_CHANNEL: ceiling={ceiling} {r}")
    return r
  finally:
    env.close()


def truck(side: int) -> Actor:
  return Actor('truck', 0.0, side * 3.0, SPEED, width=2.5)      # MetaDrive's XL vehicle, 2.3 m wide


@pytest.mark.slow
@pytest.mark.parametrize('side', (1, -1))
def test_rule_channel_moves_a_3d_car_away_from_a_truck(side):
  r = drive(truck(side), PRIMARY)
  assert r['final_offset'] * side < -0.1 and not r['crashed'] and r['overlap_s'] == 0.0 and r['lane_departure'] == 0.0


@pytest.mark.slow
def test_the_old_sign_error_moves_the_3d_car_toward_the_truck(monkeypatch):
  monkeypatch.setattr(rule_channel.RuleChannelConsumer, 'curvature', curvature_before_2707bd6c)
  r = drive(truck(1), PRIMARY, seconds=4.0)
  assert r['crashed']                                      # 0.8 m apart to begin with


@pytest.mark.slow
def test_3d_cut_in_keeps_more_distance_than_the_stand_in_policy():
  """The pedal follower can brake harder than the 2.5 m/s^2 asked for, so this compares the two; it is no stopping-distance claim."""
  actor = Actor('car', 22.0, 3.5, 13.0, cut_start=1.0, cut_vy=-1.0, cut_stop_y=0.0)
  base, rule = (drive(actor, c, seconds=10.0) for c in (0, PRIMARY))
  assert not rule['crashed'] and rule['overlap_s'] == 0.0 and rule['min_gap'] > base['min_gap'] + 1.0

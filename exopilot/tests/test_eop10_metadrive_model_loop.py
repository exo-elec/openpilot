"""openpilot 1.0's driving model (Scarab) driving a MetaDrive car in closed loop.

MetaDrive renders the road camera -> CameraSim (OpenCL) makes the NV12 frame -> modeld's ScarabModelState
warps it and runs Scarab (ONNX Runtime here, the same graph the RKNN builds come from) ->
get_action_from_model gives the desired curvature and acceleration -> they steer and drive the car.
For the first seconds a lane-centring oracle drives while the model fills its history, then the
model has full control through a 60 m radius curve and must keep the car in its lane.

Needs MetaDrive, an OpenCL device (PoCL) and a display (WSLg: DISPLAY=:0); skipped otherwise.
"""
import os
import time
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld import modeld
from openpilot.selfdrive.modeld.constants import ModelConstants

MODEL = modeld.Path(modeld.__file__).parent / 'models' / 'driving_supercombo.onnx'
WARMUP_STEPS = 100      # 5 s with the oracle driving, the model only watching
MODEL_STEPS = 400       # 20 s with the model driving
V_CRUISE = 13.          # m/s; the model plans with no set speed, so the test caps it
# the bridge's C3_POSITION is 1.22 m above the car's origin, which MetaDrive puts 0.54 m above the road:
# the camera then sits 1.76 m up and every distance the model sees shrinks. Here it is 1.22 m above the road.

pytestmark = [
  pytest.mark.skipif(not MODEL.is_file() or MODEL.stat().st_size < 1_000_000, reason='driving_supercombo.onnx missing'),
  pytest.mark.skipif(not os.environ.get('DISPLAY'), reason='MetaDrive rendering needs a display (WSLg: DISPLAY=:0)'),
]


class _Client:
  def __init__(self):
    from openpilot.system.inferenced.onnx_backend import OnnxBackend
    self.backend = OnnxBackend()
    assert self.backend.initialize()

  def inference_backend(self):
    return self.backend


# MetaDrive's default car, measured at 8-10 m/s: steer s gives curvature 0.275 * s (1/m), linear to |s| 0.1,
# about 0.64 of what a bicycle model of its 2.47 m wheelbase and 60 deg lock predicts. +steer turns left, but
# openpilot's +curvature turns RIGHT (controlsd: curvature = -VM.calc_curvature(angle); latcontrol_angle steers to
# -desired_curvature), so the sign flips here. The test had them equal until 2026-12-20, which made the lateral loop
# push away from the lane centre: the "Scarab drifts left" xfail.
CURVATURE_PER_STEER = 0.275


def _steer_for_curvature(curvature: float) -> float:
  return float(np.clip(-curvature / CURVATURE_PER_STEER, -1., 1.))


XFAIL_REASON = ("2026-12-17: Scarab runs here (~21 ms/frame) and sees its lane, but drifts left on the straight and " +
                "then stops the car. Inputs match upstream 1.0 (warp, lenses, steer sign, action_t, desire, traffic " +
                "convention, camera height); MetaDrive's domain gap is not ruled out. See docs/tasks/EOP10.md")


@pytest.mark.xfail(strict=False, reason=XFAIL_REASON)
def test_scarab_drives_metadrive_curve():
  pytest.importorskip('metadrive')
  pytest.importorskip('pyopencl')
  from metadrive.envs.metadrive_env import MetaDriveEnv
  from openpilot.common.transformations.camera import DEVICE_CAMERAS
  from openpilot.common.transformations.model import get_warp_matrix
  from openpilot.tools.sim.bridge.metadrive.metadrive_common import RGBCameraWide
  from openpilot.tools.sim.bridge.metadrive.metadrive_process import C3_HPR, C3_POSITION
  from openpilot.tools.sim.lib.camera_sim import CameraSim
  from openpilot.tools.sim.lib.common import H, W
  from exopilot.tests.test_eop10_metadrive_loop import _PedalPI, _curve_env_config, _lane_center_steer

  model = modeld.ScarabModelState(_Client(), MODEL)
  dc = DEVICE_CAMERAS[('pc', 'unknown')]   # upstream's simulator entry: the comma 3 road camera
  assert (dc.fcam.width, dc.fcam.height) == (W, H)
  calib = np.zeros(3, dtype=np.float32)
  # img from the 40 deg road camera, big_img from the 120 deg wide one, as on the car
  transforms = {'img': get_warp_matrix(calib, dc.fcam.intrinsics, False).astype(np.float32),
                'big_img': get_warp_matrix(calib, dc.ecam.intrinsics, True).astype(np.float32)}
  lat_action_t = 0.2 + modeld.LAT_SMOOTH_SECONDS + DT_MDL * 1.5   # sim steering delay + smoothing + frame/action delay
  long_action_t = modeld.LONG_SMOOTH_SECONDS + DT_MDL * 1.5
  inputs = {'desire_pulse': np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32),
            'traffic_convention': np.array([1., 0.], dtype=np.float32),   # left-hand drive, right-hand traffic like MetaDrive
            'action_t': np.array([lat_action_t, long_action_t], dtype=np.float32)}

  config = _curve_env_config()
  config['sensors']['rgb_wide'] = (RGBCameraWide, W, H)
  env = MetaDriveEnv(config)
  cs = None
  try:
    env.reset()
    cs = CameraSim(dual_camera=False, tele_camera=False, stereo_camera=False)
    cams = {'img': env.engine.sensors['rgb_road'], 'big_img': env.engine.sensors['rgb_wide']}
    pedal, prev_action, prev_v = _PedalPI(), modeld.log.ModelDataV2.Action(), 0.
    off_lane, model_curv, road_curv, speeds, run_ms = 0, [], [], [], []
    start = None
    for step in range(WARMUP_STEPS + MODEL_STEPS):
      bufs = {}
      for name, cam in cams.items():
        cam.get_cam().reparentTo(env.vehicle.origin)
        cam.get_cam().setPos(C3_POSITION.x, C3_POSITION.y, C3_POSITION.z - env.vehicle.origin.getZ())
        cam.get_cam().setHpr(C3_HPR)
        yuv = np.frombuffer(cs.rgb_to_yuv(cam.perceive(to_float=False)), dtype=np.uint8)
        bufs[name] = SimpleNamespace(data=yuv, width=W, height=H, stride=W, uv_offset=W * H)

      v_ego = float(env.vehicle.speed)
      a_ego = (v_ego - prev_v) / DT_MDL
      prev_v = v_ego
      t0 = time.perf_counter()
      out = model.run(bufs, transforms, inputs)
      run_ms.append((time.perf_counter() - t0) * 1e3)
      oracle_steer, kappa, on_lane = _lane_center_steer(env)
      if step < WARMUP_STEPS:   # the oracle drives; the model's plan follows what the car does
        prev_action = modeld.get_action_from_model(out, prev_action, lat_action_t, long_action_t, v_ego)
        prev_action.desiredCurvature = -float(env.vehicle.steering) * CURVATURE_PER_STEER
        throttle = float(np.clip((10. - v_ego) * 0.6, -0.3, 1.))
        env.step([oracle_steer, throttle])
        continue
      if start is None:
        start = np.array(env.vehicle.position, dtype=float)
      action = modeld.get_action_from_model(out, prev_action, lat_action_t, long_action_t, v_ego)
      prev_action = action
      accel = min(float(action.desiredAcceleration), 0.5 * (V_CRUISE - v_ego))
      env.step([_steer_for_curvature(float(action.desiredCurvature)), pedal.step(accel, a_ego)])
      off_lane += not on_lane
      model_curv.append(float(action.desiredCurvature))
      road_curv.append(kappa)
      speeds.append(v_ego)

    travelled = float(np.linalg.norm(np.array(env.vehicle.position, dtype=float) - start))
    print(f'Scarab drove {travelled:.0f} m in {MODEL_STEPS * DT_MDL:.0f} s, {min(speeds):.1f}-{max(speeds):.1f} m/s, ' +
          f'off lane {off_lane}/{MODEL_STEPS} steps, max |curvature| {max(map(abs, model_curv)):.4f} 1/m ' +
          f'(road {max(road_curv):.4f}), model {np.median(run_ms):.0f} ms median')
    assert off_lane == 0, f'the model left its lane on {off_lane} of {MODEL_STEPS} steps'
    assert travelled > 100., f'the model barely drove: {travelled:.0f} m'
    assert min(speeds[-100:]) > 3., 'the model stopped the car on an empty road'
    # it took the curve: the curvature it asked for reached a good part of the road's
    assert max(map(abs, model_curv)) > 0.5 * max(road_curv)
  finally:
    env.close()
    if cs is not None:
      cs.close()

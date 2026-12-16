#!/usr/bin/env python3
"""modeld on the Rockchip boards: openpilot 1.0's driving model, structured as upstream v1.0's modeld.

- Scarab (the 1.0 small model) runs on the NPU through the inferenced HAL (RKNN; ONNX Runtime on a PC).
  A board without a Scarab build runs the earlier split KA2 pair instead.
- Springbok (the 1.0 big model) runs on a Chestnut AMD eGPU when one is attached, loaded and handed back
  as upstream does: any failure falls back to the on-board model.

Upstream warps the raw camera frames on the model's device, with a tinygrad warp compiled for the comma 3
cameras. These boards have other cameras and the NPU reads host memory, so frames are warped on the CPU
with the same warp (warp.py) and every model takes warped frames.
"""
import os
os.environ['GMMU'] = '0'  # for chestnut fast loading
os.environ.setdefault('AM_POWER_LIMIT', '100')
import base64
import ctypes
import gc
import lzma
import math
import pickle
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from functools import cached_property
from pathlib import Path

import numpy as np
import cereal.messaging as messaging
from cereal import car, log
from cereal.messaging import PubMaster, SubMaster
from cereal.services import SERVICE_LIST
from msgq.visionipc import VisionIpcClient, VisionStreamType, VisionBuf

from openpilot.common.swaglog import cloudlog
from openpilot.common.params import Params
from openpilot.common.hardware.usb import cable_connected, usb_host_connected
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import config_realtime_process, DT_MDL
from openpilot.common.core_config import set_daemon_affinity
from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.controls.lib.drive_helpers import get_accel_from_plan, should_stop, smooth_value, get_curvature_from_plan
from openpilot.selfdrive.modeld.parse_model_outputs import Parser
from openpilot.selfdrive.modeld.fill_model_msg import fill_model_msg, fill_pose_msg, PublishState
from openpilot.selfdrive.modeld.constants import ModelConstants, Plan
from openpilot.selfdrive.modeld.helpers import chestnut_present, modeld_pkl_path, load_oob, wait_for_chestnut
from openpilot.selfdrive.modeld.runners import create_driving_runner, DrivingRunner
from openpilot.selfdrive.modeld.runners.rknn_platform import detect_platform, get_core_mask, rknn_soc_tag
from openpilot.selfdrive.modeld.runners.supercombo_runner import SIDECAR_NAME, SupercomboRunner, supercombo_spec
from openpilot.selfdrive.modeld.warp import FRAME_SHAPE, warp_buf
from openpilot.system.hardware import HARDWARE
from openpilot.system.inferenced import InferenceClient

PROCESS_NAME = "selfdrive.modeld.modeld"
SEND_RAW_PRED = os.getenv('SEND_RAW_PRED')

LAT_SMOOTH_SECONDS = 0.0
KA2_LAT_SMOOTH_SECONDS = 0.1  # 0.10's value, for the plan-based KA2 path
LONG_SMOOTH_SECONDS = 0.3
MIN_LAT_CONTROL_SPEED = 0.3
BIG_MODEL_TIMEOUT = 60

# Repo-level models directory (relative to openpilot root)
_REPO_MODELS = Path(__file__).parent.parent.parent.parent / "models"


UNPACKED_MODELS = Path("/data/openpilot/models")


def _unpack_xz(packed: Path) -> Path | None:
  """Unpack model.rknn.xz once (git stores builds over 100 MB compressed), beside it or in UNPACKED_MODELS."""
  for out in (packed.with_suffix(""), UNPACKED_MODELS / packed.with_suffix("").name):
    try:
      if out.exists() and out.stat().st_mtime >= packed.stat().st_mtime:
        return out
      out.parent.mkdir(parents=True, exist_ok=True)
      tmp = out.with_name(out.name + ".tmp")
      with lzma.open(packed) as src, open(tmp, "wb") as dst:
        while chunk := src.read(1 << 20):
          dst.write(chunk)
      os.replace(tmp, out)
      cloudlog.warning(f"unpacked {packed} to {out}")
      return out
    except OSError:
      cloudlog.exception(f"cannot unpack {packed} to {out}")
  return None


def _resolve_model(name: str) -> Path | None:
  """Find a model file, RKNN first on the board and ONNX first on a PC."""
  os_version = HARDWARE.get_os_version() or ""
  is_arm = "aarch64" in os_version or "arm" in os_version
  exts = (".rknn", ".onnx") if is_arm else (".onnx", ".rknn")
  for base in (UNPACKED_MODELS, _REPO_MODELS, Path(__file__).parent / "models"):
    for ext in exts:
      for p in (base / ext[1:] / f"{name}{ext}", base / f"{name}{ext}"):
        if p.exists():
          return p
        packed = p.with_name(p.name + ".xz")
        if ext == ".rknn" and packed.exists() and (unpacked := _unpack_xz(packed)) is not None:
          return unpacked
  return None


def _resolve_metadata(name: str) -> Path:
  for candidate in (_REPO_MODELS / "onnx" / f"{name}_metadata.pkl", Path(__file__).parent / "models" / f"{name}_metadata.pkl"):
    if candidate.exists():
      return candidate
  return Path(__file__).parent / "models" / f"{name}_metadata.pkl"


def chestnut_compiled() -> bool:
  # Springbok only: its warps are for the comma 3 cameras and are not used here (warp.py)
  return modeld_pkl_path(True).is_file()


def get_action_from_model(model_output: dict[str, np.ndarray], prev_action: log.ModelDataV2.Action,
                          lat_action_t: float, long_action_t: float, v_ego: float) -> log.ModelDataV2.Action:
  if 'action' in model_output:  # openpilot 1.0's action head
    desired_accel = model_output['action'][0,1]
    desired_curvature = model_output['action'][0,0] / (max(2.5, v_ego))**2
  else:  # KA2: from the plan, as 0.10 did
    plan = model_output['plan'][0]
    desired_accel, _ = get_accel_from_plan(plan[:,Plan.VELOCITY][:,0], plan[:,Plan.ACCELERATION][:,0],
                                           ModelConstants.T_IDXS, action_t=long_action_t)
    desired_curvature = get_curvature_from_plan(plan[:,Plan.T_FROM_CURRENT_EULER][:,2], plan[:,Plan.ORIENTATION_RATE][:,2],
                                                ModelConstants.T_IDXS, v_ego, lat_action_t)
  stop = should_stop(v_ego, desired_accel)
  desired_accel = smooth_value(desired_accel, prev_action.desiredAcceleration, LONG_SMOOTH_SECONDS)
  if v_ego > MIN_LAT_CONTROL_SPEED:
    lat_smooth = LAT_SMOOTH_SECONDS if 'action' in model_output else KA2_LAT_SMOOTH_SECONDS
    desired_curvature = smooth_value(desired_curvature, prev_action.desiredCurvature, lat_smooth)
  else:
    desired_curvature = prev_action.desiredCurvature

  return log.ModelDataV2.Action(desiredCurvature=float(desired_curvature),
                                desiredAcceleration=float(desired_accel),
                                shouldStop=bool(stop))


class ChestnutGpuState:
  # GPU metrics require modeld's GPU context (upstream v1.0, unchanged)
  def __init__(self, pm: PubMaster, big: bool):
    self.pm = pm
    self.big = big
    self.valid = True
    self.sends = 0
    self.metrics = {}

  @cached_property
  def power_limit(self) -> int:
    from tinygrad.device import Device
    smu = Device["AMD"].iface.dev_impl.smu
    return smu._send_msg(smu.smu_mod.PPSMC_MSG_GetPptLimit, 0, read_back_arg=True, timeout=100)

  def send(self) -> None:
    from tinygrad.device import Device
    msg = messaging.new_message('chestnutGpuState')
    state = msg.chestnutGpuState
    self.sends += 1
    if self.big and "AMD" in Device._opened_devices and self.sends % 100 == 1:
      try:
        smu = Device["AMD"].iface.dev_impl.smu
        metrics_t = smu.smu_mod.SmuMetricsExternal_t
        smu._send_msg(smu.smu_mod.PPSMC_MSG_TransferTableSmu2Dram, smu.smu_mod.TABLE_SMU_METRICS, timeout=100)
        metrics_buf = bytearray(smu.adev.vram.view(smu.driver_table_paddr, ctypes.sizeof(metrics_t))[:])
        metrics = metrics_t.from_buffer(metrics_buf).SmuMetrics
        self.metrics = {'tempC': metrics.AvgTemperature[smu.smu_mod.TEMP_HOTSPOT],
                        'memoryTempC': metrics.AvgTemperature[smu.smu_mod.TEMP_MEM],
                        'powerDrawW': metrics.AverageSocketPower,
                        'powerLimitW': self.power_limit,
                        'gpuUsagePercent': metrics.AverageGfxActivity,
                        'gpuClockMhz': metrics.AverageGfxclkFrequencyPostDs,
                        'fanSpeedRpm': metrics.AvgFanRpm}
        self.valid = True
      except Exception:
        if self.valid:
          cloudlog.exception("chestnut state read failed")
        self.valid = False
        self.metrics.clear()
    if self.big:
      for k, v in self.metrics.items():
        setattr(state, k, v)

    msg.valid = not self.big or (self.valid and bool(self.metrics))
    self.pm.send('chestnutGpuState', msg)


class FrameMeta:
  frame_id: int = 0
  timestamp_sof: int = 0
  timestamp_eof: int = 0

  def __init__(self, vipc=None):
    if vipc is not None:
      self.frame_id, self.timestamp_sof, self.timestamp_eof = vipc.frame_id, vipc.timestamp_sof, vipc.timestamp_eof


def _desire_pulse(inputs: dict[str, np.ndarray], prev_desire: np.ndarray) -> np.ndarray:
  # Model decides when action is completed, so desire input is just a pulse triggered on rising edge
  inputs['desire_pulse'][0] = 0
  desire = np.where(inputs['desire_pulse'] - prev_desire > .99, inputs['desire_pulse'], 0)
  prev_desire[:] = inputs['desire_pulse']
  return desire


class BigModelState:
  """Springbok on the Chestnut: upstream v1.0's ModelState, given warped frames instead of raw ones."""
  chestnut = True

  def __init__(self):
    from tinygrad.codegen.compile import lower_and_compile
    from tinygrad.dtype import dtypes
    from tinygrad.engine.jit import CapturedJit
    from tinygrad.helpers import round_up
    from tinygrad.tensor import Tensor
    from tinygrad.uop.ops import UOp

    def input_view(buffer, shape, dtype, offset):
      view = buffer.view(math.prod(shape) * dtype.itemsize, offset).ensure_allocated()
      return Tensor(UOp.from_buffer(view, dtype)).reshape(shape)

    def compile_copy(tensor):
      fn, externs = Tensor.export(tensor)
      jit = CapturedJit(tensor, Tensor.compile(fn), externs, [], [], {})
      return lambda: jit([], {})

    jits = load_oob(modeld_pkl_path(True), True)
    self.model_device = jits['input_specs']['new_img'][2]
    self.input_shapes = {name: (shape, np.dtype(dtype)) for name, (shape, dtype, _) in jits['input_specs'].items()}
    self.state_pairs = {name: f'next_{name}' for name in self.input_shapes if f'next_{name}' in jits['metadata']['output_shapes']}
    self.vision_input_names = ('img', 'big_img')
    self.output_slices = pickle.loads(base64.b64decode(jits['metadata']['metadata']['output_slices']))
    self.prev_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)

    # Pack host inputs, warped frames included, into one upload to reduce USB transfer overhead for the eGPU.
    self.input_queues = {name: Tensor(np.zeros(shape, dtype=dtype), device=self.model_device).realize()
                         for name, (shape, dtype) in self.input_shapes.items() if name in self.state_pairs}
    shapes = {name: shape for name, (shape, _) in self.input_shapes.items() if name not in self.state_pairs and name != 'new_img'}
    npy_size = sum(round_up(math.prod(shape) * 4, 128) for shape in shapes.values())
    img_shape = self.input_shapes['new_img'][0]
    self.packed_input = np.zeros(npy_size + math.prod(img_shape), dtype=np.uint8)
    self.input_device = Tensor(self.packed_input, device='NPY').to(self.model_device)
    self.copy_inputs = compile_copy(self.input_device)
    self.copy_inputs()
    self.npy = {}
    offset = 0
    for name, shape in shapes.items():
      self.npy[name] = np.ndarray(shape, dtype=np.float32, buffer=self.packed_input, offset=offset)
      self.input_queues[name] = input_view(self.input_device._buffer(), shape, dtypes.float32, offset)
      offset += round_up(self.npy[name].nbytes, 128)
    self.new_img = self.packed_input[npy_size:].reshape(img_shape)
    self.input_queues['new_img'] = input_view(self.input_device._buffer(), img_shape, dtypes.uint8, npy_size)

    self.run_model = jits['run']
    self.run_model.captured._linear = lower_and_compile(self.run_model.captured._linear)
    self.outputs = {name: Tensor(np.zeros(shape, dtype=dtype), device=device).realize() for name, (shape, dtype, device) in jits['output_specs'].items()}
    self.copy_outputs = compile_copy(self.outputs['outputs'].to('CPU'))
    self.parser = Parser()

  def run(self, bufs: Mapping[str, VisionBuf], transforms: dict[str, np.ndarray],
          inputs: dict[str, np.ndarray], after_enqueue: Callable[[], None] | None = None) -> dict[str, np.ndarray]:
    from tinygrad.device import Device
    for i, key in enumerate(self.vision_input_names):
      self.new_img[i] = warp_buf(bufs[key], transforms[key])
    self.npy['desire'][:] = _desire_pulse(inputs, self.prev_desire)
    self.npy['traffic_convention'][:] = inputs['traffic_convention']
    self.npy['action_t'][:] = inputs['action_t']

    self.copy_inputs()
    self.run_model(output_buffers=self.outputs, **self.input_queues)
    if (err := Device[str(self.outputs['outputs'].device)].error_state.host.view(fmt='q')[0]):
      raise RuntimeError(f"chestnut failed with {err}")
    if after_enqueue is not None:
      after_enqueue()
    model_output = self.copy_outputs().numpy()[0]
    if not np.all(np.isfinite(model_output)):
      raise RuntimeError("model output not finite")
    for name, next_name in self.state_pairs.items():
      self.input_queues[name], self.outputs[next_name] = self.outputs[next_name], self.input_queues[name]
    outputs_dict = self.parser.parse_outputs({k: model_output[np.newaxis, v] for k, v in self.output_slices.items()})
    if SEND_RAW_PRED:
      outputs_dict['raw_pred'] = model_output.copy()
    return outputs_dict

  def warmup(self) -> None:
    self.new_img[:] = 0
    for arr in self.npy.values():
      arr[:] = 0
    self.copy_inputs()
    self.run_model(output_buffers=self.outputs, **self.input_queues)
    self.copy_outputs()
    for key in self.state_pairs:
      self.input_queues[key].assign(0).realize()
    self.prev_desire[:] = 0


class ScarabModelState:
  """Scarab on the NPU (RKNN; ONNX Runtime on a PC). The recurrent state stays in host memory."""
  chestnut = False

  def __init__(self, client: InferenceClient, path: Path):
    spec = supercombo_spec(path)
    self.runner = SupercomboRunner(spec, client, use_npu_core=get_core_mask(detect_platform(), "modeld"))
    self.runner.load()
    assert spec.metadata is not None
    dtypes = spec.metadata['input_dtypes']
    self.input_shapes = {name: (shape, dtypes[name]) for name, shape in spec.input_shapes.items()}
    self.state_pairs = {name: f'next_{name}' for name in self.input_shapes if f'next_{name}' in spec.output_shapes}
    self.state = {name: np.zeros(shape, dtype) for name, (shape, dtype) in self.input_shapes.items() if name in self.state_pairs}
    self.vision_input_names = ('img', 'big_img')
    self.output_slices = self.runner.output_slices
    self.new_img = np.zeros((len(self.vision_input_names), *FRAME_SHAPE), dtype=np.uint8)
    self.prev_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)
    self.parser = Parser()

  def _shaped(self, name: str, value: np.ndarray) -> np.ndarray:
    shape, dtype = self.input_shapes[name]
    return np.ascontiguousarray(np.asarray(value, dtype=dtype).reshape(shape))

  def run(self, bufs: Mapping[str, VisionBuf], transforms: dict[str, np.ndarray],
          inputs: dict[str, np.ndarray], after_enqueue: Callable[[], None] | None = None) -> dict[str, np.ndarray]:
    for i, key in enumerate(self.vision_input_names):
      self.new_img[i] = warp_buf(bufs[key], transforms[key])
    result = self.runner.run({'new_img': self._shaped('new_img', self.new_img),
                              'desire': self._shaped('desire', _desire_pulse(inputs, self.prev_desire)),
                              'traffic_convention': self._shaped('traffic_convention', inputs['traffic_convention']),
                              'action_t': self._shaped('action_t', inputs['action_t']), **self.state})
    if not result.success:
      raise RuntimeError(f"driving model failed: {result.error_message}")
    model_output = np.asarray(result.outputs['outputs'], dtype=np.float32).reshape(-1)
    if not np.all(np.isfinite(model_output)):
      raise RuntimeError("model output not finite")
    for name, next_name in self.state_pairs.items():
      self.state[name] = self._shaped(name, result.outputs[next_name])
    outputs_dict = self.parser.parse_outputs({k: model_output[np.newaxis, v] for k, v in self.output_slices.items()})
    if SEND_RAW_PRED:
      outputs_dict['raw_pred'] = model_output.copy()
    return outputs_dict


class Ka2ModelState:
  """The earlier on-board model, Bukapilot's KA2 split vision + policy pair, for a board without a Scarab build."""
  chestnut = False

  def __init__(self, client: InferenceClient, runner: DrivingRunner | None = None):
    vision_metadata, policy_metadata = _resolve_metadata("driving_vision"), _resolve_metadata("driving_policy")
    with open(vision_metadata, 'rb') as f:
      vision_meta = pickle.load(f)
    with open(policy_metadata, 'rb') as f:
      policy_meta = pickle.load(f)
    self.vision_input_shapes = vision_meta['input_shapes']
    self.vision_input_names = list(self.vision_input_shapes)
    self.vision_output_slices = vision_meta['output_slices']
    self.policy_output_slices = policy_meta['output_slices']
    self.runner = runner or create_driving_runner(
      client,
      _resolve_model("driving_vision") or Path("/data/openpilot/models/rknn/driving_vision.rknn"),
      _resolve_model("driving_policy") or Path("/data/openpilot/models/rknn/driving_policy.rknn"),
      vision_metadata, policy_metadata)

    # the last TEMPORAL_SKIP + 1 warped frames of each camera; the model takes the oldest and the newest
    self.frames = {name: deque([np.zeros(FRAME_SHAPE, np.uint8)] * (ModelConstants.TEMPORAL_SKIP + 1), maxlen=ModelConstants.TEMPORAL_SKIP + 1)
                   for name in self.vision_input_names}
    self.prev_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)
    self.full_features_buffer = np.zeros((1, ModelConstants.FULL_HISTORY_BUFFER_LEN, ModelConstants.FEATURE_LEN), dtype=np.float32)
    self.full_desire = np.zeros((1, ModelConstants.FULL_HISTORY_BUFFER_LEN, ModelConstants.DESIRE_LEN), dtype=np.float32)
    self.temporal_idxs = slice(-1 - (ModelConstants.TEMPORAL_SKIP * (ModelConstants.INPUT_HISTORY_BUFFER_LEN - 1)), None, ModelConstants.TEMPORAL_SKIP)
    self.parser = Parser()

    # suppress one-frame "straight blips" in the split policy's plan (ported from an external split-RKNN runner)
    self._blip_guard_enabled = os.getenv("RKNN_BLIP_GUARD", "1") != "0"
    self._blip_guard_context = 3
    self._blip_guard_curved = 0.8
    self._blip_guard_straight = 0.25
    self._blip_guard_recent_y20: deque[float] = deque(maxlen=self._blip_guard_context)
    self._blip_guard_prev_plan_position: np.ndarray | None = None
    self._blip_guard_prev_plan_stds_position: np.ndarray | None = None

  def _y_at_distance_from_plan(self, plan: np.ndarray, distance_m: float = 20.0) -> float | None:
    x = np.asarray(plan[0, :, Plan.POSITION.start], dtype=np.float64)
    y = np.asarray(plan[0, :, Plan.POSITION.start + 1], dtype=np.float64)
    if x.size < 3 or y.size != x.size or not np.all(np.diff(x) >= 0) or distance_m < x[0] or distance_m > x[-1]:
      return None
    return float(np.interp(distance_m, x, y))

  def _apply_blip_guard(self, policy_outputs_dict: dict[str, np.ndarray]) -> None:
    plan = policy_outputs_dict.get("plan")
    plan_stds = policy_outputs_dict.get("plan_stds")
    if plan is None or plan_stds is None:
      return
    y20 = self._y_at_distance_from_plan(plan)
    if y20 is None:
      return

    should_guard = False
    if len(self._blip_guard_recent_y20) >= self._blip_guard_context:
      recent = list(self._blip_guard_recent_y20)
      all_curved = all(abs(v) >= self._blip_guard_curved for v in recent)
      same_side_curve = (min(recent) > 0.0) or (max(recent) < 0.0)
      should_guard = all_curved and same_side_curve and abs(y20) < self._blip_guard_straight

    if should_guard and self._blip_guard_prev_plan_position is not None and self._blip_guard_prev_plan_stds_position is not None:
      plan[0, :, Plan.POSITION] = self._blip_guard_prev_plan_position
      plan_stds[0, :, Plan.POSITION] = self._blip_guard_prev_plan_stds_position

    self._blip_guard_prev_plan_position = plan[0, :, Plan.POSITION].copy()
    self._blip_guard_prev_plan_stds_position = plan_stds[0, :, Plan.POSITION].copy()
    y20_after = self._y_at_distance_from_plan(plan)
    if y20_after is not None:
      self._blip_guard_recent_y20.append(y20_after)

  def run(self, bufs: Mapping[str, VisionBuf], transforms: dict[str, np.ndarray],
          inputs: dict[str, np.ndarray], after_enqueue: Callable[[], None] | None = None) -> dict[str, np.ndarray]:
    self.full_desire[0, :-1] = self.full_desire[0, 1:]
    self.full_desire[0, -1] = _desire_pulse(inputs, self.prev_desire)
    desire = self.full_desire.reshape((1, ModelConstants.INPUT_HISTORY_BUFFER_LEN, ModelConstants.TEMPORAL_SKIP, -1)).max(axis=2)

    vision_inputs = {}
    for name in self.vision_input_names:
      self.frames[name].append(warp_buf(bufs[name], transforms[name]))
      vision_inputs[name] = np.concatenate([self.frames[name][0], self.frames[name][-1]]).reshape(self.vision_input_shapes[name])
    vision = self.runner.run_vision(vision_inputs)
    if not vision.success:
      raise RuntimeError(f"vision model failed: {vision.error_message}")
    vision_out = self.parser.parse_vision_outputs({k: vision.outputs['outputs'][np.newaxis, v] for k, v in self.vision_output_slices.items()})

    self.full_features_buffer[0, :-1] = self.full_features_buffer[0, 1:]
    self.full_features_buffer[0, -1] = vision_out['hidden_state'][0, :]
    policy = self.runner.run_policy({'traffic_convention': inputs['traffic_convention'][np.newaxis].astype(np.float32),
                                     'features_buffer': self.full_features_buffer[:, self.temporal_idxs],
                                     'desire': desire})
    if not policy.success:
      raise RuntimeError(f"policy model failed: {policy.error_message}")
    policy_out = self.parser.parse_policy_outputs({k: policy.outputs['outputs'][np.newaxis, v] for k, v in self.policy_output_slices.items()})
    if self._blip_guard_enabled:
      self._apply_blip_guard(policy_out)
    return {**vision_out, **policy_out}


def load_onboard_model(client: InferenceClient):
  """Scarab if this board has its build, else KA2."""
  scarab = _resolve_model(f"driving_supercombo_{rknn_soc_tag()}") or _resolve_model("driving_supercombo")
  if scarab is not None and (scarab.suffix == '.onnx' or (scarab.parent / SIDECAR_NAME).exists()):
    try:
      return ScarabModelState(client, scarab)
    except Exception:
      cloudlog.exception(f"Scarab failed to load from {scarab}, using KA2")
  return Ka2ModelState(client)


def main(demo=False):
  cloudlog.warning("modeld init")

  # a cable is a chestnut on its way, unless a USB host is on it
  CHESTNUT = chestnut_compiled() and (chestnut_present() or (cable_connected() and not usb_host_connected()))
  if CHESTNUT:
    from tinygrad.runtime.ops_amd import AMDDevice
    AMDDevice.wait_timeout_ms = 3000
  params = Params()
  params.put_bool("ChestnutLoading", CHESTNUT)
  params.remove("ChestnutActive")

  gc.disable()
  set_daemon_affinity("modeld")
  client = InferenceClient("modeld")  # the only way to the NPU

  # visionipc clients
  while True:
    available_streams = VisionIpcClient.available_streams("v4l2d", block=False)
    if available_streams:
      use_extra_client = VisionStreamType.VISION_STREAM_WIDE_ROAD in available_streams and VisionStreamType.VISION_STREAM_ROAD in available_streams
      main_wide_camera = VisionStreamType.VISION_STREAM_ROAD not in available_streams
      break
    time.sleep(.1)

  vipc_client_main_stream = VisionStreamType.VISION_STREAM_WIDE_ROAD if main_wide_camera else VisionStreamType.VISION_STREAM_ROAD
  vipc_client_main = VisionIpcClient("v4l2d", vipc_client_main_stream, True)
  vipc_client_extra = VisionIpcClient("v4l2d", VisionStreamType.VISION_STREAM_WIDE_ROAD, False)
  cloudlog.warning(f"vision stream set up, main_wide_camera: {main_wide_camera}, use_extra_client: {use_extra_client}")

  while not vipc_client_main.connect(False):
    time.sleep(0.1)
  while use_extra_client and not vipc_client_extra.connect(False):
    time.sleep(0.1)

  st = time.monotonic()
  cloudlog.warning("loading model")
  model = None
  if CHESTNUT:
    big_model = None
    def load_big():
      nonlocal big_model
      try:
        wait_for_chestnut()
        m = BigModelState()
        m.warmup()
        big_model = m
      except Exception:
        cloudlog.exception("big model load failed")
    loader = threading.Thread(target=load_big, daemon=True)
    loader.start()
    loader.join(BIG_MODEL_TIMEOUT)
    model = big_model
    if model is None and not params.get_bool("ChestnutRetry"):
      # a crank can cut the chestnut power during the load, retry once with an onroad cycle
      cloudlog.error("big model load failed, cycling onroad to retry")
      params.put_bool("ChestnutRetry", True)
      params.put_bool("OnroadCycleRequested", True)
    else:
      params.put_bool("ChestnutActive", model is not None)

  # the on-board model stays loaded behind the big one, to fall back to
  small_model = load_onboard_model(client)
  if model is None:
    model = small_model
  params.put_bool("ChestnutLoading", False)
  cloudlog.warning(f"models loaded in {time.monotonic() - st:.1f}s ({type(model).__name__}), modeld starting")

  config_realtime_process(DT_MDL, 54)

  # messaging
  pm = PubMaster(["modelV2", "drivingModelData", "cameraOdometry"] + (["chestnutGpuState"] if CHESTNUT else []))
  sm = SubMaster(["carState", "roadCameraState", "liveCalibration", "carControl", "controlsState", "liveDelay", "blindSpotAlert"])

  publish_state = PublishState()
  chestnut_state = ChestnutGpuState(pm, model.chestnut) if CHESTNUT else None

  # setup filter to track dropped frames
  frame_dropped_filter = FirstOrderFilter(0., 10., 1. / ModelConstants.MODEL_FREQ)
  frame_id = 0
  last_vipc_frame_id = 0
  run_count = 0

  model_transform_main = np.zeros((3, 3), dtype=np.float32)
  model_transform_extra = np.zeros((3, 3), dtype=np.float32)
  live_calib_seen = False
  buf_main, buf_extra = None, None
  meta_main = FrameMeta()
  meta_extra = FrameMeta()

  if demo:
    CP = car.CarParams.new_message()
    CP.brand = "tesla"
  else:
    CP = messaging.log_from_bytes(params.get("CarParams", block=True), car.CarParams)
  cloudlog.info("modeld got CarParams: %s", CP.brand)
  is_rhd = params.get_bool("DeviceIsRhd")
  device_type = HARDWARE.get_device_type()  # what hardwared puts in deviceState.deviceType

  long_delay = CP.longitudinalActuatorDelay + LONG_SMOOTH_SECONDS
  prev_action = log.ModelDataV2.Action()

  DH = DesireHelper()

  try:
    while True:
      # Keep receiving frames until we are at least 1 frame ahead of previous extra frame
      while meta_main.timestamp_sof < meta_extra.timestamp_sof + 25000000:
        buf_main = vipc_client_main.recv()
        meta_main = FrameMeta(vipc_client_main)
        if buf_main is None:
          break

      if buf_main is None:
        cloudlog.debug("vipc_client_main no frame")
        continue

      if use_extra_client:
        # Keep receiving extra frames until frame id matches main camera
        while True:
          buf_extra = vipc_client_extra.recv()
          meta_extra = FrameMeta(vipc_client_extra)
          if buf_extra is None or meta_main.timestamp_sof < meta_extra.timestamp_sof + 25000000:
            break

        if buf_extra is None:
          cloudlog.debug("vipc_client_extra no frame")
          continue

        if abs(meta_main.timestamp_sof - meta_extra.timestamp_sof) > 10000000:
          cloudlog.error(f"frames out of sync! main: {meta_main.frame_id} ({meta_main.timestamp_sof / 1e9:.5f}),\
                           extra: {meta_extra.frame_id} ({meta_extra.timestamp_sof / 1e9:.5f})")
      else:
        # Use single camera
        buf_extra = buf_main
        meta_extra = meta_main

      sm.update(0)
      desire = DH.desire
      frame_id = sm["roadCameraState"].frameId
      v_ego = max(sm["carState"].vEgo, 0.)
      lat_delay = sm["liveDelay"].lateralDelay + LAT_SMOOTH_SECONDS
      if sm.updated["liveCalibration"] and sm.seen['roadCameraState']:
        device_from_calib_euler = np.array(sm["liveCalibration"].rpyCalib, dtype=np.float32)
        # a sensor the table does not list falls back to the board's default cameras
        dc = DEVICE_CAMERAS.get((device_type, str(sm['roadCameraState'].sensor)), DEVICE_CAMERAS[(device_type, 'unknown')])
        main_intrinsics = dc.ecam.intrinsics if main_wide_camera else dc.fcam.intrinsics
        model_transform_main = get_warp_matrix(device_from_calib_euler, main_intrinsics, False).astype(np.float32)
        # as openpilot 1.0: with no wide camera big_img is the road frame, so it is warped with the road lens
        has_wide_camera = use_extra_client or main_wide_camera
        extra_intrinsics = dc.ecam.intrinsics if has_wide_camera else dc.fcam.intrinsics
        model_transform_extra = get_warp_matrix(device_from_calib_euler, extra_intrinsics, True).astype(np.float32)
        live_calib_seen = True

      traffic_convention = np.zeros(2)
      traffic_convention[int(is_rhd)] = 1

      vec_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)
      if desire >= 0 and desire < ModelConstants.DESIRE_LEN:
        vec_desire[desire] = 1

      # tracked dropped frames
      vipc_dropped_frames = max(0, meta_main.frame_id - last_vipc_frame_id - 1)
      frames_dropped = frame_dropped_filter.update(min(vipc_dropped_frames, 10))
      if run_count < 10: # let frame drops warm up
        frame_dropped_filter.x = 0.
        frames_dropped = 0.
      run_count = run_count + 1

      frame_drop_ratio = frames_dropped / (1 + frames_dropped)

      bufs = {name: buf_extra if 'big' in name else buf_main for name in model.vision_input_names}
      transforms = {name: model_transform_extra if 'big' in name else model_transform_main for name in model.vision_input_names}
      frame_delay = DT_MDL # compensate for time passed since the frame was captured: current_time - timestamp_eof is 50ms on average
      action_delay = DT_MDL / 2 # middle of the interval between model output (current state) and next frame (expected state)
      lat_action_t = lat_delay + frame_delay + action_delay
      long_action_t = long_delay + frame_delay + action_delay
      inputs: dict[str, np.ndarray] = {
        'desire_pulse': vec_desire,
        'traffic_convention': traffic_convention,
        'action_t': np.array([lat_action_t, long_action_t], dtype=np.float32),
      }

      mt1 = time.perf_counter()
      try:
        send_chestnut = (chestnut_state is not None and
                         run_count % round(ModelConstants.MODEL_FREQ / SERVICE_LIST['chestnutGpuState'].frequency) == 0)
        model_output = model.run(bufs, transforms, inputs, chestnut_state.send if send_chestnut and chestnut_state else None)
      except Exception:
        if not model.chestnut:
          raise
        # fallback to small model
        cloudlog.exception("big model failed, fall back to small")
        params.put_bool("ChestnutActive", False)
        model = small_model
        if chestnut_state is not None:
          chestnut_state.big = False
        run_count = 0
        model_output = None
      mt2 = time.perf_counter()
      model_execution_time = mt2 - mt1

      if model_output is not None:
        modelv2_send = messaging.new_message('modelV2')
        drivingdata_send = messaging.new_message('drivingModelData')
        posenet_send = messaging.new_message('cameraOdometry')

        if not sm['carControl'].latActive:
          prev_action.desiredCurvature = sm['controlsState'].curvature
        action = get_action_from_model(model_output, prev_action, lat_action_t, long_action_t, v_ego)
        prev_action = action
        fill_model_msg(drivingdata_send, modelv2_send, model_output, action,
                       publish_state, meta_main.frame_id, meta_extra.frame_id, frame_id,
                       frame_drop_ratio, meta_main.timestamp_eof, model_execution_time, live_calib_seen)
        modelv2_send.modelV2.big = model.chestnut
        drivingdata_send.drivingModelData.big = model.chestnut

        desire_state = modelv2_send.modelV2.meta.desireState
        l_lane_change_prob = desire_state[log.Desire.laneChangeLeft]
        r_lane_change_prob = desire_state[log.Desire.laneChangeRight]
        lane_change_prob = l_lane_change_prob + r_lane_change_prob
        bsa = sm['blindSpotAlert'] if sm.valid.get('blindSpotAlert') else None
        DH.update(sm['carState'], sm['carControl'].latActive, lane_change_prob,
                  model_v2=modelv2_send.modelV2, blind_spot_alert=bsa)
        modelv2_send.modelV2.meta.laneChangeState = DH.lane_change_state
        modelv2_send.modelV2.meta.laneChangeDirection = DH.lane_change_direction
        drivingdata_send.drivingModelData.meta.laneChangeState = DH.lane_change_state
        drivingdata_send.drivingModelData.meta.laneChangeDirection = DH.lane_change_direction

        fill_pose_msg(posenet_send, model_output, meta_main.frame_id, vipc_dropped_frames, meta_main.timestamp_eof, live_calib_seen)
        pm.send('modelV2', modelv2_send)
        pm.send('drivingModelData', drivingdata_send)
        pm.send('cameraOdometry', posenet_send)
      last_vipc_frame_id = meta_main.frame_id
  finally:
    client.release()


if __name__ == "__main__":
  try:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--demo', action='store_true', help='A boolean for demo mode.')
    args = parser.parse_args()
    main(demo=args.demo)
  except KeyboardInterrupt:
    cloudlog.warning("got SIGINT")

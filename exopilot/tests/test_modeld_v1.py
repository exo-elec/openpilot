"""openpilot 1.0 modeld (upstream v1.0 ModelState) against an independent reference.

The reference warps the NV12 camera frame in numpy (nearest neighbour, as tinygrad_repo's
compile_warp.py does), packs it the way the model expects, and runs driving_supercombo.onnx in
ONNX Runtime with the recurrent state carried by hand. modeld's ModelState must agree: same warped
frames, same outputs, over several stateful frames.

Needs the built artifacts (scons selfdrive/modeld) and onnxruntime; skips without them.
"""
from __future__ import annotations

import base64
import pickle
from pathlib import Path

import numpy as np
import pytest

MODELS = Path(__file__).resolve().parents[2] / 'selfdrive' / 'modeld' / 'models'
CAM_W, CAM_H = 1928, 1208
MODEL_W, MODEL_H = 512, 256

if not (MODELS / 'driving_tinygrad.pkl').is_file() or not (MODELS / f'driving_warp_{CAM_W}x{CAM_H}_tinygrad.pkl').is_file():
  pytest.skip('modeld artifacts not built (scons selfdrive/modeld)', allow_module_level=True)
ort = pytest.importorskip('onnxruntime')
onnx = pytest.importorskip('onnx')

from openpilot.common.transformations.camera import DEVICE_CAMERAS  # noqa: E402
from openpilot.common.transformations.model import get_warp_matrix  # noqa: E402
from openpilot.selfdrive.modeld.modeld import ModelState  # noqa: E402
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info  # noqa: E402

# worst relative error (max |diff| / max |ref|) allowed per output, over the stateful frames
TOLERANCE = {'action': 0.01, 'plan': 0.01, 'lead': 0.01, 'lane_lines': 0.01, 'road_edges': 0.01,
             'pose': 0.03, 'desire_state': 0.03}


def warp_nearest(src: np.ndarray, m_inv: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
  ys, xs = np.mgrid[0:out_h, 0:out_w].astype(np.float32)
  sx = m_inv[0, 0] * xs + m_inv[0, 1] * ys + m_inv[0, 2]
  sy = m_inv[1, 0] * xs + m_inv[1, 1] * ys + m_inv[1, 2]
  sw = m_inv[2, 0] * xs + m_inv[2, 1] * ys + m_inv[2, 2]
  x = np.clip(np.round(sx / sw), 0, src.shape[1] - 1).astype(int)
  y = np.clip(np.round(sy / sw), 0, src.shape[0] - 1).astype(int)
  return src[y, x]


def reference_new_img(frame: np.ndarray, m_inv: np.ndarray) -> np.ndarray:
  """Warp one NV12 frame to the model's 6 x 128 x 256 input, as compile_warp's yuv420 layout."""
  stride, y_height, uv_height, _ = get_nv12_info(CAM_W, CAM_H)
  y_plane = frame[:CAM_H * stride].reshape(CAM_H, stride)[:, :CAM_W]
  uv = frame[stride * y_height:stride * y_height + uv_height * stride].reshape(uv_height, stride)
  m_uv = m_inv * np.array([[1, 1, .5], [1, 1, .5], [2, 2, 1]], dtype=np.float32)
  y = warp_nearest(y_plane, m_inv, MODEL_W, MODEL_H)
  u = warp_nearest(uv[:CAM_H // 2, :CAM_W:2], m_uv, MODEL_W // 2, MODEL_H // 2)
  v = warp_nearest(uv[:CAM_H // 2, 1:CAM_W:2], m_uv, MODEL_W // 2, MODEL_H // 2)
  return np.stack([y[0::2, 0::2], y[1::2, 0::2], y[0::2, 1::2], y[1::2, 1::2], u, v])


@pytest.fixture(scope='module')
def onnx_model():
  path = MODELS / 'driving_supercombo.onnx'
  meta = {p.key: p.value for p in onnx.load(str(path), load_external_data=False).metadata_props}
  sess = ort.InferenceSession(str(path), providers=['CPUExecutionProvider'])
  return sess, pickle.loads(base64.b64decode(meta['output_slices']))


def test_modeld_matches_onnx_reference(onnx_model):
  sess, output_slices = onnx_model
  model = ModelState(CAM_W, CAM_H, False)
  dc = DEVICE_CAMERAS[('tici', 'ar0231')]
  euler = np.array([0., 0.02, -0.01], dtype=np.float32)
  transforms = {'img': get_warp_matrix(euler, dc.fcam.intrinsics, False).astype(np.float32),
                'big_img': get_warp_matrix(euler, dc.ecam.intrinsics, True).astype(np.float32)}
  frame_size = get_nv12_info(CAM_W, CAM_H)[3]

  names = [o.name for o in sess.get_outputs()]
  types = {'tensor(uint8)': np.uint8, 'tensor(float)': np.float32}
  state = {i.name: np.zeros(i.shape, types[i.type]) for i in sess.get_inputs() if i.name.startswith('state_')}
  prev_desire = np.zeros(8, np.float32)
  rng = np.random.default_rng(0)
  worst: dict[str, float] = {}
  for step in range(4):
    # a smooth image (the warp is nearest neighbour: noise would amplify half-pixel rounding ties)
    base = rng.integers(0, 256, (CAM_H // 16 + 1, CAM_W // 16 + 1), dtype=np.uint8)
    frame = np.full(frame_size, 128, dtype=np.uint8)
    stride = get_nv12_info(CAM_W, CAM_H)[0]
    frame[:CAM_H * stride].reshape(CAM_H, stride)[:, :CAM_W] = np.kron(base, np.ones((16, 16), np.uint8))[:CAM_H, :CAM_W]
    bufs = {'img': frame, 'big_img': frame}
    desire = np.zeros(8, np.float32)
    desire[3 if step == 1 else 0] = 1
    inputs = {'desire_pulse': desire.copy(), 'traffic_convention': np.array([1., 0.], np.float32),
              'action_t': np.array([0.3, 0.6], np.float32)}
    out = model.run(bufs, transforms, inputs)

    new_img = np.stack([reference_new_img(frame, transforms[k]) for k in ('img', 'big_img')])
    assert np.mean(model.input_queues['new_img'].numpy().reshape(new_img.shape) == new_img) > 0.999
    desire[0] = 0
    pulse = np.where(desire - prev_desire > .99, desire, 0).astype(np.float32)
    prev_desire = desire
    ref = dict(zip(names, sess.run(names, {'new_img': new_img, 'desire': pulse, 'traffic_convention': np.array([[1., 0.]], np.float32),
                                            'action_t': np.array([[0.3, 0.6]], np.float32), **state}), strict=True))
    for name in state:
      state[name] = ref[f'next_{name}']
    raw = ref['outputs'][0]
    ref_out = model.parser.parse_outputs({k: raw[np.newaxis, v] for k, v in output_slices.items()})
    for key in TOLERANCE:
      err = float(np.max(np.abs(out[key] - ref_out[key])) / (np.max(np.abs(ref_out[key])) + 1e-3))
      worst[key] = max(worst.get(key, 0.), err)
  for key, tol in TOLERANCE.items():
    assert worst[key] < tol, (key, worst[key])


def test_warmup_clears_state():
  model = ModelState(CAM_W, CAM_H, False)
  model.warmup()
  assert not model.packed_input.any() and not model.prev_desire.any()
  for name in model.state_pairs:
    assert not model.input_queues[name].numpy().any()

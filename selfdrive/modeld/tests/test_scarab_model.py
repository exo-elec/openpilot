"""The on-board openpilot 1.0 model (Scarab) as modeld runs it, against ONNX Runtime run directly.

On a PC the inferenced HAL runs the ONNX file, so this checks modeld's side: the warp, the desire
pulse, input shapes and order, the recurrent state carried between frames, output slicing and the
action head. The RKNN build is checked against the same ONNX by tools/supercombo_to_rknn.py validate.
"""
import base64
import pickle
from pathlib import Path

import numpy as np
import pytest

ort = pytest.importorskip('onnxruntime')
onnx = pytest.importorskip('onnx')

from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.selfdrive.modeld import modeld
from openpilot.selfdrive.modeld.warp import warp_nv12

MODEL = Path(modeld.__file__).parent / 'models' / 'driving_supercombo.onnx'
CAM_W, CAM_H = 1920, 1080
STRIDE = CAM_W
pytestmark = pytest.mark.skipif(not MODEL.is_file() or MODEL.stat().st_size < 1_000_000, reason='driving_supercombo.onnx missing')


class _Buf:
  def __init__(self, data: np.ndarray):
    self.data, self.width, self.height, self.stride, self.uv_offset = data, CAM_W, CAM_H, STRIDE, STRIDE * CAM_H


class _Client:
  def __init__(self):
    from openpilot.system.inferenced.onnx_backend import OnnxBackend
    self.backend = OnnxBackend()
    assert self.backend.initialize()

  def inference_backend(self):
    return self.backend


def _frame(rng) -> np.ndarray:
  # smooth content: the warp is nearest neighbour, noise would only test rounding ties
  base = rng.integers(0, 256, (CAM_H // 16 + 1, CAM_W // 16 + 1), dtype=np.uint8)
  frame = np.full(STRIDE * CAM_H * 3 // 2, 128, dtype=np.uint8)
  frame[:STRIDE * CAM_H] = np.kron(base, np.ones((16, 16), np.uint8))[:CAM_H, :CAM_W].ravel()
  return frame


def test_scarab_matches_onnx_runtime():
  model = modeld.ScarabModelState(_Client(), MODEL)
  assert model.runner.backend_name == 'ONNX'

  sess = ort.InferenceSession(str(MODEL), providers=['CPUExecutionProvider'])
  meta = {p.key: p.value for p in onnx.load(str(MODEL), load_external_data=False).metadata_props}
  slices = pickle.loads(base64.b64decode(meta['output_slices']))
  types = {'tensor(uint8)': np.uint8, 'tensor(float)': np.float32}
  state = {i.name: np.zeros(i.shape, types[i.type]) for i in sess.get_inputs() if i.name.startswith('state_')}
  names = [o.name for o in sess.get_outputs()]

  dc = DEVICE_CAMERAS[('rk3588', 'ox03c10')]
  euler = np.array([0., 0.02, -0.01], dtype=np.float32)
  transforms = {'img': get_warp_matrix(euler, dc.fcam.intrinsics, False).astype(np.float32),
                'big_img': get_warp_matrix(euler, dc.ecam.intrinsics, True).astype(np.float32)}
  rng = np.random.default_rng(0)
  prev_desire = np.zeros(8, np.float32)
  prev_action = modeld.log.ModelDataV2.Action()
  for step in range(4):
    road, wide = _frame(rng), _frame(rng)
    desire = np.zeros(8, np.float32)
    desire[3 if step >= 2 else 0] = 1  # a laneChangeLeft rising edge at step 2
    inputs = {'desire_pulse': desire.copy(), 'traffic_convention': np.array([1., 0.]), 'action_t': np.array([0.3, 0.5], np.float32)}
    out = model.run({'img': _Buf(road), 'big_img': _Buf(wide)}, transforms, inputs)

    new_img = np.stack([warp_nv12(f, CAM_W, CAM_H, STRIDE, STRIDE * CAM_H, transforms[k]) for f, k in ((road, 'img'), (wide, 'big_img'))])
    d = desire.copy()
    d[0] = 0
    pulse = np.where(d - prev_desire > .99, d, 0)
    prev_desire = d
    feeds = {'new_img': new_img, 'desire': pulse.astype(np.float32),
             'traffic_convention': np.array([[1., 0.]], np.float32), 'action_t': np.array([[0.3, 0.5]], np.float32), **state}
    ref = dict(zip(names, sess.run(None, feeds), strict=True))
    state = {k: ref[f'next_{k}'] for k in state}
    raw = ref['outputs'][0]
    ref_action = model.parser.parse_outputs({k: raw[np.newaxis, v] for k, v in slices.items()})['action']
    np.testing.assert_allclose(out['action'], ref_action, rtol=1e-4, atol=1e-5)
    np.testing.assert_allclose(out['plan'], model.parser.parse_outputs({k: raw[np.newaxis, v] for k, v in slices.items()})['plan'], rtol=1e-4, atol=1e-4)

    action = modeld.get_action_from_model(out, prev_action, 0.3, 0.5, 20.)
    assert action.desiredCurvature == pytest.approx(float(ref_action[0, 0]) / 400., rel=1e-4, abs=1e-7)
    prev_action = action
  assert model.prev_desire[3] == 1


def test_warp_survives_zero_transform():
  # modeld starts with an all-zero transform until liveCalibration arrives
  out = warp_nv12(np.zeros(STRIDE * CAM_H * 3 // 2, np.uint8), CAM_W, CAM_H, STRIDE, STRIDE * CAM_H, np.zeros((3, 3), np.float32))
  assert out.shape == (6, 128, 256) and out.dtype == np.uint8


def test_onboard_model_prefers_scarab(monkeypatch, tmp_path):
  calls = []
  monkeypatch.setattr(modeld, 'ScarabModelState', lambda client, path: calls.append(('scarab', path)) or 'scarab')
  monkeypatch.setattr(modeld, 'Ka2ModelState', lambda client: calls.append(('ka2', None)) or 'ka2')
  monkeypatch.setattr(modeld, '_resolve_model', lambda name: None)
  assert modeld.load_onboard_model(None) == 'ka2'

  rknn = tmp_path / 'driving_supercombo_rk3588.rknn'
  rknn.write_bytes(b'x')
  monkeypatch.setattr(modeld, '_resolve_model', lambda name: rknn if name.endswith('rk3588') else None)
  monkeypatch.setattr(modeld, 'rknn_soc_tag', lambda: 'rk3588')
  assert modeld.load_onboard_model(None) == 'ka2', 'an RKNN build without its sidecar is not loadable'
  (tmp_path / modeld.SIDECAR_NAME).write_text('{}')
  assert modeld.load_onboard_model(None) == 'scarab'

  def broken(client, path):
    raise RuntimeError('npu')
  monkeypatch.setattr(modeld, 'ScarabModelState', broken)
  assert modeld.load_onboard_model(None) == 'ka2'


def test_ka2_plan_path_keeps_010_smoothing():
  plan = np.zeros((1, 33, 15), np.float32)
  prev = modeld.log.ModelDataV2.Action(desiredCurvature=0.01)
  out = modeld.get_action_from_model({'plan': plan}, prev, 0.3, 0.5, 20.)
  assert 0. < out.desiredCurvature < 0.01  # smoothed toward 0 over 0.1 s, not jumped


def test_every_board_has_a_default_camera():
  for board in ('rk3588', 'rk3576', 'pc'):
    assert (board, 'unknown') in DEVICE_CAMERAS


def test_rknn_builds_unpack_from_xz(monkeypatch, tmp_path):
  # git stores the Scarab RKNN builds xz-compressed (each is over GitHub's 100 MB); modeld unpacks once
  import lzma
  repo, data = tmp_path / 'repo', tmp_path / 'data'
  repo.mkdir()
  packed = repo / 'driving_supercombo_rk3588.rknn.xz'
  packed.write_bytes(lzma.compress(b'rknn build'))
  monkeypatch.setattr(modeld, 'UNPACKED_MODELS', data)
  monkeypatch.setattr(modeld, '_REPO_MODELS', repo)
  monkeypatch.setattr(modeld.HARDWARE, 'get_os_version', lambda: 'aarch64')
  found = modeld._resolve_model('driving_supercombo_rk3588')
  assert found == repo / 'driving_supercombo_rk3588.rknn' and found.read_bytes() == b'rknn build'
  assert modeld._resolve_model('driving_supercombo_rk3588') == found   # the second call finds the unpacked file

  found.unlink()
  repo.chmod(0o555)   # read-only checkout: unpack into /data instead (only checkable where chmod applies)
  try:
    if not _writable(repo):
      found = modeld._resolve_model('driving_supercombo_rk3588')
      assert found == data / 'driving_supercombo_rk3588.rknn' and found.read_bytes() == b'rknn build'
  finally:
    repo.chmod(0o755)


def _writable(path: Path) -> bool:
  try:
    (path / '.probe').touch()
    (path / '.probe').unlink()
    return True
  except OSError:
    return False

#!/usr/bin/env python3
"""Convert openpilot 1.0's Scarab (`driving_supercombo.onnx`) to RKNN for the Rockchip boards.

  prepare   rewrite the ONNX for RKNN: every image tensor at the model boundary (new_img,
            state_img_q, next_state_img_q) becomes 2-D and is reshaped inside the graph, so
            rknn-toolkit2 never applies its NHWC layout to a 4-D/5-D NCHW tensor; writes
            driving_supercombo_rk.onnx and driving_supercombo_rk.json (I/O order, shapes,
            dtypes, output_slices). Needs onnx; runs anywhere.
  check     run the original and the prepared ONNX side by side in ONNX Runtime over N
            stateful frames; they must agree exactly (the rewrite only reshapes).
  convert   build driving_supercombo_<target>.rknn for --target rk3588 / rk3576 with rknn-toolkit2
            (x86-64 Linux only), float16, no quantization.
  validate  run the built .rknn in rknn-toolkit2's simulator next to ONNX Runtime over N
            stateful frames and report the worst relative error per output.

Each SoC needs its own build: never copy an RKNN binary from one SoC to the other.
modeld loads driving_supercombo_<soc>.rknn with driving_supercombo_rk.json beside it
(selfdrive/modeld/runners/supercombo_runner.py); commit both builds and the .json (no LFS).

  python3 tools/supercombo_to_rknn.py prepare
  python3 tools/supercombo_to_rknn.py check
  python3 tools/supercombo_to_rknn.py convert --target rk3588
  python3 tools/supercombo_to_rknn.py validate --target rk3588
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / 'selfdrive/modeld/models'   # the ONNX and the RKNN builds are stored in git here
SOURCE = MODELS / 'driving_supercombo.onnx'
PREPARED = MODELS / 'driving_supercombo_rk.onnx'
SIDECAR = MODELS / 'driving_supercombo_rk.json'
FLATTEN = ('new_img', 'state_img_q')           # inputs flattened to 2-D
FLATTEN_OUT = ('next_state_img_q',)            # outputs flattened to 2-D
TYPES = {1: 'float32', 2: 'uint8', 10: 'float16'}


def _dims(value_info) -> list[int]:
  return [d.dim_value for d in value_info.type.tensor_type.shape.dim]


def flat_shape(shape: list[int]) -> list[int]:
  return [shape[0], math.prod(shape[1:])] if len(shape) > 2 else list(shape)


def prepare(source: Path = SOURCE, prepared: Path = PREPARED, sidecar: Path = SIDECAR) -> dict:
  import onnx
  from onnx import helper, numpy_helper
  prepared.parent.mkdir(parents=True, exist_ok=True)
  model = onnx.load(str(source))
  graph = model.graph
  nodes = []
  for inp in graph.input:
    if inp.name not in FLATTEN:
      continue
    shape = _dims(inp)
    inner = inp.name + '__nchw'
    for node in graph.node:
      node.input[:] = [inner if n == inp.name else n for n in node.input]
    shape_name = inp.name + '__shape'
    graph.initializer.append(numpy_helper.from_array(np.array(shape, np.int64), shape_name))
    nodes.append(helper.make_node('Reshape', [inp.name, shape_name], [inner], name=inp.name + '__reshape'))
    inp.type.tensor_type.shape.ClearField('dim')
    for d in flat_shape(shape):
      inp.type.tensor_type.shape.dim.add().dim_value = d
  for out in graph.output:
    if out.name not in FLATTEN_OUT:
      continue
    shape = _dims(out)
    inner = out.name + '__nchw'
    for node in graph.node:   # the producer and any node that also reads the tensor
      node.output[:] = [inner if n == out.name else n for n in node.output]
      node.input[:] = [inner if n == out.name else n for n in node.input]
    shape_name = out.name + '__shape'
    graph.initializer.append(numpy_helper.from_array(np.array(flat_shape(shape), np.int64), shape_name))
    nodes.append(helper.make_node('Reshape', [inner, shape_name], [out.name], name=out.name + '__reshape'))
    out.type.tensor_type.shape.ClearField('dim')
    for d in flat_shape(shape):
      out.type.tensor_type.shape.dim.add().dim_value = d
  body = list(graph.node)
  del graph.node[:]
  graph.node.extend([n for n in nodes if n.output[0].endswith('__nchw')] + body +
                    [n for n in nodes if not n.output[0].endswith('__nchw')])
  onnx.checker.check_model(model)
  onnx.save(model, str(prepared))

  meta = {p.key: p.value for p in model.metadata_props}
  spec = {
    'source_sha256': _sha256(source),
    'inputs': [{'name': i.name, 'shape': _dims(i), 'dtype': TYPES[i.type.tensor_type.elem_type]} for i in graph.input],
    'outputs': [{'name': o.name, 'shape': _dims(o), 'dtype': TYPES[o.type.tensor_type.elem_type]} for o in graph.output],
    'output_slices': meta['output_slices'],
    'model_checkpoint': meta.get('model_checkpoint', ''),
  }
  sidecar.write_text(json.dumps(spec, indent=1) + '\n')
  return spec


def _sha256(path: Path) -> str:
  import hashlib
  h = hashlib.sha256()
  with open(path, 'rb') as f:
    while chunk := f.read(1 << 20):
      h.update(chunk)
  return h.hexdigest()


class _Stepper:
  """One stateful driving-model step, the recurrent state kept on the host as modeld does."""
  def __init__(self, run, inputs: dict[str, tuple[tuple[int, ...], np.dtype]]):
    self.run, self.inputs = run, inputs
    self.state = {n: np.zeros(shape, dtype) for n, (shape, dtype) in inputs.items() if n.startswith('state_')}

  def step(self, img, desire, tc, at) -> dict[str, np.ndarray]:
    feeds = {'new_img': img, 'desire': desire, 'traffic_convention': tc, 'action_t': at, **self.state}
    feeds = {n: np.ascontiguousarray(np.asarray(feeds[n]).reshape(shape).astype(dtype)) for n, (shape, dtype) in self.inputs.items()}
    out = self.run(feeds)
    self.state = {n: np.asarray(out[f'next_{n}']).reshape(self.inputs[n][0]).astype(self.inputs[n][1]) for n in self.state}
    return {'outputs': np.asarray(out['outputs'], np.float32).reshape(-1)} | \
           {k: np.asarray(v, np.float32).reshape(-1) for k, v in out.items() if k.startswith('next_')}


def _ort_model(path: Path) -> _Stepper:
  import onnxruntime as ort
  sess = ort.InferenceSession(str(path), providers=['CPUExecutionProvider'])
  types = {'tensor(uint8)': np.uint8, 'tensor(float)': np.float32}
  names = [o.name for o in sess.get_outputs()]
  return _Stepper(lambda inp: dict(zip(names, sess.run(names, inp), strict=True)),
                  {i.name: (tuple(i.shape), np.dtype(types[i.type])) for i in sess.get_inputs()})


def _frames(n: int, seed: int = 0):
  rng = np.random.default_rng(seed)
  for i in range(n):
    desire = np.zeros(8, np.float32)
    desire[3 if i == 1 else 0] = 1
    yield (rng.integers(0, 256, (2, 6, 128, 256), dtype=np.uint8), desire * (i == 1),  # a rising-edge pulse, as modeld sends
           np.array([[1, 0]], np.float32), np.array([[0.3, 0.6]], np.float32))


def check(frames: int = 4) -> float:
  ref, rk = _ort_model(SOURCE), _ort_model(PREPARED)
  worst = 0.0
  for img, desire, tc, at in _frames(frames):
    a, b = ref.step(img, desire, tc, at), rk.step(img, desire, tc, at)
    worst = max(worst, max(float(np.max(np.abs(a[k] - b[k]))) for k in a))
  print(f'prepared vs original ONNX, {frames} stateful frames: max |difference| = {worst:g}')
  return worst


def convert(target: str, out: Path | None = None) -> Path:
  from rknn.api import RKNN
  out = out or MODELS / f'driving_supercombo_{target}.rknn'  # the name modeld looks for (rknn_soc_tag)
  rknn = RKNN(verbose=False)
  rknn.config(target_platform=target, optimization_level=3)
  if rknn.load_onnx(model=str(PREPARED)) != 0:
    raise RuntimeError('rknn load_onnx failed')
  if rknn.build(do_quantization=False) != 0:
    raise RuntimeError('rknn build failed')
  if rknn.export_rknn(str(out)) != 0:
    raise RuntimeError('rknn export failed')
  rknn.release()
  print(f'wrote {out}')
  return out


def validate(target: str, frames: int = 4) -> dict[str, float]:
  from rknn.api import RKNN
  spec = json.loads(SIDECAR.read_text())
  rknn = RKNN(verbose=False)
  rknn.config(target_platform=target)
  rknn.load_onnx(model=str(PREPARED))
  rknn.build(do_quantization=False)
  if rknn.init_runtime() != 0:      # simulator
    raise RuntimeError('rknn simulator init failed')
  names = [o['name'] for o in spec['outputs']]
  order = [i['name'] for i in spec['inputs']]
  sim = _Stepper(lambda inp: dict(zip(names, rknn.inference([inp[n] for n in order], data_format='nchw'), strict=True)),
                 {i['name']: (tuple(i['shape']), np.dtype(i['dtype'])) for i in spec['inputs']})
  ref = _ort_model(SOURCE)
  worst: dict[str, float] = {}
  for img, desire, tc, at in _frames(frames):
    a, b = ref.step(img, desire, tc, at), sim.step(img, desire, tc, at)
    for k in a:
      worst[k] = max(worst.get(k, 0.0), float(np.max(np.abs(a[k] - b[k])) / (np.max(np.abs(a[k])) + 1e-3)))
  rknn.release()
  for k, v in sorted(worst.items()):
    print(f'  {k:24s} worst relative error {v:.4f}')
  return worst


def main() -> int:
  sys.path.insert(0, str(ROOT))
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument('command', choices=('prepare', 'check', 'convert', 'validate'))
  parser.add_argument('--target', choices=('rk3588', 'rk3576'), default='rk3588')
  parser.add_argument('--frames', type=int, default=4)
  args = parser.parse_args()
  if args.command == 'prepare':
    spec = prepare()
    print(f'wrote {PREPARED.name} and {SIDECAR.name}: inputs ' + ', '.join(f"{i['name']}{i['shape']}" for i in spec['inputs']))
  elif args.command == 'check':
    return 0 if check(args.frames) == 0.0 else 1
  elif args.command == 'convert':
    convert(args.target)
  else:
    validate(args.target, args.frames)
  return 0


if __name__ == '__main__':
  sys.exit(main())

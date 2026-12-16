#!/usr/bin/env python3
"""Convert openpilot 1.0's Scarab (`driving_supercombo.onnx`) to RKNN for the Rockchip boards.

  prepare   rewrite the ONNX for RKNN: every image tensor at the model boundary (new_img,
            state_img_q, next_state_img_q) becomes 2-D and is reshaped inside the graph, so
            rknn-toolkit2 never applies its NHWC layout to a 4-D/5-D NCHW tensor; writes
            driving_supercombo_rk.onnx and driving_supercombo_rk.json (I/O order, shapes,
            dtypes, output_slices). Scarab is opset 20 and rknn-toolkit2 reads <= 19: its only
            opset-20 op, Gelu, is written out as its formula (erf, or tanh for
            approximate='tanh') and the model is declared opset 19. Its one GatherND (index
            tuples of length 1) becomes a Gather, which rknn-toolkit2's own rewrite of it crashes on.
            The uint8 image tensors become float16 (they are only moved before a Cast to float16, and
            0-255 is exact in float16): rknn-toolkit2 aborts on uint8 in a float build.
            Needs onnx; runs anywhere.
  check     run the original and the prepared ONNX side by side in ONNX Runtime over N
            stateful frames; they agree to float rounding (Gelu written out).
  convert   build driving_supercombo_<target>.rknn for --target rk3588 / rk3576 with rknn-toolkit2
            (x86-64 Linux only), float16, no quantization.
  validate  run the built .rknn in rknn-toolkit2's simulator next to ONNX Runtime over N
            stateful frames and report the worst relative error per output.

Each SoC needs its own build: never copy an RKNN binary from one SoC to the other.
modeld loads driving_supercombo_<soc>.rknn with driving_supercombo_rk.json beside it
(selfdrive/modeld/runners/supercombo_runner.py). Commit the .json and both builds as .rknn.xz (no LFS;
each .rknn is over GitHub's 100 MB): modeld unpacks a .rknn.xz on first use.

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
RKNN_OPSET = 19                                # the newest ONNX opset rknn-toolkit2 2.5 loads


def images_to_float16(model) -> list[str]:
  """Make the uint8 image tensors at the boundary float16. Inside the graph they are only moved (Reshape, Slice,
  Concat, Gather) until a Cast to float16, and every 0-255 value is exact in float16; rknn-toolkit2 2.5 aborts
  on uint8 in a float build ('Not Support Dtype: 2'). modeld casts its uint8 frames to the dtype the sidecar names."""
  import onnx
  graph = model.graph
  changed = [v.name for v in list(graph.input) + list(graph.output) if v.type.tensor_type.elem_type == onnx.TensorProto.UINT8]
  for v in list(graph.input) + list(graph.output):
    if v.name in changed:
      v.type.tensor_type.elem_type = onnx.TensorProto.FLOAT16
  kept = [v for v in graph.value_info if v.type.tensor_type.elem_type != onnx.TensorProto.UINT8]
  del graph.value_info[:]
  graph.value_info.extend(kept)
  moving, frontier = {'Reshape', 'Slice', 'Concat', 'Gather', 'Unsqueeze', 'Squeeze'}, set(changed)
  while frontier:   # only pixel moves may touch these tensors before a Cast, or float16 would change the result
    nxt = set()
    for n in graph.node:
      if not frontier.intersection(n.input):
        continue
      if n.op_type == 'Cast':
        continue
      if n.op_type not in moving:
        raise RuntimeError(f'{n.op_type} {n.name} computes on a uint8 image tensor; float16 would change it')
      nxt.update(n.output)
    frontier = nxt
  return changed


def gathernd_to_gather(model) -> int:
  """GatherND with batch_dims 0 and index tuples of length 1 is Gather on axis 0. rknn-toolkit2 2.5's own
  convert_gathernd_to_gather rule crashes on Scarab's one GatherND ('inputs or outputs must be set')."""
  import onnx
  from onnx import helper, numpy_helper
  graph = model.graph
  shapes = {v.name: _dims(v) for v in onnx.shape_inference.infer_shapes(model).graph.value_info}
  shapes.update({t.name: list(t.dims) for t in graph.initializer})
  axes = 'gathernd__axes_last'
  graph.initializer.append(numpy_helper.from_array(np.array([-1], np.int64), axes))
  out, count = [], 0
  for node in graph.node:
    batch_dims = next((a.i for a in node.attribute if a.name == 'batch_dims'), 0)
    idx_shape = shapes.get(node.input[1], []) if node.op_type == 'GatherND' else []
    if node.op_type != 'GatherND' or batch_dims != 0 or not idx_shape or idx_shape[-1] != 1:
      out.append(node)
      continue
    flat = node.input[1] + '__flat'
    out += [helper.make_node('Squeeze', [node.input[1], axes], [flat]),
            helper.make_node('Gather', [node.input[0], flat], [node.output[0]], axis=0, name=node.name)]
    count += 1
  del graph.node[:]
  graph.node.extend(out)
  return count


def lower_gelu(model) -> int:
  """Replace every Gelu (an opset-20 op) by its definition in opset-19 ops; returns how many."""
  import onnx
  from onnx import helper, numpy_helper
  graph = model.graph
  inferred = onnx.shape_inference.infer_shapes(model)   # Scarab runs some Gelus in float16
  elem = {v.name: v.type.tensor_type.elem_type for v in list(inferred.graph.value_info) + list(graph.input)}
  consts = {'half': 0.5, 'one': 1., 'inv_sqrt2': 1 / math.sqrt(2.), 'tanh_k': math.sqrt(2. / math.pi), 'tanh_c': 0.044715,
            'three': 3.}
  for k, v in consts.items():
    graph.initializer.append(numpy_helper.from_array(np.array(v, np.float32), f'gelu__{k}'))
  c = {k: f'gelu__{k}' for k in consts}
  out, count = [], 0
  for node in graph.node:
    if node.op_type != 'Gelu':
      out.append(node)
      continue
    x, y, t = node.input[0], node.output[0], f'gelu{count}__'
    pre, post = [], []
    if elem[x] == onnx.TensorProto.FLOAT16:   # computed in float32 as ONNX Runtime's Gelu does, then cast back
      pre = [helper.make_node('Cast', [x], [t + 'x32'], to=onnx.TensorProto.FLOAT)]
      post = [helper.make_node('Cast', [t + 'y32'], [y], to=onnx.TensorProto.FLOAT16, name=node.name)]
      x, y = t + 'x32', t + 'y32'
    approx = next((a.s.decode() for a in node.attribute if a.name == 'approximate'), 'none')
    mk = helper.make_node
    if approx == 'tanh':   # 0.5 x (1 + tanh(sqrt(2/pi) (x + 0.044715 x^3)))
      inner = [mk('Pow', [x, c['three']], [t + 'x3']), mk('Mul', [t + 'x3', c['tanh_c']], [t + 'cx3']),
               mk('Add', [x, t + 'cx3'], [t + 'sum']), mk('Mul', [t + 'sum', c['tanh_k']], [t + 'arg']),
               mk('Tanh', [t + 'arg'], [t + 'f'])]
    else:                  # 0.5 x (1 + erf(x / sqrt 2))
      inner = [mk('Mul', [x, c['inv_sqrt2']], [t + 'arg']), mk('Erf', [t + 'arg'], [t + 'f'])]
    out += pre + inner + [mk('Add', [t + 'f', c['one']], [t + 'f1']), mk('Mul', [x, t + 'f1'], [t + 'xf']),
                          mk('Mul', [t + 'xf', c['half']], [y], name=node.name if not post else '')] + post
    count += 1
  del graph.node[:]
  graph.node.extend(out)
  return count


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
  lower_gelu(model)
  gathernd_to_gather(model)
  images_to_float16(model)
  for opset in model.opset_import:
    if opset.domain in ('', 'ai.onnx'):
      opset.version = min(opset.version, RKNN_OPSET)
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
  types = {'tensor(uint8)': np.uint8, 'tensor(float)': np.float32, 'tensor(float16)': np.float16}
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
  rel: dict[str, float] = {}
  for img, desire, tc, at in _frames(frames):
    a, b = ref.step(img, desire, tc, at), rk.step(img, desire, tc, at)
    for k in a:   # worst difference relative to the output's own scale
      scale = max(float(np.max(np.abs(a[k].astype(np.float32)))), 1e-6)
      rel[k] = max(rel.get(k, 0.), float(np.max(np.abs(a[k].astype(np.float32) - b[k].astype(np.float32)))) / scale)
  worst = max(rel.values())
  print(f'prepared vs original ONNX, {frames} stateful frames: worst relative difference = {worst:.2e} ' +
        f'({max(rel, key=rel.get)}); ' + ', '.join(f'{k} {v:.1e}' for k, v in sorted(rel.items())))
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
  import lzma
  packed = out.with_name(out.name + '.xz')   # what git stores: each build is over GitHub's 100 MB
  packed.write_bytes(lzma.compress(out.read_bytes(), preset=9))
  print(f'wrote {out} and {packed.name} ({packed.stat().st_size / 1e6:.0f} MB)')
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

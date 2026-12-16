#!/usr/bin/env python3
"""openpilot 1.0's driving model (one network with recurrent state) behind the driving-runner contract.

The runner only executes one step through the inferenced HAL: RKNN on the board
(`driving_supercombo_<soc>.rknn`, built by tools/supercombo_to_rknn.py), ONNX Runtime on a PC
(`driving_supercombo.onnx`). modeld keeps the recurrent state, as upstream's ModelState does.

The RKNN build has its image tensors flattened to 2-D (rknn-toolkit2 would otherwise apply its NHWC
layout to them); `driving_supercombo_rk.json`, written next to it, gives its input order, shapes,
output names and output slices. For an ONNX file they come from the file itself.
"""
from __future__ import annotations

import base64
import json
import pickle
import time
from pathlib import Path
from typing import Any

import numpy as np

from openpilot.common.swaglog import cloudlog
from openpilot.system.inferenced import InferenceClient
from openpilot.system.inferenced.compute import ModelConfig
from openpilot.selfdrive.modeld.runners.driving_runner import DrivingRunner, DrivingModelSpec, DrivingRunnerResult

SIDECAR_NAME = 'driving_supercombo_rk.json'
_DTYPES = {1: 'float32', 2: 'uint8', 10: 'float16'}


def supercombo_spec(path: Path) -> DrivingModelSpec:
  """Input order/shapes/dtypes, output names and output slices of a supercombo artifact."""
  if path.suffix == '.onnx':
    import onnx
    model = onnx.load(str(path), load_external_data=False)
    dims = lambda v: [d.dim_value for d in v.type.tensor_type.shape.dim]  # noqa: E731
    spec = {'inputs': [{'name': i.name, 'shape': dims(i), 'dtype': _DTYPES[i.type.tensor_type.elem_type]} for i in model.graph.input],
            'outputs': [{'name': o.name, 'shape': dims(o)} for o in model.graph.output],
            'output_slices': {p.key: p.value for p in model.metadata_props}['output_slices']}
  else:
    spec = json.loads((path.parent / SIDECAR_NAME).read_text())
  return DrivingModelSpec(
    name='driving_supercombo',
    path=path,
    input_shapes={i['name']: tuple(i['shape']) for i in spec['inputs']},
    output_shapes={o['name']: tuple(o['shape']) for o in spec['outputs']},
    metadata={'input_dtypes': {i['name']: np.dtype(i['dtype']) for i in spec['inputs']},
              'output_names': [o['name'] for o in spec['outputs']],
              'output_slices': pickle.loads(base64.b64decode(spec['output_slices']))},
  )


class SupercomboRunner(DrivingRunner):
  is_monolithic = True

  def __init__(self, spec: DrivingModelSpec, client: InferenceClient, backend: Any | None = None, use_npu_core: int = 0) -> None:
    super().__init__(spec)
    self.spec = spec
    self._client = client
    self._backend = backend if backend is not None else client.inference_backend()
    self._use_npu_core = use_npu_core
    assert spec.metadata is not None
    self.output_names: list[str] = spec.metadata['output_names']

  @property
  def backend_name(self) -> str:
    return self._backend.backend_type.name

  @property
  def output_slices(self) -> dict[str, slice]:
    assert self.spec.metadata is not None
    return self.spec.metadata['output_slices']

  def load(self) -> None:
    if self._loaded:
      return
    if not self.spec.path.exists():
      raise FileNotFoundError(f'driving model not found: {self.spec.path}')
    config = ModelConfig(name=self.spec.name, path=str(self.spec.path), input_shapes=self.spec.input_shapes,
                         output_shapes=self.spec.output_shapes, npu_cores=self._use_npu_core)
    if not self._backend.load_model(config):
      raise RuntimeError(f'failed to load {self.spec.path}')
    self._loaded = True
    cloudlog.info(f'SupercomboRunner loaded {self.spec.path} on {self.backend_name}')

  def run(self, inputs: dict[str, np.ndarray]) -> DrivingRunnerResult:
    if not self._loaded:
      raise RuntimeError('SupercomboRunner: model not loaded')
    t0 = time.perf_counter()
    # the RKNN backend feeds inputs positionally: keep the compiled order
    result = self._backend.infer(self.spec.name, {name: inputs[name] for name in self.spec.input_shapes})
    exec_time_ms = (time.perf_counter() - t0) * 1000.
    if not result.success:
      return DrivingRunnerResult(False, {}, result.error_message or 'supercombo inference failed', exec_time_ms)
    outputs = result.outputs or {}
    if isinstance(outputs.get('outputs'), list):  # RKNN: unnamed, in compiled order
      outputs = dict(zip(self.output_names, outputs['outputs'], strict=True))
    return DrivingRunnerResult(True, {name: np.asarray(outputs[name]) for name in self.output_names}, '', exec_time_ms)

  def release(self) -> None:
    self._loaded = False

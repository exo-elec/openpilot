"""Warp a camera's NV12 frame to the driving model's input, on the CPU (numpy).

The same warp as upstream openpilot 1.0's `tinygrad_repo/examples/openpilot/compile_warp.py`
(`--layout yuv420`): nearest-neighbour perspective sampling of Y, U and V, then the model's
6-channel packing (Y[0::2,0::2], Y[1::2,0::2], Y[0::2,1::2], Y[1::2,1::2], U, V).

Upstream runs it in tinygrad on the model's device, compiled for the comma 3 cameras' NV12 layout.
The Rockchip boards feed the RKNN model from host memory and their cameras have their own layout,
so the frame layout is read from each VisionBuf (width, height, stride, uv_offset) instead.
"""
from __future__ import annotations

import numpy as np

MODEL_W, MODEL_H = 512, 256
FRAME_SHAPE = (6, MODEL_H // 2, MODEL_W // 2)
_UV_SCALE = np.array([[1.0, 1.0, 0.5], [1.0, 1.0, 0.5], [2.0, 2.0, 1.0]], dtype=np.float32)


class _Grid:
  def __init__(self, w: int, h: int):
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    self.x, self.y = xs.ravel(), ys.ravel()
    self.shape = (h, w)


_Y_GRID = _Grid(MODEL_W, MODEL_H)
_UV_GRID = _Grid(MODEL_W // 2, MODEL_H // 2)


def _sample(src: np.ndarray, m_inv: np.ndarray, grid: _Grid) -> np.ndarray:
  w = m_inv[2, 0] * grid.x + m_inv[2, 1] * grid.y + m_inv[2, 2]
  with np.errstate(divide='ignore', invalid='ignore'):  # the all-zero transform modeld starts with, before calibration
    sx = np.nan_to_num((m_inv[0, 0] * grid.x + m_inv[0, 1] * grid.y + m_inv[0, 2]) / w, nan=0., posinf=0., neginf=0.)
    sy = np.nan_to_num((m_inv[1, 0] * grid.x + m_inv[1, 1] * grid.y + m_inv[1, 2]) / w, nan=0., posinf=0., neginf=0.)
  x = np.clip(np.round(sx), 0, src.shape[1] - 1).astype(np.intp)
  y = np.clip(np.round(sy), 0, src.shape[0] - 1).astype(np.intp)
  return src[y, x].reshape(grid.shape)


def warp_nv12(data, width: int, height: int, stride: int, uv_offset: int, m_inv: np.ndarray) -> np.ndarray:
  """One NV12 frame (`data`: bytes-like) -> uint8 (6, 128, 256)."""
  raw = np.frombuffer(data, dtype=np.uint8)
  m_inv = np.asarray(m_inv, dtype=np.float32).reshape(3, 3)
  y_plane = raw[:height * stride].reshape(height, stride)[:, :width]
  uv = raw[uv_offset:uv_offset + (height // 2) * stride].reshape(height // 2, stride)
  m_uv = m_inv * _UV_SCALE
  y = _sample(y_plane, m_inv, _Y_GRID)
  u = _sample(uv[:, 0:width:2], m_uv, _UV_GRID)
  v = _sample(uv[:, 1:width:2], m_uv, _UV_GRID)
  return np.stack([y[0::2, 0::2], y[1::2, 0::2], y[0::2, 1::2], y[1::2, 1::2], u, v])


def warp_buf(buf, m_inv: np.ndarray) -> np.ndarray:
  """A VisionBuf (or anything with data/width/height/stride/uv_offset) -> uint8 (6, 128, 256)."""
  return warp_nv12(buf.data, buf.width, buf.height, buf.stride, buf.uv_offset, m_inv)

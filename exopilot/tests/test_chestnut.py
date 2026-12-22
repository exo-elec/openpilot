"""Chestnut eGPU support, as upstream openpilot 1.0 has it (selfdrive/modeld/helpers.py, system/hardware/chestnut)."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

try:
  from openpilot.common.hardware.usb import (
    CHESTNUT_USB_PRODUCT,
    is_chestnut_usb_id,
    set_usb_state,
  )
except ModuleNotFoundError:
  from common.hardware.usb import (  # noqa: TID251
    CHESTNUT_USB_PRODUCT,
    is_chestnut_usb_id,
    set_usb_state,
  )

try:
  from openpilot.system.hardware.chestnut.status import ChestnutStatus
except ModuleNotFoundError:
  _st_path = Path(__file__).resolve().parents[2] / 'system' / 'hardware' / 'chestnut' / 'status.py'
  _st_spec = importlib.util.spec_from_file_location('chestnut_status_mod', _st_path)
  assert _st_spec is not None and _st_spec.loader is not None
  _st_mod = importlib.util.module_from_spec(_st_spec)
  _st_spec.loader.exec_module(_st_mod)
  ChestnutStatus = _st_mod.ChestnutStatus

from openpilot.selfdrive.modeld import helpers


def test_cereal_chestnut_schema_and_services():
  svc_path = Path(__file__).resolve().parents[2] / 'cereal' / 'services.py'
  spec = importlib.util.spec_from_file_location('cereal_services_mod', svc_path)
  assert spec is not None and spec.loader is not None
  svc_mod = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(svc_mod)
  assert 'chestnutState' in svc_mod.SERVICE_LIST
  assert 'chestnutGpuState' in svc_mod.SERVICE_LIST

  schema_text = (Path(__file__).resolve().parents[2] / 'cereal' / 'log.capnp').read_text()
  no_comments = '\n'.join(line.split('#')[0] for line in schema_text.splitlines())
  for struct_hdr, required in (
    ('struct DeviceState', ('chestnutPresent', 'usbState')),
    ('struct Event ', ('chestnutState', 'chestnutGpuState')),
  ):
    m = re.search(struct_hdr + r'.*?\n\}', no_comments, re.S)
    assert m is not None, struct_hdr
    body = m.group(0)
    for field_name in required:
      assert field_name in body
    ords = sorted({int(x) for x in re.findall(r'@(\d+)', body)})
    assert ords == list(range(max(ords) + 1)), f'Non-contiguous ordinals in {struct_hdr}'

  try:
    from cereal import log
  except ImportError:
    return

  ds = log.DeviceState.new_message()
  set_usb_state(ds, [{
    'busnum': 2,
    'devnum': 3,
    'vendorId': 0xADD1,
    'productId': 0x0001,
    'speedMbps': 10000,
    'manufacturer': 'comma',
    'product': CHESTNUT_USB_PRODUCT,
    'linkErrorCount': 0,
    'usb3Lane': 'a',
  }])
  assert ds.chestnutPresent is True
  assert len(ds.usbState.devices) == 1
  assert ds.usbState.devices[0].speedMbps == 10000

  ev = log.Event.new_message()
  ev.init('chestnutState')
  ev.chestnutState.tempC = 64.5
  ev.chestnutState.supplyVoltage = 12100
  assert ev.chestnutState.tempC == pytest.approx(64.5)
  assert ev.chestnutState.supplyVoltage == 12100


def test_chestnut_usb_ids_and_status_alerts():
  assert is_chestnut_usb_id(0xADD1, 0x0001) is True
  assert is_chestnut_usb_id(0x174C, 0x2464) is False
  assert is_chestnut_usb_id(0x174C, 0x2464, include_bootloader=True) is True

  alerts = {}
  st = ChestnutStatus()
  slow_dev = [{'vendorId': 0xADD1, 'productId': 0x0001, 'speedMbps': 480, 'product': CHESTNUT_USB_PRODUCT}]
  st.update(True, 'dev/NGP10', slow_dev, False, False, None, None, lambda k, v, e=None: alerts.__setitem__(k, (v, e)))
  assert alerts['Offroad_ChestnutUsbSlow'] == (True, '480 Mbps')
  assert alerts['Offroad_ChestnutOverheated'][0] is False

  hot_state = NS(supplyVoltage=12000, supplyFault=False, pcieLtssm=0x78, tempC=101.0, memoryTempC=80.0)
  fast_dev = [{'vendorId': 0xADD1, 'productId': 0x0001, 'speedMbps': 10000, 'product': CHESTNUT_USB_PRODUCT}]
  st.update(False, 'dev/NGP10', fast_dev, False, True, None, hot_state, lambda k, v, e=None: alerts.__setitem__(k, (v, e)))
  assert alerts['Offroad_ChestnutOverheated'][0] is True


def test_ngp10_has_no_bigmodeld_or_plp():
  root = Path(__file__).resolve().parents[2]
  src = (root / 'system' / 'manager' / 'process_config.py').read_text()
  assert 'bigmodeld' not in src
  assert 'plpd' not in src
  assert not (root / 'exopilot' / 'system' / 'plp').exists()
  assert not (root / 'exopilot' / 'selfdrive' / 'modeld' / 'bigmodel').exists()


def _usb_device(root: Path, name: str, vid: int, pid: int, product: str) -> None:
  d = root / name
  d.mkdir()
  (d / 'idVendor').write_text(f'{vid:04x}\n')
  (d / 'idProduct').write_text(f'{pid:04x}\n')
  (d / 'product').write_text(product + '\n')


def test_chestnut_present_needs_current_firmware(tmp_path, monkeypatch):
  monkeypatch.setattr(helpers, 'USB_DEVICES_PATH', tmp_path)
  assert not helpers.chestnut_present()
  _usb_device(tmp_path, '1-1', 0xADD1, 0x0001, 'custom old-CLEAN')
  assert not helpers.chestnut_present()            # out-of-date firmware: hardwared flashes it first
  _usb_device(tmp_path, '1-2', 0xADD1, 0x0001, CHESTNUT_USB_PRODUCT)
  assert helpers.chestnut_present()


def test_chestnut_compiled_needs_model_and_warp(tmp_path, monkeypatch):
  monkeypatch.setattr(helpers, 'MODELS_DIR', tmp_path)
  assert not helpers.chestnut_compiled()
  (tmp_path / 'big_driving_tinygrad.pkl').write_bytes(b'x')
  assert not helpers.chestnut_compiled()
  (tmp_path / 'big_driving_warp_1928x1208_tinygrad.pkl').write_bytes(b'x')
  assert helpers.chestnut_compiled()
  assert helpers.modeld_pkl_path(True) == tmp_path / 'big_driving_tinygrad.pkl'
  assert helpers.modeld_pkl_path(False) == tmp_path / 'driving_tinygrad.pkl'


def test_fetch_big_model_lists_upstream_artifacts():
  from openpilot.selfdrive.modeld import fetch_big_model
  assert set(fetch_big_model.ARTIFACTS) == {'big_driving_tinygrad.pkl', 'big_driving_warp_1344x760_tinygrad.pkl',
                                            'big_driving_warp_1928x1208_tinygrad.pkl'}


def test_overheat_alert_survives_the_fallback_and_the_warp_must_match_the_camera(tmp_path, monkeypatch):
  alerts = {}
  st = ChestnutStatus()
  fast_dev = [{'vendorId': 0xADD1, 'productId': 0x0001, 'speedMbps': 10000, 'product': CHESTNUT_USB_PRODUCT}]
  hot_state = NS(supplyVoltage=12000, supplyFault=False, pcieLtssm=0x78, tempC=101.0, memoryTempC=80.0)
  st.update(False, 'dev/NGP10', fast_dev, False, True, None, hot_state, lambda k, v, e=None: alerts.__setitem__(k, (v, e)))
  assert alerts['Offroad_ChestnutOverheated'][0] is True
  # After fallback (chestnut_state becomes None while USB device still present), overheat alert MUST remain set!
  st.update(False, 'dev/NGP10', fast_dev, False, True, None, None, lambda k, v, e=None: alerts.__setitem__(k, (v, e)))
  assert alerts['Offroad_ChestnutOverheated'][0] is True

  # Resolution-specific warp check
  monkeypatch.setattr(helpers, 'MODELS_DIR', tmp_path)
  (tmp_path / 'big_driving_tinygrad.pkl').write_bytes(b'x')
  (tmp_path / 'big_driving_warp_1928x1208_tinygrad.pkl').write_bytes(b'x')
  assert helpers.chestnut_compiled(1928, 1208) is True
  assert helpers.chestnut_compiled(1344, 760) is False


def test_model_frame_copy_repacks_a_buffer_with_another_stride():
  import numpy as np
  from openpilot.selfdrive.modeld.modeld import ModelState

  m = ModelState.__new__(ModelState)
  m.cam_w, m.cam_h, m.stride, m.y_height, m.uv_height = 4, 4, 8, 6, 3
  m.uv_offset, m.frame_copy_size = 48, 72
  y, uv = np.arange(1, 17, dtype=np.uint8).reshape(4, 4), np.arange(101, 109, dtype=np.uint8).reshape(2, 4)
  dst = np.full(72, 255, dtype=np.uint8)
  m._copy_nv12_frame(dst, NS(data=np.concatenate([y.ravel(), uv.ravel()]), stride=4, uv_offset=16))
  assert (dst[:48].reshape(6, 8)[:4, :4] == y).all() and (dst[48:].reshape(3, 8)[:2, :4] == uv).all()
  same = np.arange(80, dtype=np.uint8)
  m._copy_nv12_frame(dst, NS(data=same, stride=8, uv_offset=48))
  assert (dst == same[:72]).all()

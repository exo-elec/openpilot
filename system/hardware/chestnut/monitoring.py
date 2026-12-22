import struct

try:
  import usb1
except ImportError:
  usb1 = None  # type: ignore[assignment]

import cereal.messaging as messaging
from cereal.services import SERVICE_LIST
from openpilot.common.swaglog import cloudlog
try:
  from openpilot.common.hardware.usb import CHESTNUT_USB_PRODUCT, get_usb_state, is_chestnut_usb_id
except ModuleNotFoundError:
  from common.hardware.usb import CHESTNUT_USB_PRODUCT, get_usb_state, is_chestnut_usb_id  # noqa: TID251


def read_chestnut_state(handle, gpu_state=None):
  msg = messaging.new_message('chestnutState')
  if gpu_state is not None:
    msg.chestnutState = gpu_state
  state = msg.chestnutState
  usb_errors = (usb1.USBError, struct.error) if usb1 is not None else (OSError, struct.error)
  try:
    raw = handle.controlRead(0xC0, 0xC0, 0, 0, 5, timeout=100)
    state.supplyVoltage, state.supplyCurrent, state.supplyFault = struct.unpack('<Hh?', bytes(raw))
    raw = handle.controlRead(0xC0, 0xE4, 0xB450, 0, 1, timeout=100)
    state.pcieLtssm, = struct.unpack('B', bytes(raw))
    msg.valid = True
  except usb_errors:
    msg.valid = False
  return msg


def chestnut_state_thread(end_event):
  if usb1 is None:
    # Keep the thread alive until shutdown so hardwared's thread monitor does not kill hardwared.
    end_event.wait()
    return
  pm = messaging.PubMaster(['chestnutState'])
  sm = messaging.SubMaster(['chestnutGpuState'])
  while not end_event.is_set():
    handle = None
    try:
      with usb1.USBContext() as context:
        while not end_event.is_set():
          if handle is None:
            devices = [d for d in get_usb_state() if is_chestnut_usb_id(d['vendorId'], d['productId']) and
                       d['product'] == CHESTNUT_USB_PRODUCT]
            if len(devices) == 1:
              try:
                handle = context.openByVendorIDAndProductID(devices[0]['vendorId'], devices[0]['productId'], skip_on_error=True)
              except usb1.USBError:
                pass
          if handle is not None:
            sm.update(0)
            gpu_valid = sm.alive['chestnutGpuState'] and sm.valid['chestnutGpuState']
            msg = read_chestnut_state(handle, sm['chestnutGpuState'] if gpu_valid else None)
            if not msg.valid:
              handle.close()
              handle = None
            # Preserve valid USB EP0 board telemetry (supplyVoltage/supplyFault/pcieLtssm) even offroad
            # or during mid-drive GPU faults when chestnutGpuState is not active.
            pm.send('chestnutState', msg)
          end_event.wait(1 / SERVICE_LIST['chestnutState'].frequency if handle is not None else 1.)
    except Exception:
      cloudlog.exception("chestnut state thread error, retrying")
      end_event.wait(1.0)
    finally:
      if handle is not None:
        try:
          handle.close()
        except Exception:
          pass

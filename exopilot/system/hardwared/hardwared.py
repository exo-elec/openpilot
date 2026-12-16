#!/usr/bin/env python3
"""
hardwared - Shared Hardware Management Daemon for Rockchip boards

Manages:
- PMIC power monitoring: every kernel regulator with a voltage, found by its
  sysfs name, checked against its own device-tree constraints
- Hardware initialization and configuration
- Core affinity management
- Car power/ignition detection
- Integration with thermal management
- Chestnut eGPU: USB bridge firmware, board state (chestnutState) and offroad
  alerts, as upstream openpilot 1.0's hardwared does on the comma 3
- deviceState: whether the device is started (onroad), its type, storage,
  memory, CPU and USB state, as upstream's hardwared publishes it. The manager
  starts and stops the onroad processes from deviceState.started.

Publishes:
  - hardwareState: Power state, hardware status, and thermal info

This consolidates functionality from the separate power_monitor daemon
into the standard OpenPilot hardwared pattern.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from enum import IntEnum

from cereal import messaging
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.common.core_config import set_daemon_affinity
from openpilot.common.params import Params
from openpilot.common.basedir import BASEDIR
from openpilot.common.git import get_short_branch
from openpilot.common.hardware.usb import CHESTNUT_FW_VERSION, CHESTNUT_USB_PRODUCT, get_usb_state, is_chestnut_usb_id, set_usb_state
from openpilot.system.hardware import HARDWARE
from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
from openpilot.system.hardware.chestnut.monitoring import chestnut_state_thread
from openpilot.system.hardware.chestnut.status import ChestnutStatus


class RailStatus(IntEnum):
    """Power rail status."""
    OK = 0
    WARNING = 1
    CRITICAL = 2
    UNKNOWN = 3


@dataclass
class PowerRail:
    """Power rail information."""
    name: str
    nominal_voltage: float
    voltage: float = 0.0
    enabled: bool = False
    status: RailStatus = RailStatus.UNKNOWN

    def check_status(self) -> RailStatus:
        """Update and return rail status based on voltage."""
        if self.voltage <= 0:
            self.status = RailStatus.UNKNOWN
        elif self.voltage < self.nominal_voltage * 0.9:
            self.status = RailStatus.CRITICAL
        elif self.voltage < self.nominal_voltage * 0.95:
            self.status = RailStatus.WARNING
        else:
            self.status = RailStatus.OK
        return self.status


REGULATOR_SYSFS = "/sys/class/regulator"
DEVFREQ_SYSFS = "/sys/class/devfreq"


def _read(path: str) -> str | None:
    try:
        with open(path) as f:
            return f.read().strip()
    except (OSError, PermissionError):
        return None


def discover_regulators(root: str | None = None) -> dict[str, str]:
    """Rail name -> its sysfs dir, for every regulator that reports a voltage.

    The kernel names these dirs regulator.N and keeps the rail name (from the
    device tree's regulator-name) in `name`, so rails are found by name
    rather than by a hardcoded per-board list. Duplicate names keep the first.
    """
    rails: dict[str, str] = {}
    for d in sorted(glob.glob(os.path.join(root or REGULATOR_SYSFS, "regulator.*"))):
        name = _read(os.path.join(d, "name"))
        if name and name not in rails and _read(os.path.join(d, "microvolts")) is not None:
            rails[name] = d
    return rails


def discover_devfreq_governor(kind: str, root: str | None = None) -> str | None:
    """Governor node of a devfreq device by kind ('npu', 'dmc'): <addr>.npu
    differs per SoC (ffa30000.npu on RK3588), so it is found, not hardcoded."""
    for pattern in (f"*.{kind}/governor", f"{kind}/governor"):
        hits = sorted(glob.glob(os.path.join(root or DEVFREQ_SYSFS, pattern)))
        if hits:
            return hits[0]
    return None



# Upstream openpilot 1.0's hardwared.Chestnut, unchanged: the comma 3's hardwared is not on this branch.
class Chestnut:
    # flash before going onroad; modeld ignores chestnut until the product string matches
    MAX_ATTEMPTS = 3
    RETRY_INTERVAL = 20.
    STARTUP_TIMEOUT = 30.

    def __init__(self):
        self.thread: threading.Thread | None = None
        self.mismatch = False
        self.flashed = False
        self.attempts = 0
        self.last_attempt = 0.

    @property
    def flashing(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    @property
    def failed(self) -> bool:
        return self.mismatch and self.attempts >= self.MAX_ATTEMPTS and self.thread is not None and not self.thread.is_alive() and not self.flashed

    def flash(self) -> None:
        ret = subprocess.run(["sudo", sys.executable, os.path.join(BASEDIR, "system/hardware/chestnut/flash.py"), CHESTNUT_FW_VERSION],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
        cloudlog.event("chestnut flash done", returncode=ret.returncode, output=ret.stdout[-1000:], error=ret.returncode != 0)
        self.flashed = ret.returncode == 0

    def update(self, offroad: bool, usb_state: list[dict]) -> None:
        self.mismatch = any(is_chestnut_usb_id(d["vendorId"], d["productId"], include_bootloader=True) and
                            d["product"] != CHESTNUT_USB_PRODUCT for d in usb_state)
        if not self.mismatch:
            self.flashed = False
            return
        if not offroad or self.flashed or self.attempts >= self.MAX_ATTEMPTS:
            return
        if self.flashing:
            return
        if self.attempts > 0 and time.monotonic() - self.last_attempt < self.RETRY_INTERVAL:
            return
        self.attempts += 1
        self.last_attempt = time.monotonic()
        cloudlog.warning(f"chestnut firmware out of date, flashing (attempt {self.attempts})")
        self.thread = threading.Thread(target=self.flash, daemon=True)
        self.thread.start()


ONROAD_CYCLE_TIME = 1.  # seconds offroad after an onroad cycle is requested (upstream's value)
DATA_PATH = '/data' if os.path.isdir('/data') else '/'


def _free_space_percent(path: str = DATA_PATH) -> float:
    try:
        usage = shutil.disk_usage(path)
        return 100. * usage.free / usage.total
    except OSError:
        return 100.


def _memory_usage_percent() -> int:
    try:
        info = {}
        with open('/proc/meminfo') as f:
            for line in f:
                key, value = line.split(':', 1)
                info[key] = int(value.split()[0])
        return int(round(100. * (1. - info['MemAvailable'] / info['MemTotal'])))
    except (OSError, KeyError, ValueError, ZeroDivisionError):
        return 0


def _cpu_usage_percent(prev: list[tuple[int, int]]) -> tuple[list[int], list[tuple[int, int]]]:
    """Per-core busy percent since the previous call, from /proc/stat."""
    try:
        with open('/proc/stat') as f:
            rows = [line.split() for line in f if line.startswith('cpu') and line[3].isdigit()]
    except OSError:
        return [], prev
    now = [(sum(int(v) for v in r[1:]), int(r[4]) + int(r[5])) for r in rows]
    if len(prev) != len(now):
        return [0] * len(now), now
    usage = []
    for (total, idle), (ptotal, pidle) in zip(now, prev, strict=True):
        dt = total - ptotal
        usage.append(int(round(100. * (1. - (idle - pidle) / dt))) if dt > 0 else 0)
    return usage, now


class HardwareD:
    """Hardware management daemon using kernel-provided rail constraints.

    Rails: 02M's PMIC rail names are not in this repo's board DTS (the PMIC
    node comes from the vendor base tree), so no list is written here.
    Every kernel regulator that reports a voltage is monitored, and its
    nominal is its own device-tree lower constraint (min_microvolts), or the
    first voltage read when the DT sets none. Note that regulator
    `microvolts` is the programmed setpoint, not a measured value: this
    catches a rail programmed or dropped below its constraint, not sag under
    load (that needs an ADC).
    """

    def __init__(self):
        set_daemon_affinity("hardwared")

        self.pm = messaging.PubMaster(['powerState', 'deviceState'])
        self.params = Params()

        # Power rails, discovered from sysfs (see class docstring)
        self.rail_dirs = discover_regulators()
        self.rails: dict[str, PowerRail] = {}
        for name, d in self.rail_dirs.items():
            min_uv = _read(os.path.join(d, "min_microvolts"))
            nominal = int(min_uv) / 1e6 if min_uv and min_uv.isdigit() and int(min_uv) > 0 else 0.0
            self.rails[name] = PowerRail(name, nominal)
        cloudlog.info(f"hardwared: monitoring {len(self.rails)} regulators")

        self.car_power_connected = False
        self.last_under_voltage_report: list[str] | None = None

        self.initialized = False

        self.sm = messaging.SubMaster(['chestnutState'])
        self.chestnut = Chestnut()
        self.chestnut_status = ChestnutStatus()
        self.branch = get_short_branch() or ""
        self._offroad_alerts: dict[str, tuple[bool, str | None]] = {}
        self.end_event = threading.Event()

        self.usb_state: list[dict] = []
        self.offroad_cycle_until = 0.
        self.cpu_prev: list[tuple[int, int]] = []

        cloudlog.info("hardwared: Initialized")

    def _init_hardware(self) -> bool:
        """Initialize hardware configuration."""
        try:
            for kind in ("npu", "dmc"):
                path = discover_devfreq_governor(kind)
                if path:
                    self._set_governor(path, "performance")

            # Ensure camera nodes are accessible
            self._fix_camera_permissions()

            return True
        except Exception as e:
            cloudlog.error(f"hardwared: Hardware init failed: {e}")
            return False

    def _set_governor(self, path: str, governor: str) -> bool:
        """Set CPU/GPU/NPU governor."""
        try:
            if os.path.exists(path):
                with open(path, 'w') as f:
                    f.write(governor)
                return True
        except (OSError, PermissionError) as e:
            cloudlog.debug(f"hardwared: Could not set governor {path}: {e}")
        return False

    def _fix_camera_permissions(self):
        """Fix camera device permissions."""
        try:
            for pattern in ["/dev/video*", "/dev/media*", "/dev/v4l-subdev*"]:
                for device in glob.glob(pattern):
                    os.chmod(device, 0o666)
        except Exception as e:
            cloudlog.debug(f"hardwared: Camera permission fix failed: {e}")

    def _read_rail_voltage(self, name: str) -> float | None:
        """Programmed voltage of a rail (regulator.N/microvolts)."""
        v = _read(os.path.join(self.rail_dirs[name], "microvolts"))
        return int(v) / 1_000_000.0 if v and v.lstrip("-").isdigit() else None

    def _read_rail_status(self, name: str) -> bool:
        """Rail enabled? The sysfs attribute is `state` (enabled/disabled)."""
        return _read(os.path.join(self.rail_dirs[name], "state")) == "enabled"

    def _read_car_power(self) -> bool:
        """Read car power/ignition connection status."""
        # Try RK806 charger first
        try:
            path = "/sys/class/power_supply/rk806-charger/online"
            if os.path.exists(path):
                with open(path) as f:
                    return f.read().strip() == "1"
        except (OSError, PermissionError):
            pass

        # Fallback to USB power
        try:
            path = "/sys/class/power_supply/usb/online"
            if os.path.exists(path):
                with open(path) as f:
                    return f.read().strip() == "1"
        except (OSError, PermissionError):
            pass

        # Fallback to DC power
        try:
            path = "/sys/class/power_supply/dc/online"
            if os.path.exists(path):
                with open(path) as f:
                    return f.read().strip() == "1"
        except (OSError, PermissionError):
            pass

        return False

    def _update_rails(self):
        """Update all rail voltages and statuses."""
        for name, rail in self.rails.items():
            voltage = self._read_rail_voltage(name)
            if voltage is not None:
                rail.voltage = voltage
                if rail.nominal_voltage <= 0 and voltage > 0:
                    rail.nominal_voltage = voltage   # no DT constraint: first reading
            rail.enabled = self._read_rail_status(name)
            rail.check_status()

    def _check_under_voltage(self) -> list[str]:
        """Check for under-voltage conditions."""
        under_voltage = []
        for name, rail in self.rails.items():
            if rail.status == RailStatus.CRITICAL:
                under_voltage.append(f"{name}({rail.voltage:.2f}V)")
        return under_voltage

    def _log_under_voltage(self, under_voltage: list[str]):
        """Log under-voltage conditions with rate limiting."""
        if under_voltage != self.last_under_voltage_report:
            if under_voltage:
                cloudlog.error(f"hardwared: Under-voltage: {', '.join(under_voltage)}")
            else:
                cloudlog.info("hardwared: All rails normal")
            self.last_under_voltage_report = under_voltage.copy()

    def update(self):
        """Main update loop."""
        # Initialize hardware on first run
        if not self.initialized:
            self.initialized = self._init_hardware()

        # Read car power status
        self.car_power_connected = self._read_car_power()

        # Update rail readings
        self._update_rails()

        # Check for under-voltage
        under_voltage = self._check_under_voltage()
        self._log_under_voltage(under_voltage)

        # Publish power state
        msg = messaging.new_message('powerState', valid=True)
        ps = msg.powerState

        ps.carPowerConnected = self.car_power_connected

        # Rail statuses (capnp lists are sized up front; they have no append)
        rails = ps.init('rails', len(self.rails))
        for entry, (name, rail) in zip(rails, self.rails.items(), strict=True):
            entry.name = name
            entry.voltage = rail.voltage
            entry.status = int(rail.status)
            entry.enabled = rail.enabled

        self.pm.send('powerState', msg)

        self._update_chestnut()
        self._publish_device_state()

    def _started(self) -> bool:
        # upstream's onroad conditions that apply here: ignition (IgnitionOn, default 1: power is ignition), not cycling,
        # no excessive-actuation lockout, not uninstalling
        if self.params.get_bool("OnroadCycleRequested"):
            self.params.put_bool("OnroadCycleRequested", False)
            self.offroad_cycle_until = time.monotonic() + ONROAD_CYCLE_TIME
        return (self.params.get_bool("IgnitionOn") and time.monotonic() >= self.offroad_cycle_until and
                self.params.get("Offroad_ExcessiveActuation") is None and not self.params.get_bool("DoUninstall"))

    def _publish_device_state(self) -> None:
        msg = messaging.new_message('deviceState', valid=True)
        ds = msg.deviceState
        ds.started = self._started()
        try:
            ds.deviceType = HARDWARE.get_device_type()
        except Exception:
            ds.deviceType = 'unknown'
        ds.freeSpacePercent = _free_space_percent()
        ds.memoryUsagePercent = _memory_usage_percent()
        cpu, self.cpu_prev = _cpu_usage_percent(self.cpu_prev)
        ds.cpuUsagePercent = cpu
        set_usb_state(ds, self.usb_state)
        self.pm.send('deviceState', msg)

    def _set_offroad_alert(self, alert: str, show: bool, extra_text: str | None = None) -> None:
        if self._offroad_alerts.get(alert) != (show, extra_text):
            self._offroad_alerts[alert] = (show, extra_text)
            set_offroad_alert(alert, show, extra_text)

    def _update_chestnut(self) -> None:
        self.sm.update(0)
        usb_state = self.usb_state = get_usb_state()
        offroad = not self.params.get_bool("IsOnroad")
        self.chestnut.update(offroad, usb_state)
        valid = self.sm.alive['chestnutState'] and self.sm.valid['chestnutState']
        self.chestnut_status.update(offroad, self.branch, usb_state, self.chestnut.failed,
                                    self.params.get_bool("ChestnutLoading"), self.params.get("ChestnutActive"),
                                    self.sm['chestnutState'] if valid else None, self._set_offroad_alert)

    def run(self):
        """Main daemon loop."""
        rk = Ratekeeper(2)  # 2Hz, deviceState's service rate
        cloudlog.info("hardwared: Running")
        threading.Thread(target=chestnut_state_thread, args=(self.end_event,), daemon=True).start()

        while True:
            self.update()
            rk.keep_time()


def main():
    daemon = HardwareD()
    try:
        daemon.run()
    except KeyboardInterrupt:
        pass
    finally:
        daemon.end_event.set()


if __name__ == "__main__":
    main()

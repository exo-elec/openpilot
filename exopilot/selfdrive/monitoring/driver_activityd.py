#!/usr/bin/env python3
"""Publishes `driverMonitoringState` from driver activity (wheel, brake, gas), for devices with no driver camera.

Drop-in for `dmonitoringd`: same message, same 20 Hz, so `selfdrived` (events), `controlsd` (forced deceleration when
`awarenessStatus < 0`) and the UI are unchanged. Only the driver's own inputs count (`steeringPressed`, `brakePressed`,
`gasPressed`); openpilot's own steering torque never does.
"""
import cereal.messaging as messaging
from cereal import log
from openpilot.common.realtime import DT_DMON, Ratekeeper, config_realtime_process
from exopilot.selfdrive.controls.lib.driver_activity import DEFAULT_POLICY, DriverActivityMonitor, MonitorStatus

EventName = log.OnroadEvent.EventName


def driver_engaged(CS) -> bool:
  """Hands on the wheel or a foot on a pedal, as the car reports it. openpilot's own steering torque never counts."""
  return bool(CS.steeringPressed or CS.brakePressed or CS.gasPressed)


def state_msg(status: MonitorStatus, valid: bool, is_rhd: bool = False):
  events = []
  if status.event is not None:
    # These existing warning events are permanent alerts. Build the wire event
    # directly so this portable producer does not import controller hardware.
    events.append(log.OnroadEvent.new_message(name=getattr(EventName, status.event), permanent=True))
  msg = messaging.new_message('driverMonitoringState', valid=valid)
  msg.driverMonitoringState = {
    "events": events,
    "faceDetected": False,
    "isDistracted": False,
    "distractedType": 0,
    "awarenessStatus": float(status.awareness),
    "awarenessActive": float(status.awareness),
    "awarenessPassive": float(status.awareness),
    "stepChange": 0.0,
    "isLowStd": True,
    "hiStdCount": 0,
    "isActiveMode": False,
    "isRHD": bool(is_rhd),
  }
  return msg


class DriverActivityD:
  def __init__(self, policy: str = DEFAULT_POLICY):
    self.monitor = DriverActivityMonitor(policy, DT_DMON)

  def step(self, CS, enabled: bool, fresh: bool = True) -> MonitorStatus:
    """`fresh` False (carState or selfdriveState missing): keep draining, and let no old wheel or pedal press refill."""
    return self.monitor.update(CS.vEgo, enabled, bool(CS.standstill), fresh and driver_engaged(CS))


def steering_or_engaged(sm) -> bool:
  """openpilot drives, or ALCC steers alone: the driver is watched in both."""
  return bool(sm['selfdriveState'].enabled or (sm.alive['controlsState'] and sm['controlsState'].alccActive))


def main():
  from openpilot.common.params import Params
  config_realtime_process([0, 1, 2, 3], 5)  # as dmonitoringd
  params = Params()
  policy = (params.get("DriverActivityPolicy") or DEFAULT_POLICY)
  policy = policy.decode() if isinstance(policy, bytes) else str(policy)
  daemon = DriverActivityD(policy)
  # controlsState only adds ALCC: a missing one must not make the monitor's own output invalid
  sm = messaging.SubMaster(['carState', 'selfdriveState', 'controlsState'], ignore_alive=['controlsState'], ignore_valid=['controlsState'],
                           ignore_avg_freq=['controlsState'], frequency=1.0 / DT_DMON)
  pm = messaging.PubMaster(['driverMonitoringState'])
  rk = Ratekeeper(1.0 / DT_DMON, print_delay_threshold=None)
  frame = 0
  is_rhd = params.get_bool("DeviceIsRhd")
  while True:
    sm.update(0)
    if frame % 20 == 0:
      daemon.monitor.set_policy(params.get("DriverActivityPolicy") or DEFAULT_POLICY)
      # No driver camera to see which side the wheel is on, so the driving side comes from the DeviceIsRhd param.
      # modeld turns isRHD into the model's traffic_convention input (True = drive on the left, as in Thailand).
      is_rhd = params.get_bool("DeviceIsRhd")
    fresh = sm.all_checks(['carState', 'selfdriveState'])
    status = daemon.step(sm['carState'], steering_or_engaged(sm), fresh)
    pm.send('driverMonitoringState', state_msg(status, fresh, is_rhd))
    rk.keep_time()
    frame += 1


if __name__ == '__main__':
  main()

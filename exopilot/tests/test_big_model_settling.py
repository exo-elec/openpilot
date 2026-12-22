"""While the big model loads, selfdrived must not report commIssue for a service that only waits for modelV2."""
import re
from pathlib import Path

from openpilot.selfdrive.selfdrived.selfdrived import MODEL_DERIVED_SERVICES

ROOT = Path(__file__).resolve().parents[2]
# daemon -> the service it publishes that selfdrived listens to
PUBLISHERS = {'selfdrive/controls/radard.py': 'radarState', 'selfdrive/controls/plannerd.py': 'longitudinalPlan',
              'selfdrive/locationd/calibrationd.py': 'liveCalibration', 'selfdrive/locationd/locationd.py': 'livePose',
              'selfdrive/locationd/paramsd.py': 'liveParameters', 'selfdrive/locationd/torqued.py': 'liveTorqueParameters',
              'selfdrive/locationd/lagd.py': 'liveDelay'}


def test_every_daemon_paced_by_the_model_is_exempt():
  for path, service in PUBLISHERS.items():
    poll = re.search(r"poll='(\w+)'", (ROOT / path).read_text())
    assert poll is not None and poll.group(1) in ('modelV2', 'cameraOdometry', 'livePose'), path
    assert service in MODEL_DERIVED_SERVICES, service


def test_warnings_follow_live_alcc_not_the_alcc_setting():
  from openpilot.selfdrive.selfdrived.events import ET, Events
  from openpilot.selfdrive.selfdrived.state import StateMachine

  sm = StateMachine(True)
  sm.update(Events(), alcc_active=False)
  assert ET.WARNING not in sm.current_alert_types
  sm.update(Events(), alcc_active=True)
  assert ET.WARNING in sm.current_alert_types

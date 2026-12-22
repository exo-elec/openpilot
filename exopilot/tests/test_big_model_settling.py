"""selfdrived's warnings follow what ALCC does, not its setting."""


def test_warnings_follow_live_alcc_not_the_alcc_setting():
  from openpilot.selfdrive.selfdrived.events import ET, Events
  from openpilot.selfdrive.selfdrived.state import StateMachine

  sm = StateMachine(True)
  sm.update(Events(), alcc_active=False)
  assert ET.WARNING not in sm.current_alert_types
  sm.update(Events(), alcc_active=True)
  assert ET.WARNING in sm.current_alert_types

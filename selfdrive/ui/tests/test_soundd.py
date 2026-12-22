from cereal import car
from cereal import messaging
from cereal.messaging import SubMaster, PubMaster
from openpilot.selfdrive.ui.soundd import SELFDRIVE_STATE_TIMEOUT, check_selfdrive_timeout_alert

import time

AudibleAlert = car.CarControl.HUDControl.AudibleAlert


class TestSoundd:
  def test_check_selfdrive_timeout_alert(self):
    sm = SubMaster(['selfdriveState'])
    pm = PubMaster(['selfdriveState'])

    for _ in range(100):
      cs = messaging.new_message('selfdriveState')
      cs.selfdriveState.enabled = True

      pm.send("selfdriveState", cs)

      time.sleep(0.01)

      sm.update(0)

      assert not check_selfdrive_timeout_alert(sm)

    for _ in range(SELFDRIVE_STATE_TIMEOUT * 110):
      sm.update(0)
      time.sleep(0.01)

    assert check_selfdrive_timeout_alert(sm)

  def test_quiet_mode_never_mutes_involuntary_disengage(self):
    from openpilot.selfdrive.ui.soundd import Soundd

    s = Soundd()
    s.audible_mode = 1  # Quiet mode
    s.settings_updated = time.monotonic() + 100.0

    # Voluntary engage and userDisable disengage are muted in Quiet mode
    s.update_alert(AudibleAlert.engage, "buttonEnable/enable")
    assert s.current_alert == AudibleAlert.none
    s.update_alert(AudibleAlert.disengage, "buttonCancel/userDisable")
    assert s.current_alert == AudibleAlert.none

    # Involuntary disengagements and unknown/empty alert_type MUST remain audible
    for alert_type in ("speedTooLow/immediateDisable", "pcmDisable/immediateDisable", "wrongCarMode/userDisable_other", ""):
      s.current_alert = AudibleAlert.none
      s.update_alert(AudibleAlert.disengage, alert_type)
      assert s.current_alert == AudibleAlert.disengage, f"Quiet mode wrongly muted {alert_type!r}"

    # Safety warnings always remain audible
    s.current_alert = AudibleAlert.none
    s.update_alert(AudibleAlert.warningImmediate, "fcw/immediateDisable")
    assert s.current_alert == AudibleAlert.warningImmediate

  # TODO: add test with micd for checking that soundd actually outputs sounds


"""stereoObjects: an empty list may only claim an empty road while its sources deliver."""
import numpy as np
import pytest

from cereal import messaging
from exopilot.selfdrive.gridd import occupancy
from openpilot.common.params import Params


@pytest.fixture
def gridd(monkeypatch):
  monkeypatch.setattr(occupancy, 'set_daemon_affinity', lambda name: None)
  Params().put_bool('GridEnabled', True)
  return occupancy.GridD()


def published(gridd, t, *sources, valid=True):
  """Deliver these messages at time t, publish an empty object list; returns the stereoObjects message."""
  msgs = [messaging.new_message(s, valid=valid).as_reader() for s in sources]
  gridd.sm.update_msgs(t, msgs)
  sent = {}
  gridd.pm = type('PM', (), {'send': lambda self, name, msg: sent.__setitem__(name, msg)})()
  gridd._publish(1, None, False, np.full((occupancy.BEV_GRID.rows, occupancy.BEV_GRID.cols), 50, np.uint16), [])
  return sent['stereoObjects']


def test_no_source_is_not_an_empty_road(gridd):
  assert not published(gridd, 100.0).valid
  assert published(gridd, 101.0, 'modelV2').valid                         # no monod on this device: the model alone
  assert published(gridd, 101.2).valid                                    # between two messages
  assert not published(gridd, 103.0).valid                                # everything stopped


def test_a_monod_that_stopped_or_faulted_is_not_an_empty_road(gridd):
  assert published(gridd, 100.0, 'modelV2', 'monoDetections').valid
  assert not published(gridd, 102.0, 'modelV2').valid
  assert published(gridd, 102.1, 'modelV2', 'monoDetections').valid
  assert not published(gridd, 102.2, 'monoDetections', valid=False).valid

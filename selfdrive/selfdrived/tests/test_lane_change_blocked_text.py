import ast
import textwrap
from types import SimpleNamespace as NS
from pathlib import Path


def _load():
  """lane_change_blocked_text is pure; load just that function so the test needs no capnp/cereal."""
  src = Path(__file__).parents[1].joinpath('events.py').read_text()
  node = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == 'lane_change_blocked_text')
  ns: dict = {}
  exec(textwrap.dedent(ast.get_source_segment(src, node)), ns)
  return ns['lane_change_blocked_text']


def bsa(**kw):
  base = dict(leftDetected=False, rightDetected=False, leftAlertLevel=0, rightAlertLevel=0,
              lcaRadarUnknownLeft=False, lcaRadarUnknownRight=False)
  base.update(kw)
  return NS(**base)


def test_unknown_radar_names_the_radar():
  f = _load()
  assert f(True, bsa(lcaRadarUnknownLeft=True)) == "Side Radar Not Reporting"
  assert f(False, bsa(lcaRadarUnknownRight=True)) == "Side Radar Not Reporting"


def test_other_side_unknown_does_not_change_text():
  assert _load()(True, bsa(lcaRadarUnknownRight=True)) == "Car Detected in Blindspot"


def test_a_seen_car_wins_over_unknown():
  f = _load()
  assert f(True, bsa(lcaRadarUnknownLeft=True, leftDetected=True)) == "Car Detected in Blindspot"
  assert f(False, bsa(lcaRadarUnknownRight=True, rightAlertLevel=1)) == "Car Detected in Blindspot"


def test_native_car_blindspot_wins_over_unknown_radar():
  f = _load()
  assert f(True, bsa(lcaRadarUnknownLeft=True), car_blindspot=True) == "Car Detected in Blindspot"
  assert f(False, bsa(lcaRadarUnknownRight=True), car_blindspot=True) == "Car Detected in Blindspot"


def test_no_message_keeps_legacy_text():
  assert _load()(True, None) == "Car Detected in Blindspot"

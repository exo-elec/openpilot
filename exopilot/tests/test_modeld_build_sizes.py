"""selfdrive/modeld/SConscript must load in a fresh clone (no compiled modules) and use the runtime frame sizes."""
import ast
from pathlib import Path

from openpilot.common.transformations.camera import _ar_ox_fisheye, _os_fisheye
from openpilot.common.transformations.model import MEDMODEL_INPUT_SIZE

TREE = ast.parse((Path(__file__).resolve().parents[2] / "selfdrive/modeld/SConscript").read_text())


def _constant(name):
  return next(ast.literal_eval(n.value) for n in TREE.body if isinstance(n, ast.Assign) and n.targets[0].id == name)


def test_sizes_match_the_runtime():
  assert _constant("camera_configs") == [(c.width, c.height) for c in (_ar_ox_fisheye, _os_fisheye)]
  assert _constant("MEDMODEL_INPUT_SIZE") == MEDMODEL_INPUT_SIZE


def test_sconscript_does_not_import_compiled_modules():
  modules = [n.module for n in ast.walk(TREE) if isinstance(n, ast.ImportFrom)]
  assert not [m for m in modules if m.startswith("openpilot.common.transformations")]

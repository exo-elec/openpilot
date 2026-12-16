#!/usr/bin/env python3
"""EOP UI entry point (ExoPilot 01M).

Replaces the C++ `ui` process. Run it directly to work on it:

    PYTHONPATH=. python3 -m openpilot.selfdrive.ui.main --demo

`--demo` drives the view from a scripted state source instead of msgq, so the
UI can be worked on without a running backend or a built capnp.
"""

from __future__ import annotations

import argparse
import sys

from openpilot.selfdrive.ui.components.controls import ParamStore
from openpilot.selfdrive.ui.components.theme import SCREEN_H, SCREEN_W
from openpilot.selfdrive.ui.qt import QApplication, QtGui, QTranslator, run_app
from openpilot.selfdrive.ui.state import UIState
from openpilot.selfdrive.ui.views.window import MainWindow

# window.cc exits with this to ask the launcher to start it again, which is
# how a language change takes effect -- Qt cannot retranslate a live widget
# tree.
RESTART_EXIT_CODE = 18

# Compiled translations live next to their .ts sources. The C++ UI embedded
# them in a Qt resource (`:/main_th`); there is no resource system here, so
# they are read from disk.
TRANSLATIONS_DIR = "selfdrive/ui/translations"

FONTS = (
  "Inter-Black", "Inter-Bold", "Inter-ExtraBold", "Inter-ExtraLight",
  "Inter-Medium", "Inter-Regular", "Inter-SemiBold", "Inter-Thin",
  "JetBrainsMono-Medium",
)


def load_fonts() -> int:
  """Register the bundled Inter faces. Returns how many loaded.

  Qt silently falls back to the default sans for a missing family, which is
  what happens on a dev PC without the assets -- the UI is laid out with
  pixel sizes, so it stays usable, just not typographically right.
  """
  from pathlib import Path
  root = Path(__file__).resolve().parents[2] / "selfdrive" / "assets" / "fonts"
  loaded = 0
  for name in FONTS:
    path = root / f"{name}.ttf"
    if path.exists() and QtGui.QFontDatabase.addApplicationFont(str(path)) >= 0:
      loaded += 1
  return loaded


def load_translation(app, store) -> str:
  """Install the QTranslator for the configured language.

  Returns the translation file stem that was loaded, or "" for English --
  which needs no catalogue, because it is the source language.

  The translator must be installed **before** any widget is constructed:
  Qt resolves tr() at the moment a string is used, and a widget built first
  keeps the untranslated text it was given.
  """
  if store is None:
    return ""
  stem = store.get_text("LanguageSetting")
  if not stem or stem == "main_en":
    return ""

  from pathlib import Path
  qm = Path(__file__).resolve().parents[2] / TRANSLATIONS_DIR / f"{stem}.qm"
  translator = QTranslator(app)
  if not qm.exists() or not translator.load(str(qm)):
    # A missing or unreadable catalogue must not stop the UI coming up --
    # English is always a usable fallback. Kept on the app so it is not
    # garbage-collected out from under Qt.
    print(f"ui: could not load translation {qm}", file=sys.stderr)
    return ""
  app.installTranslator(translator)
  app._translator = translator
  return stem


def _demo_snapshots():
  """A short scripted drive, so every layer can be seen without a car."""
  from openpilot.selfdrive.ui.components.blind_spot import (
    CAUTION,
    CLEAR,
    WARNING,
    BlindSpotSeverity,
  )
  from openpilot.selfdrive.ui.state import NavManeuver, Snapshot, UIStatus

  base = dict(started=True, is_metric=True, cruise_available=True,
              cruise_set=True, set_speed=100.0, speed_limit_ms=25.0,
              nav=NavManeuver(valid=True, maneuver_type="turn", modifier="left",
                              primary_text="Sukhumvit Road", distance_m=420.0))
  script = [
    Snapshot(status=UIStatus.DISENGAGED, v_ego=0.0, **base),
    Snapshot(status=UIStatus.ENGAGED, v_ego=18.0, **base),
    Snapshot(status=UIStatus.ENGAGED, v_ego=25.0, left_blinker=True,
             blind_spot=BlindSpotSeverity(left=WARNING), **base),
    Snapshot(status=UIStatus.OVERRIDE, v_ego=22.0,
             blind_spot=BlindSpotSeverity(right=CAUTION), **base),
    Snapshot(status=UIStatus.ENGAGED, v_ego=27.0,
             blind_spot=BlindSpotSeverity(CLEAR, CLEAR),
             alert_text1="Take Control", alert_text2="Turn exceeds limit",
             alert_severity="warning", alert_size="mid", **base),
  ]
  i = 0
  while True:
    yield script[i % len(script)]
    i += 1


def main(argv: list[str] | None = None, *, onroad_factory=None) -> int:
  ap = argparse.ArgumentParser(description="ExoPilot 01M UI")
  ap.add_argument("--demo", action="store_true",
                  help="drive the view from a scripted source, no msgq needed")
  args = ap.parse_args(argv)

  app = QApplication(sys.argv[:1])
  load_fonts()

  store = ParamStore() if not args.demo else ParamStore(_DemoParams())
  # Before MainWindow: Qt resolves tr() when a string is used, so a widget
  # built before the translator is installed keeps its English text.
  load_translation(app, store)
  # Matches window.cc: no focus rectangle, and Inter everywhere QSS reaches.
  from openpilot.selfdrive.ui.styles.style_manager import StyleManager, Theme, Component
  StyleManager(Theme.LIGHT).apply(app, Component.ONROAD, Component.OFFROAD)

  window_options = {"onroad_factory": onroad_factory} if onroad_factory is not None else {}
  window = MainWindow(store, live_camera=not args.demo, **window_options)
  window.setWindowTitle("ExoPilot 02M" if SCREEN_W == 1600 else "ExoPilot 01M")
  # Fixed, not resize(): every coordinate in the onroad view is absolute
  # against SCREEN_W x SCREEN_H, so a window the WM can reshape draws wrong
  # rather than adapting. Matches what the C++ UI does on dev/EOP10.
  window.setFixedSize(SCREEN_W, SCREEN_H)
  window.show()

  if args.demo:
    from openpilot.selfdrive.ui.qt import QTimer
    source = _demo_snapshots()

    def tick():
      snap = next(source)
      window.set_started(snap.started)
      window.set_snapshot(snap)

    timer = QTimer(window)
    timer.setInterval(2000)
    timer.timeout.connect(tick)
    timer.start()
    tick()
  else:
    state = UIState(parent=window)
    state.updated.connect(window.set_snapshot)
    state.updated.connect(lambda snap: _on_frame(window, state, snap))
    state.offroad_transition.connect(lambda offroad: window.set_started(not offroad))
    state.start()

  return run_app(app)


def _on_frame(window: MainWindow, state: UIState, snap) -> None:
  """Per-frame work that needs more than the Snapshot.

  The model geometry is a few thousand floats and only the driving view reads
  it, so it is fetched here rather than carried in every Snapshot -- and only
  while onroad.
  """
  if not snap.started:
    return
  onroad = window.home.onroad
  onroad.poll_camera()
  width, height = onroad.camera_size()
  onroad.set_model_frame(state.read_model_frame(width, height), snap)


class _DemoParams:
  """In-memory stand-in so --demo needs no Params and writes nothing."""

  def __init__(self):
    self.d = {"HasAcceptedTerms": "2", "CompletedTrainingVersion": "1"}

  def get(self, key):
    return self.d.get(key, "")

  def put(self, key, value):
    self.d[key] = value

  def get_bool(self, key):
    return bool(self.d.get(key, False))

  def put_bool(self, key, value):
    self.d[key] = value

  def remove(self, key):
    self.d.pop(key, None)


if __name__ == "__main__":
  raise SystemExit(main())

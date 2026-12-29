---
name: qt5-cpp-review
description: >-
  Use before merging forward any change under selfdrive/ui/.
  Review and audit Qt 5.15 C++ Widgets, QPainter, QOpenGLWidget, and QSS code
  under selfdrive/ui/. Runs deterministic linting (Qt5 C++ + QSS + automotive
  HMI rules) followed by focused manual inspection across ownership, 20 Hz RT
  safety, QPainter/GL discipline, and migration lineage. Read-only — never
  modifies files.
license: MIT AND BSD-3-Clause
compatibility: >-
  Claude Code, Antigravity, Codex CLI, GitHub Copilot, Cursor, and Gemini CLI.
metadata:
  qt-version: "5.15"
  category: "review"
  adapted-from: "TheQtCompanyRnD/agent-skills & liueggy/qt5-skills (BSD-3-Clause)"
---

# Qt5 C++ & QSS UI Review

Structured, read-only review workflow for openpilot / ExoPilot C++ Qt 5.15 UI
code. Combines a deterministic Python linter with targeted manual checks.

Run before committing any non-trivial change under `selfdrive/ui/` or
`selfdrive/assets/qss/`, and pair with `/scrutinize`.

---

## Execution Order (never skip Phase 1)

### Phase 1 — Deterministic Lint

Run the zero-dependency linter on changed or target `.cc`, `.h`, and `.qss` files:

```bash
python3 .claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py selfdrive/ui/qt/ selfdrive/assets/qss/
```

For a single commit or working tree diff:

```bash
python3 .claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py $(git diff --name-only HEAD -- selfdrive/ui/ selfdrive/assets/qss/)
```

Rule groups checked mechanically:
- **QSS** — Invalid web CSS (`display: flex`, `gap`, `box-shadow`, `transform`, `@keyframes`, `animation`, `transition`, `position: absolute`, `@import`, `line-height` on `QLabel`), global `QWidget { background-color:` painting over transparent labels.
- **HMI** — Hover `setStyleSheet()` on embedded touchscreens, fake full-width-space (`\u3000`) indentation, non-click-through overlays (`OverlayCameraWidget` missing `WA_TransparentForMouseEvents`), hardcoded numeric `openSettings(<int>, ...)` panel indices, Mali-breaking `setSamples(16)`, `QGraphicsDropShadowEffect`/`QGraphicsBlurEffect` in UI widgets.
- **RT** — Synchronous `Params().get*()` inside `updateState()` or `paintEvent()` (20 Hz I/O stall), unsafe bare `std::stoi`/`std::stod` on persisted params.
- **QT5** — `Q_ASSERT` with mutating side effects, `Qt::DirectConnection` risk on cross-thread connects, deprecated Qt5 idioms, missing `p.save()`/`p.restore()` pairing hints.

Treat linter errors as authoritative; do not dismiss them without verifying the
actual code path.

### Phase 2 — Deep Manual Analysis (5 domains)

Read `references/qt5-review-checklist.md` and trace the actual call paths across:

1. **Ownership & Lifecycle** — QObject parent-child trees, `QTimer`/`QDialog` cleanup (`deleteLater`), `ParamWatcher` teardown, no dangling pointers across offroad/onroad transitions.
2. **Thread & 20 Hz Loop Safety** — No blocking filesystem/network calls on the UI thread, no unguarded cross-thread widget mutation, bounded repaint frequency.
3. **QPainter & OpenGL ES Discipline** — Balanced `save()`/`restore()`, pre-cached pixmaps, `WA_OpaquePaintEvent`, `setSamples(4)`, zero overlapping HUD rectangles across target screen sizes (`1024x600`, `1600x600`, `2160x1080`).
4. **Automotive HMI & Accessibility** — Glanceable hierarchy, `>= 52 px` touch targets, 3-cue safety warnings (colour + shape + text), single accent colour discipline, i18n 30–40% expansion safety, confirmation before destructive/actuator actions.
5. **Lineage & Repo Invariants** — Change belongs to the target branch step (`EDP10`/`NGP10`/`EOP10`/`01M`/`02M`), `SettingsWindow` lookup by name preserved, `ui_snapshot` selectors preserved, `test_boundaries.py` clean.

### Phase 3 — Report

Deduplicate Phase 1 + Phase 2 findings and order by severity:
- **Blocker / Critical** — Safety/HMI hazard, crash, HUD overlap, click-swallowing overlay, build break, or lineage violation.
- **Major / Warning** — Invalid QSS, 20 Hz blocking I/O, hover repaint churn, competing accents, or clipping risk.
- **Minor / Nit** — Cleanup, token adoption, or minor spacing drift.

Every finding must cite `file:line`, explain the concrete runtime consequence,
and specify the minimal fix. Close with a clear verdict (`ship` / `fix-then-ship` / `rework`).

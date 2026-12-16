# Qt 5.15 C++ & Automotive UI Review Checklist

Adapted from Qt Company `qt-cpp-review` (BSD-3-Clause) and `UI_QT_AUDIT.md`,
focused strictly on Qt 5.15 Widgets/QPainter/QOpenGLWidget for openpilot and
ExoPilot.

## 1. Ownership & Lifecycle
- Every heap-allocated `QWidget`, `QTimer`, `ParamWatcher`, and `QLayout` has a parent `QObject` or `std::unique_ptr`.
- Modal dialogs created on the heap (`new SomeDialog(this)`) call `deleteLater()` after `exec()`, or live on the stack.
- `QNetworkReply` handlers call `reply->deleteLater()` on every exit path.
- `Q_ASSERT(...)` never wraps an expression with side effects (compiled out under `QT_NO_DEBUG`).
- `Q_ASSERT(ptr)` is never the sole null guard before dereferencing `ptr`.
- Signals connected with lambdas capturing `[this]` or raw widget pointers pass a context `QObject *receiver` (`connect(sender, &S::sig, this, [...] {})`) so the slot disconnects automatically on destruction.

## 2. Threading & 20 Hz Real-Time Safety
- Never call `Params().get*()` or `util::read_file()` inside `updateState()`, `paintEvent()`, or a 20 Hz slot. Use `ParamWatcher` or a slow timer (`>= 2000 ms`, active only while `isVisible()`).
- Never mutate `QWidget` state from a background `std::thread` or `QtConcurrent::run`; marshal back via queued signals or `QMetaObject::invokeMethod(..., Qt::QueuedConnection)`.
- Avoid explicit `Qt::DirectConnection` across thread boundaries.
- Never parse `Params` strings with bare `std::stoi`/`std::stof`/`std::stod` without catching exceptions or guarding empty strings.

## 3. QPainter, QOpenGLWidget & QSS Correctness
- Every `QPainter` state change (`setClipRect`, `translate`, `rotate`, `setOpacity`) is bracketed by `p.save()` / `p.restore()`.
- No `QPixmap::scaled()` inside `paintEvent()`; pre-scale once in constructor or `resizeEvent()`.
- `QSurfaceFormat::setSamples(4)` (not `16`) for Mali-G52/G610 compatibility.
- No web-only CSS in `.qss` or `setStyleSheet(...)` (`display: flex`, `gap`, `box-shadow`, `transform`, `@keyframes`, `animation`, `transition`, `position: absolute`, `@import`, `line-height` on `QLabel`).
- No global `QWidget { background-color: ... }` stylesheet that paints opaque boxes behind transparent labels.
- No `QGraphicsDropShadowEffect` or `QGraphicsBlurEffect` in onroad widgets.
- No `enterEvent`/`leaveEvent` calling `setStyleSheet()` on embedded touchscreens.

## 4. Automotive HMI & Layout Safety
- All non-interactive onroad overlays (`OverlayCameraWidget`, `OnroadAlerts`, pairing PIN, chrome bars) set `Qt::WA_TransparentForMouseEvents`.
- HUD regions (`SetSpeed`, `SpeedLimit`, `CurrentSpeed`, `NavInstruction`, `DriverStatus`, `BlindSpotOverlay`) have zero bounding-box overlap at `1024x600`, `1600x600`, and `2160x1080`.
- Speed-limit circles size font dynamically so 3-digit limits (`100`, `120`) stay inside the inner ring with margin.
- Touch targets meet `>= 52 px` (offroad `1024x600`/`1600x600`), `>= 56 px` (onroad), `>= 90 px` (`2160x1080`).
- Translatable buttons have no tight `setFixedWidth()` that clips 30–40% longer translations.
- Destructive actions (`Reset Calibration`, `Power Off`, `Reboot`) confirm with `ConfirmationDialog` and re-check `!uiState()->engaged()`.

## 5. Repo & Lineage Invariants
- `SettingsWindow::setCurrentPanel()` resolves panels by name, never raw index.
- `ui_snapshot` panel names (`Device`, `WiFi`, `Bluetooth`, `Driving`, `Safety`, `Display`, hidden `Advanced`) remain discoverable.
- Zero product prefixes in tracked code files (`exopilot/tests/test_boundaries.py`).
- `selfdrive/ui/qt/qt_window.h` matches `common/build_profile.py`'s `DISPLAY_SIZE`.

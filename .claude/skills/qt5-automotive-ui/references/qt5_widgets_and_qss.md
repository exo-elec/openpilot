# Qt 5.15 C++ Widgets, QPainter & QSS Rules

Concrete implementation guardrails for openpilot / ExoPilot C++ Qt 5.15 UI.

---

## 1. Valid Qt 5.15 QSS vs Banned Web CSS

Qt Style Sheets implement a small subset of CSS2. Web CSS properties are
**silently ignored** (or break parsing of surrounding rules) and caused dead
styling in legacy PyQt5 Nagasware sheets.

### Allowed Qt 5.15 QSS Properties
- Box & layout: `background-color`, `color`, `border`, `border-top/right/bottom/left`, `border-radius`, `padding`, `margin`, `min-width`, `max-width`, `min-height`, `max-height`, `spacing`
- Typography: `font-family`, `font-size`, `font-weight` (`normal`/`bold`/`400`–`700`), `text-align` (on `QPushButton` only; use `setAlignment()` on `QLabel`)
- Pseudo-states: `:pressed`, `:checked`, `:disabled`, `:enabled`, `:focus`, `:selected`
- Sub-controls: `::indicator`, `::drop-down`, `::down-arrow`, `::up-button`, `::down-button`, `::handle`, `::chunk`, `::tab`, `::pane`
- Dynamic property selectors: `QLabel[type="title"]`, `QPushButton[active="true"]` (re-polish with `style()->unpolish(w); style()->polish(w);` when changing properties dynamically!)

### Banned in `.qss` and `setStyleSheet(...)`
| Forbidden CSS | Why it fails in Qt 5.15 | Qt5 C++ replacement |
|---|---|---|
| `display: flex`, `grid`, `gap`, `justify-content`, `align-items` | Not supported by QSS | `QHBoxLayout`, `QVBoxLayout`, `QGridLayout`, `setSpacing()`, `addStretch()` |
| `position: absolute`, `top/left/right/bottom` | Not supported by QSS | `QStackedLayout(StackAll)` + `setGeometry()` in `resizeEvent()` |
| `box-shadow` | Not supported by QSS | Tonal `SURFACE_RAISED` fill + `1px solid OUTLINE` border (avoid `QGraphicsDropShadowEffect` on embedded GPUs) |
| `@keyframes`, `animation:`, `transition:`, `transform:` | Not supported by QSS | `QPropertyAnimation` (offroad only, `<= 300 ms`) or `QPainter` frame-driven state |
| `@import url(...)` | Ignored by Qt's QSS parser | Explicit sheet composition in `theme::styleSheet({...})` |
| `box-sizing: border-box` | Not supported by QSS | Explicit `contentsMargins` + `padding` |
| `line-height` on `QLabel` | Ignored by Qt5 QSS | `setContentsMargins`, rich HTML `<p style="line-height:...">` if needed, or layout spacing |
| `letter-spacing` in QSS | Ignored by Qt5 QSS on many styles | `QFont::setLetterSpacing(QFont::AbsoluteSpacing, 2.0)` in C++ |
| `:hover` as required feedback | No cursor on automotive touchscreens | Style `:pressed` and `:checked` explicitly; remove `enterEvent`/`leaveEvent` `setStyleSheet` overrides |

---

## 2. QPainter vs QSS Boundary Rule

1. **Never apply a global `QWidget { background-color: ... }` stylesheet.**
   Openpilot's `OffroadHome`, `Sidebar`, `HudRenderer`, and `OnroadAlerts` draw
   custom painted canvases with transparent child `QLabel`s on top. A global
   `QWidget` background paints an opaque rectangle behind every label.
2. **Scope QSS by class/objectName:**
   - Top-level containers: `SettingsWindow { background-color: #0d1113; }`
   - Controls: `theme::controlStyle(theme::Control::...)` applied to the button/spinbox itself.
3. **Painted widgets read `theme::` directly in C++:**
   - Always `p.save()` / `p.restore()` around custom `QPainter` helpers.
   - Enable `QPainter::Antialiasing` and `QPainter::TextAntialiasing` for curved HUD elements.
   - Pre-load and pre-scale `QPixmap` assets in constructors — never call `QPixmap::scaled()` inside `paintEvent()`.

---

## 3. Onroad Real-Time & Safety Invariants (20 Hz Loop)

1. **Click-through overlays:** Every purely visual overlay stacked above the
   camera (`OnroadAlerts`, `OverlayCameraWidget`, pairing PIN `QLabel`, border
   alert bands, chrome status bars) MUST set:
   ```cpp
   widget->setAttribute(Qt::WA_TransparentForMouseEvents, true);
   ```
   Otherwise it silently eats taps meant for `PersonalityButton`, `BEVWidget`, or sidebar toggle.
2. **Zero blocking `Params` reads in `updateState()` / `paintEvent()`:**
   `Params().get()` hits the filesystem. At `UI_FREQ = 20 Hz`, unthrottled reads
   cause frame jank. Watch keys with `ParamWatcher` and cache values in member variables.
3. **No overlapping HUD bounding boxes:**
   - Compute HUD coordinates relative to `surface_rect` (`width()`, `height()`, `center()`).
   - Anchor top-left cluster cleanly:
     - `SetSpeed` box at top-left (`y = 25`),
     - `SpeedLimit` sign immediately right of `SetSpeed` (`radius >= 34`, dynamic font `32 px` for 2 digits / `26 px` for 3 digits so `100`/`120` never clip!),
     - `NavInstruction` turn-by-turn pill strictly below `SetSpeed` (`y = is_cruise_available ? 170 : 25`) — NEVER at `(20, 20)` on top of `SetSpeed`!
4. **OpenGL ES on Mali-G52 / Mali-G610 / Adreno:**
   - `QSurfaceFormat::setSamples(4)` (Mali rejects `16` and drops to `0`).
   - Use `Qt::WA_OpaquePaintEvent` on widgets that fill their full `rect()`.
   - Never use `QGraphicsBlurEffect` or `QGraphicsDropShadowEffect` inside `OnroadWindow`.

---

## 4. Settings & i18n Ergonomics

1. **Resolve settings panels by name, never raw integer index:**
   Panel lists change across branches (`Bluetooth`, `Safety`, `Display`, hidden
   `Advanced`). Route `openSettings(int, QString)` by panel/param name.
2. **Never fix button widths for translatable labels:**
   Use `padding: 0 24px` + `min-width` so German, Thai, Japanese, and Arabic
   strings (30–40% wider than English) expand cleanly without truncation.
3. **Never fake visual indentation with whitespace characters:**
   Do not prepend `QString::fromUtf8("　")` (full-width space) to labels; use
   real layout margins or `settingsSection()` headers.
4. **Confirm every destructive / power / calibration-reset action:**
   Use `ConfirmationDialog::confirm(...)` and re-check `!uiState()->engaged()`
   after the dialog returns in case the vehicle engaged while the dialog was open.
5. **Safe parsing of persisted params:**
   Never call bare `std::stod` / `std::stoi` on param strings without catching
   exceptions or guarding empty strings.

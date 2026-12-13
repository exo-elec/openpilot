#pragma once

// One place for the UI's look (light theme only, colours from palette.h): geometry, painter colours and the QSS layers.
//
// Mirrors the PyQt5 design (selfdrive/ui/components/theme.py and
// selfdrive/assets/qss/*.qss) so the two can be compared line by line until
// the PyQt5 path is removed (docs/eop/REFACTOR_CLEANUP_TASKS.md, step 4.1).
// Painter values live here because most of the UI is drawn with QPainter,
// which QSS does not reach; widget styling lives in the QSS sheets.

#include <initializer_list>

#include <QColor>
#include <QFont>
#include <QString>

#include "selfdrive/ui/qt/palette.h"

namespace theme {

// ---- geometry (ui.h, sidebar.cc, settings.cc, alerts.cc) -------------------
constexpr int BORDER_SIZE = 30;        // status-coloured frame around the camera
constexpr int HEADER_HEIGHT = 250;     // gradient the HUD text sits in
constexpr int SIDEBAR_W = 260;
constexpr int SETTINGS_NAV_W = 210;
constexpr int TOP_NAV_H = 68;          // horizontal settings tab bar on wide panels (02M)
constexpr int WIDE_MIN_W = 1280;       // threshold for wide Nagasware layout adaptations
constexpr int ALERT_SMALL_H = 150;
constexpr int ALERT_MID_H = 235;
constexpr int TOUCH_MIN_H = 56;        // touch target on a panel used while driving

inline bool isWide(int width) { return width >= WIDE_MIN_W; }

// ---- status colours, indexed by UIStatus (ui.h) ----------------------------
inline const QColor STATUS_DISENGAGED{0x17, 0x33, 0x49, 0xc8};
inline const QColor STATUS_OVERRIDE{0x91, 0x9b, 0x95, 0xf1};
inline const QColor STATUS_ENGAGED{0x17, 0x86, 0x44, 0xf1};
inline const QColor STATUS_ALCC{0x22, 0xa0, 0xdc, 0xf1};

// ---- alert colours, by AlertStatus (alerts.h) ------------------------------
inline const QColor ALERT_NORMAL{0x15, 0x15, 0x15, 0xf1};
inline const QColor ALERT_WARNING{0xda, 0x6f, 0x25, 0xf1};
inline const QColor ALERT_CRITICAL{0xc9, 0x22, 0x31, 0xf1};

// ---- palette ----------------------------------------------------------------
// The one light theme (palette.h, same values as NavPilot). Only the colours that
// sit on camera video, not on a panel, are defined here.
const QColor WHITE{0xff, 0xff, 0xff};
const QColor BLACK{0x00, 0x00, 0x00};

// Side/rear camera overlay border; replaced by the blind-spot colour when that
// side is occupied.
inline const QColor OVERLAY_BORDER{0, 200, 255, 220};
constexpr int OVERLAY_BORDER_PX = 3;
constexpr int OVERLAY_BLIND_SPOT_PX = 12;

// ---- fonts -----------------------------------------------------------------
inline QFont inter(int pixel_size, QFont::Weight weight = QFont::Normal) {
  QFont f("Inter");
  f.setPixelSize(pixel_size);
  f.setWeight(weight);
  return f;
}

// ---- settings controls -----------------------------------------------------
// The five control styles every settings page uses (step 4.4): one primary,
// one secondary and one danger action button, one segmented choice and one
// value stepper. Sizes follow the text (padding, no fixed width) so a longer
// label or translation is never clipped.
constexpr int CONTROL_H = 52;
constexpr int CONTROL_RADIUS = 12;
constexpr int CONTROL_FONT_PX = 24;

const QColor CONTROL_BG = SURFACE_ELEVATED;
const QColor CONTROL_BG_PRESSED = SURFACE_PRESSED;
const QColor CONTROL_TEXT = TEXT_PRIMARY;
const QColor TOGGLE_ON = PRIMARY;
const QColor TOGGLE_ON_DISABLED = PRIMARY_DISABLED;
const QColor TOGGLE_OFF = TEXT_MUTED;
const QColor TOGGLE_KNOB = SURFACE;
const QColor TOGGLE_KNOB_DISABLED = BORDER;

enum class Control {
  PRIMARY,    // the one action a page is for (Connect, Install)
  SECONDARY,  // every other action (Review, Change, Reboot, Forget, Advanced)
  DANGER,     // cannot be undone or turns the device off (Power Off, Uninstall)
  SEGMENTED,  // one of a few exclusive choices (checkable QPushButtons)
  VALUE,      // QSpinBox / QDoubleSpinBox
};

// QSS for one control. PRIMARY..SEGMENTED style QPushButton, VALUE styles
// QAbstractSpinBox; set it on the control itself.
QString controlStyle(Control kind);

// ---- QSS layers ------------------------------------------------------------
// base, then the theme, then the per-view sheets, read from the :/qss/ resource.
// Applied per screen as it is ported (Phase 4), not app-wide: the theme's
// QWidget background rule paints every QLabel, and the not-yet-ported C++
// screens draw labels over painted panels expecting them transparent.
enum class Component { ONROAD, OFFROAD };

QString styleSheet(std::initializer_list<Component> components = {});

}  // namespace theme

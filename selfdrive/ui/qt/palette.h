#pragma once

// Single light theme shared with NavPilot (src/lib/src/theme/cockpit_colors.dart,
// CockpitColors.light). Both apps are one ecosystem, so these values are copied,
// not reinterpreted: change them in both repos or in neither.
//
// This file is colour and style only. Geometry (sizes, radii, font px) differs per
// display (comma 3 at 2160x1080, EOP10/01M at 1024x600, 02M at 1600x600) and is
// passed in by the caller, so this exact file is identical on every branch and
// flows NGP10 -> EOP10 -> 01M -> 02M without conflicts.
//
// There is no dark theme. Night is handled by dimming the backlight
// (Device::updateBrightness), never by recolouring. Onroad HUD overlays that sit on
// camera video keep their own scrims and are outside this file.
//
// Never write raw hex in a panel; add a token here. Branches with a richer
// theme.h (01M, 02M) include this file and alias their own names to these tokens.

#include <QColor>
#include <QString>

namespace theme {

// surfaces
const QColor CANVAS(0xF5, 0xF2, 0xFA);            // window background
const QColor BACKGROUND(0xFB, 0xF9, 0xFE);        // sidebar / bars
const QColor SURFACE(0xFF, 0xFF, 0xFF);           // panels, cards
const QColor SURFACE_ELEVATED(0xF0, 0xEC, 0xFA);  // controls on a panel
const QColor SURFACE_PRESSED(0xE2, 0xDC, 0xF3);   // :pressed feedback
const QColor BORDER(0xDC, 0xD5, 0xEE);

// text (>= 4.5:1 on SURFACE and CANVAS)
const QColor TEXT_PRIMARY(0x23, 0x1E, 0x3D);
const QColor TEXT_SECONDARY(0x4B, 0x46, 0x68);
const QColor TEXT_MUTED(0x6B, 0x66, 0x88);
const QColor TEXT_ON_ACCENT(0xFF, 0xFF, 0xFF);

// the one interactive accent; never used on non-interactive labels
const QColor PRIMARY(0x4C, 0x5F, 0xD5);
const QColor PRIMARY_DISABLED(0xB4, 0xBC, 0xEE);

// status (always paired with text or an icon, never colour alone)
const QColor GOOD(0x2F, 0x75, 0x66);
const QColor WARNING(0xC2, 0x6A, 0x0A);
const QColor DANGER(0xD1, 0x2F, 0x57);
const QColor DANGER_PRESSED(0xB8, 0x26, 0x4A);
const QColor NEUTRAL(0x9A, 0x95, 0xB4);           // "off" / unknown metric

inline QString css(const QColor &c) {
  return c.alpha() == 255 ? c.name(QColor::HexRgb) : c.name(QColor::HexArgb);
}

// QPushButton: neutral raised control
inline QString buttonStyle(int radius_px, int font_px, int padding_px = 8) {
  return QString(R"(
    QPushButton {
      padding: 0 %1px;
      border-radius: %2px;
      font-size: %3px;
      font-weight: 500;
      color: %4;
      background-color: %5;
      border: 1px solid %6;
    }
    QPushButton:pressed { background-color: %7; }
    QPushButton:disabled { color: %8; }
  )").arg(padding_px).arg(radius_px).arg(font_px)
     .arg(css(TEXT_PRIMARY), css(SURFACE_ELEVATED), css(BORDER), css(SURFACE_PRESSED), css(TEXT_MUTED));
}

// QPushButton: checkable segment (MultiButtonControl)
inline QString segmentStyle(int radius_px, int font_px, int height_px) {
  return QString(R"(
    QPushButton {
      border-radius: %1px;
      font-size: %2px;
      font-weight: 500;
      height: %3px;
      padding: 0 10px;
      color: %4;
      background-color: %5;
      border: 1px solid %6;
    }
    QPushButton:pressed { background-color: %7; }
    QPushButton:checked:enabled { color: %8; background-color: %9; border: 1px solid %9; }
    QPushButton:checked:disabled { color: %8; background-color: %10; border: 1px solid %10; }
    QPushButton:disabled { color: %11; }
  )").arg(radius_px).arg(font_px).arg(height_px)
     .arg(css(TEXT_PRIMARY), css(SURFACE_ELEVATED), css(BORDER), css(SURFACE_PRESSED))
     .arg(css(TEXT_ON_ACCENT), css(PRIMARY), css(PRIMARY_DISABLED), css(TEXT_MUTED));
}

// QSpinBox / QDoubleSpinBox; cls is the class selector
inline QString spinBoxStyle(const QString &cls, int radius_px, int font_px) {
  return QString(R"(
    %1 {
      background-color: %2;
      border: 1px solid %3;
      border-radius: %4px;
      padding: 5px 15px;
      font-size: %5px;
      color: %6;
    }
  )").arg(cls).arg(css(SURFACE_ELEVATED), css(BORDER)).arg(radius_px).arg(font_px).arg(css(TEXT_PRIMARY));
}

inline QString scrollBarStyle() {
  return QString(R"(
    QScrollBar:vertical { border: none; background: transparent; width: 10px; margin: 0; }
    QScrollBar::handle:vertical { min-height: 0px; border-radius: 5px; background-color: %1; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
  )").arg(css(BORDER));
}

}  // namespace theme

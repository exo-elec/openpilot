#include "selfdrive/ui/qt/theme.h"

#include <QFile>
#include <QRegularExpression>
#include <QStringList>

namespace theme {

namespace {

// Qt's QSS parser ignores @import, so the directives are stripped and the
// layers are composed explicitly (same rule as styles/style_manager.py).
QString readSheet(const QString &name) {
  QFile f(QString(":/qss/%1.qss").arg(name));
  if (!f.open(QIODevice::ReadOnly | QIODevice::Text)) {
    return {};
  }
  static const QRegularExpression import_re(R"(^\s*@import\s+url\([^)]*\);?\s*$)",
                                            QRegularExpression::MultilineOption);
  return QString::fromUtf8(f.readAll()).remove(import_re);
}

const char *componentName(Component c) {
  switch (c) {
    case Component::ONROAD: return "onroad";
    case Component::OFFROAD: return "offroad";
  }
  return "";
}

}  // namespace

QString controlStyle(Control kind) {
  auto rgb = [](const QColor &c) { return c.name(QColor::HexRgb); };
  auto argb = [](const QColor &c) { return c.name(QColor::HexArgb); };
  const QString text_disabled = argb(QColor(CONTROL_TEXT.red(), CONTROL_TEXT.green(), CONTROL_TEXT.blue(), 0x77));
  const QString outline = rgb(BORDER);

  if (kind == Control::VALUE) {
    return QString(R"(
      QAbstractSpinBox {
        min-height: %1px; max-height: %1px; min-width: 150px;
        padding: 0 8px 0 16px;
        border: 1px solid %7; border-radius: %2px;
        font-size: %3px; font-weight: 500;
        color: %4; background-color: %5;
      }
      QAbstractSpinBox:disabled { color: %6; }
      QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width: 40px; }
    )").arg(CONTROL_H).arg(CONTROL_RADIUS).arg(CONTROL_FONT_PX)
       .arg(rgb(CONTROL_TEXT), rgb(CONTROL_BG), text_disabled, outline);
  }

  QColor bg = CONTROL_BG, pressed = CONTROL_BG_PRESSED, fg = CONTROL_TEXT;
  QString border = QString("1px solid %1").arg(outline);
  if (kind == Control::PRIMARY) {
    bg = PRIMARY; pressed = PRIMARY.darker(115); fg = TEXT_ON_ACCENT; border = "none";
  } else if (kind == Control::DANGER) {
    bg = DANGER; pressed = DANGER_PRESSED; fg = TEXT_ON_ACCENT; border = "none";
  }

  QString qss = QString(R"(
    QPushButton {
      min-height: %1px; max-height: %1px;
      padding: 0 24px;
      border: %8; border-radius: %2px;
      font-size: %3px; font-weight: 500;
      color: %4; background-color: %5;
    }
    QPushButton:pressed { background-color: %6; }
    QPushButton:disabled { color: %7; }
  )").arg(CONTROL_H).arg(CONTROL_RADIUS).arg(CONTROL_FONT_PX)
     .arg(rgb(fg), rgb(bg), rgb(pressed), text_disabled, border);

  if (kind == Control::SEGMENTED) {
    // The choices sit on their own line under the title (MultiButtonControl),
    // so they keep the full control size.
    qss += QString(R"(
      QPushButton { padding: 0 16px; }
      QPushButton:checked:enabled { color: %1; background-color: %2; border: 1px solid %2; }
      QPushButton:checked:disabled { color: %1; background-color: %3; border: 1px solid %3; }
    )").arg(rgb(TEXT_ON_ACCENT), rgb(PRIMARY), rgb(PRIMARY_DISABLED));
  }
  return qss;
}

QString styleSheet(std::initializer_list<Component> components) {
  QStringList parts = {readSheet("base"), readSheet("light")};
  for (Component c : components) {
    parts << readSheet(componentName(c));
  }
  parts.removeAll(QString());
  return parts.join('\n');
}

}  // namespace theme

#pragma once

// Glance overlays for the driving screen, after the nagasware reference HMI
// (docs/eop/05_Features/NAGASWARE_UI_REFERENCE.md). Each one only paints; none takes touches, and none
// hides, delays or replaces openpilot's own alerts (OnroadAlerts stays raised above them).
//   SetSpeedPopup   : a 2 s card when the cruise set speed or the speed limit changes (01M).
//   BlinkerArrows   : large left/right arrows that flash with the turn signal (01M).
//   EdgeAlertBorder : a gradient on all four screen edges while an alert needs the driver (02M, wide only).

#include <QColor>
#include <QString>
#include <QWidget>

#include "selfdrive/ui/qt/onroad/glance_logic.h"
#include "selfdrive/ui/ui.h"

class SetSpeedPopup : public QWidget {
  Q_OBJECT

public:
  explicit SetSpeedPopup(QWidget *parent = nullptr);
  void updateState(const UIState &s);
  void setRoadWidth(int w) { road_w_ = w; }
  void reset();

protected:
  void paintEvent(QPaintEvent *event) override;

private:
  void popup(const QString &title, const QColor &title_color, int value, const QString &unit);

  ValueChangeWatch set_speed_, speed_limit_;
  QString title_, unit_;
  QColor title_color_;
  int value_ = 0;
  double shown_until_ = 0;
  int road_w_ = 0;
  bool was_showing_ = false;
};

class BlinkerArrows : public QWidget {
  Q_OBJECT

public:
  explicit BlinkerArrows(QWidget *parent = nullptr);
  void updateState(const UIState &s);
  void setRoadWidth(int w) { road_w_ = w; }

protected:
  void paintEvent(QPaintEvent *event) override;

private:
  bool left_ = false, right_ = false, left_bsd_ = false, right_bsd_ = false;
  int road_w_ = 0;
};

class EdgeAlertBorder : public QWidget {
  Q_OBJECT

public:
  explicit EdgeAlertBorder(QWidget *parent = nullptr);
  void updateState(const UIState &s);

protected:
  void paintEvent(QPaintEvent *event) override;

private:
  // 0 = none, 1 = needs attention (warning, solid amber), 2 = critical (flashing red)
  int level_ = 0;
};

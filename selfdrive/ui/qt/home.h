#pragma once

#include <array>

#include <QButtonGroup>
#include <QFrame>
#include <QHBoxLayout>
#include <QLabel>
#include <QPoint>
#include <QPropertyAnimation>
#include <QPushButton>
#include <QSlider>
#include <QStackedLayout>
#include <QStackedWidget>
#include <QTimer>
#include <QWidget>

#include "common/params.h"
#include "selfdrive/ui/qt/body.h"
#include "selfdrive/ui/qt/onroad/onroad_home.h"
#include "selfdrive/ui/qt/util.h"
#include "selfdrive/ui/qt/widgets/controls.h"
#include "selfdrive/ui/qt/widgets/offroad_alerts.h"
#include "selfdrive/ui/ui.h"

// Android / iPhone style pull-down Quick Controls shade (01M 1024x600 & 02M 1600x600).
// Symmetric, ambidextrous, zero left/right tabs: swipe down from top to open, swipe up or tap backdrop to close.
class QuickShadeOverlay : public QFrame {
  Q_OBJECT

public:
  explicit QuickShadeOverlay(QWidget *parent = nullptr);
  void openShade(bool animated = true);
  void closeShade(bool animated = true);
  void refresh();

signals:
  void openSettings(int index = 0, const QString &param = "");

protected:
  void resizeEvent(QResizeEvent *event) override;
  void mousePressEvent(QMouseEvent *event) override;
  void mouseReleaseEvent(QMouseEvent *event) override;

private:
  void layoutSheet();
  void refreshStatusChips();

  Params params;
  ParamWatcher *watcher = nullptr;
  QFrame *sheet = nullptr;
  QPropertyAnimation *anim = nullptr;
  QButtonGroup *mode_group = nullptr;
  QPushButton *bev_btn = nullptr;
  QPushButton *mute_btn = nullptr;
  QSlider *brightness_slider = nullptr;
  QLabel *brightness_val = nullptr;
  QSlider *volume_slider = nullptr;
  QLabel *volume_val = nullptr;
  QLabel *status_summary = nullptr;
  QPoint drag_start;
  bool dragging = false;
  bool open_state = false;
};

// Redesigned light, ambidextrous OffroadHome (01M 1024x600 & 02M 1600x600):
// - Zero left or right sidebar/tab rail
// - Top pull-down handle -> Quick Controls shade
// - Horizontal swipe left/right between Home Overview and Sensors & Shortcuts (with iOS/Android page dots)
// - Bottom home bar -> swipe up or tap for Settings
class OffroadHome : public QFrame {
  Q_OBJECT

public:
  explicit OffroadHome(QWidget *parent = nullptr);
  void setHomePage(int index);
  int homePage() const;

signals:
  void openSettings(int index = 0, const QString &param = "");
  void openQuickShade();

protected:
  void showEvent(QShowEvent *event) override;
  void hideEvent(QHideEvent *event) override;
  bool eventFilter(QObject *obj, QEvent *event) override;

private:
  void refresh();
  void refreshAccessoryStatus();
  void styleStatusPill(QPushButton *pill, const QString &text, const QString &state);
  void styleCornerBadge(QLabel *lbl, const QString &name, const QString &status, const QString &tone);
  void updatePageDots();

  Params params;
  ParamWatcher *status_watch = nullptr;

  QTimer *timer = nullptr;
  QPushButton *phone_pill = nullptr;
  QPushButton *radar_pill = nullptr;
  QPushButton *obd_pill = nullptr;
  QLabel *temp_pill = nullptr;
  ElidedLabel *date = nullptr;
  ElidedLabel *version = nullptr;
  QLabel *hero_status = nullptr;
  QLabel *hero_sub = nullptr;
  QStackedLayout *center_layout = nullptr;
  QStackedWidget *home_pages = nullptr;
  std::array<QPushButton *, 2> page_dots = {nullptr, nullptr};
  std::array<QLabel *, 4> corner_badges = {nullptr, nullptr, nullptr, nullptr};
  QLabel *sensor_summary = nullptr;
  UpdateAlert *update_widget = nullptr;
  OffroadAlert *alerts_widget = nullptr;
  QPushButton *alert_notif = nullptr;
  QPushButton *update_notif = nullptr;

  QPoint swipe_start;
  bool swipe_tracking = false;
};

// Full-bleed ambidextrous HomeWindow: no left/right sidebar rail, Android/iPhone top shade + bottom sheet gestures.
class HomeWindow : public QWidget {
  Q_OBJECT

public:
  explicit HomeWindow(QWidget *parent = nullptr);
  void setHomePage(int index);
  void openQuickShade(bool animated = true);
  void closeQuickShade(bool animated = true);

signals:
  void openSettings(int index = 0, const QString &param = "");

public slots:
  void offroadTransition(bool offroad);

protected:
  void resizeEvent(QResizeEvent *event) override;
  void mouseDoubleClickEvent(QMouseEvent *e) override;
  bool eventFilter(QObject *obj, QEvent *event) override;

private:
  OffroadHome *home = nullptr;
  OnroadWindow *onroad = nullptr;
  BodyWindow *body = nullptr;
  QStackedLayout *slayout = nullptr;
  QuickShadeOverlay *quick_shade = nullptr;

  QPoint onroad_swipe_start;
  bool onroad_swipe_tracking = false;

private slots:
  void updateState(const UIState &s);
};

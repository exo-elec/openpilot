#pragma once

#include <array>

#include <QButtonGroup>
#include <QFrame>
#include <QLabel>
#include <QPoint>
#include <QPushButton>
#include <QStackedWidget>

#include "selfdrive/ui/qt/onroad/alerts.h"
#include "selfdrive/ui/qt/onroad/annotated_camera.h"
#include "selfdrive/ui/qt/onroad/glance.h"
#include "selfdrive/ui/qt/onroad/navigation.h"
#include "selfdrive/ui/qt/util.h"
#include "selfdrive/ui/qt/widgets/drive_stats.h"
#include "selfdrive/ui/qt/widgets/overlay_camera.h"

// 02M 520 px swipeable glance card (shown only when theme::isWide(width), >= 1280).
// Zero left/right vertical tabs: swipe left/right or tap centered page dots to switch between
// Next Turn (NavPilot), Surround (CornerPilot + rear & rear blind-spot L/R), and Trip.
class WideDockWidget : public QFrame {
  Q_OBJECT

public:
  explicit WideDockWidget(QWidget *parent = nullptr);
  void updateState(const UIState &s);
  void setCardByKey(const QString &key);
  void setCardIndex(int index, bool persist = true);
  QString currentCardKey() const;

protected:
  bool eventFilter(QObject *obj, QEvent *event) override;

private:
  void refreshFromParam();
  void refreshAccessoryCorners();
  void updatePageDots();
  void setCornerBadge(QLabel *lbl, const QString &corner, const QString &text, const QString &tone);

  QButtonGroup *tab_group_ = nullptr;
  QStackedWidget *stack_ = nullptr;
  std::array<QPushButton *, 3> page_dots_ = {nullptr, nullptr, nullptr};
  QLabel *turn_primary_ = nullptr;
  QLabel *turn_secondary_ = nullptr;
  QLabel *turn_dist_ = nullptr;
  QLabel *turn_footer_ = nullptr;
  QLabel *clock_ = nullptr;
  bool turn_shown_ = false;
  QLabel *corner_labels_[4] = {nullptr, nullptr, nullptr, nullptr};
  QLabel *surround_summary_ = nullptr;
  DriveStats *trip_stats_ = nullptr;
  ParamWatcher *dock_watch_ = nullptr;
  QPoint swipe_start_;
  bool swipe_tracking_ = false;
};

class OnroadWindow : public QWidget {
  Q_OBJECT

public:
  OnroadWindow(QWidget* parent = 0);

protected:
  void resizeEvent(QResizeEvent *event) override;

private:
  void createOverlays();
  void updateOverlayGeometry();
  void updateOverlayVisibility(const UIState &s);
  void updatePairingOverlay();
  void applyWideLayout();
  void paintEvent(QPaintEvent *event);
  void mousePressEvent(QMouseEvent* e) override;
  OnroadAlerts *alerts;
  AnnotatedCameraWidget *nvg;
  QColor bg = bg_colors[STATUS_DISENGAGED];
  QHBoxLayout* split;
  NavigationPanel *navigation;  // upstream nav alpha: right of the camera while NavigationEnabled and a destination is set
  WideDockWidget *wide_dock_ = nullptr;
  double nav_checked = 0;

  // Camera overlays (PIP: rear + rear blind-spot left/right)
  OverlayCameraWidget *rear_overlay_ = nullptr;
  OverlayCameraWidget *left_overlay_ = nullptr;
  OverlayCameraWidget *right_overlay_ = nullptr;

  // Glance overlays after the nagasware reference (glance.h): set-speed popup, blinker arrows, edge border
  SetSpeedPopup *speed_popup_ = nullptr;
  BlinkerArrows *blinker_arrows_ = nullptr;
  EdgeAlertBorder *edge_border_ = nullptr;

  // Bluetooth pairing PIN overlay
  QLabel *pairing_overlay_ = nullptr;
  // Cached via ParamWatcher instead of a synchronous Params().get() on
  // every updateState() tick (UI_FREQ = 20 Hz, the entire onroad session).
  ParamWatcher *pairing_watch_ = nullptr;
  std::string cached_pairing_pin_;
  bool cached_pairing_active_ = false;
  void refreshPairingCache();

private slots:
  void offroadTransition(bool offroad);
  void updateState(const UIState &s);
};

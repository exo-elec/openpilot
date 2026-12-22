#include "selfdrive/ui/qt/onroad/onroad_home.h"

#include "common/timing.h"

#include <QPainter>
#include <QStackedLayout>

#include "common/params.h"

#include "selfdrive/ui/qt/theme.h"
#include "selfdrive/ui/qt/util.h"

OnroadWindow::OnroadWindow(QWidget *parent) : QWidget(parent) {
  QVBoxLayout *main_layout  = new QVBoxLayout(this);
  main_layout->setMargin(UI_BORDER_SIZE);
  QStackedLayout *stacked_layout = new QStackedLayout;
  stacked_layout->setStackingMode(QStackedLayout::StackAll);
  main_layout->addLayout(stacked_layout);

  nvg = new AnnotatedCameraWidget(VISION_STREAM_ROAD, this);

  QWidget * split_wrapper = new QWidget;
  split = new QHBoxLayout(split_wrapper);
  split->setContentsMargins(0, 0, 0, 0);
  split->setSpacing(0);
  split->addWidget(nvg);

  if (getenv("DUAL_CAMERA_VIEW")) {
    CameraWidget *arCam = new CameraWidget("v4l2d", VISION_STREAM_ROAD, this);
    split->insertWidget(0, arCam);
  }

  navigation = new NavigationPanel(this);
  navigation->setVisible(false);
  split->addWidget(navigation);

  stacked_layout->addWidget(split_wrapper);

  // Camera PIP overlays (reverse / turn-signal)
  createOverlays();
  stacked_layout->addWidget(rear_overlay_);
  stacked_layout->addWidget(left_overlay_);
  stacked_layout->addWidget(right_overlay_);
  updateOverlayGeometry();

  // Glance overlays (glance.h); they only paint and stay below the alerts
  edge_border_ = new EdgeAlertBorder(this);
  stacked_layout->addWidget(edge_border_);
  blinker_arrows_ = new BlinkerArrows(this);
  stacked_layout->addWidget(blinker_arrows_);
  speed_popup_ = new SetSpeedPopup(this);
  stacked_layout->addWidget(speed_popup_);

  alerts = new OnroadAlerts(this);
  alerts->setAttribute(Qt::WA_TransparentForMouseEvents, true);
  stacked_layout->addWidget(alerts);

  // Pairing PIN overlay (top-right corner)
  pairing_overlay_ = new QLabel(this);
  pairing_overlay_->setAlignment(Qt::AlignCenter);
  pairing_overlay_->setStyleSheet(R"(
    QLabel {
      color: #ffcc00;
      background-color: rgba(0, 0, 0, 180);
      border-radius: 12px;
      padding: 12px 24px;
      font-size: 32px;
      font-weight: bold;
      font-family: Inter;
    }
  )");
  pairing_overlay_->hide();
  // Same reasoning as the camera overlays above -- this is a status label,
  // not an interactive control, so it shouldn't block clicks to whatever's
  // underneath (e.g. PersonalityButton) while a pairing PIN is shown.
  pairing_overlay_->setAttribute(Qt::WA_TransparentForMouseEvents);
  stacked_layout->addWidget(pairing_overlay_);

  // setup stacking order
  alerts->raise();
  pairing_overlay_->raise();

  setAttribute(Qt::WA_OpaquePaintEvent);
  QObject::connect(uiState(), &UIState::uiUpdate, this, &OnroadWindow::updateState);
  QObject::connect(uiState(), &UIState::offroadTransition, this, &OnroadWindow::offroadTransition);

  pairing_watch_ = new ParamWatcher(this);
  pairing_watch_->addParam("BluetoothPairingPin");
  pairing_watch_->addParam("BluetoothPairingActive");
  QObject::connect(pairing_watch_, &ParamWatcher::paramChanged, [=](const QString &, const QString &) {
    refreshPairingCache();
  });
  refreshPairingCache();
}

void OnroadWindow::refreshPairingCache() {
  auto params = Params();
  cached_pairing_pin_ = params.get("BluetoothPairingPin");
  cached_pairing_active_ = params.get("BluetoothPairingActive") == "1";
}

void OnroadWindow::createOverlays() {
  // Rear camera overlay (NV12 from uvcd)
  rear_overlay_ = new OverlayCameraWidget("uvcd", VISION_STREAM_REAR, this);
  rear_overlay_->setBorderColor(QColor(255, 255, 255, 220));
  rear_overlay_->setBorderWidth(3);
  rear_overlay_->setCornerRadius(12);
  rear_overlay_->hide();
  // Purely informational PIP, same as `alerts` below -- let clicks pass
  // through to whatever's underneath (e.g. PersonalityButton, bev_widget)
  // instead of this overlay silently swallowing them while shown.
  rear_overlay_->setAttribute(Qt::WA_TransparentForMouseEvents);

  // Left side camera overlay (BGR from uvcd)
  left_overlay_ = new OverlayCameraWidget("uvcd", VISION_STREAM_SIDE_LEFT, this);
  left_overlay_->setBorderColor(theme::OVERLAY_BORDER);
  left_overlay_->setBorderWidth(theme::OVERLAY_BORDER_PX);
  left_overlay_->setCornerRadius(12);
  left_overlay_->hide();
  left_overlay_->setAttribute(Qt::WA_TransparentForMouseEvents);

  // Right side camera overlay (BGR from uvcd)
  right_overlay_ = new OverlayCameraWidget("uvcd", VISION_STREAM_SIDE_RIGHT, this);
  right_overlay_->setBorderColor(theme::OVERLAY_BORDER);
  right_overlay_->setBorderWidth(theme::OVERLAY_BORDER_PX);
  right_overlay_->setCornerRadius(12);
  right_overlay_->hide();
  right_overlay_->setAttribute(Qt::WA_TransparentForMouseEvents);
}

void OnroadWindow::resizeEvent(QResizeEvent *event) {
  QWidget::resizeEvent(event);
  updateOverlayGeometry();
}

void OnroadWindow::updateOverlayGeometry() {
  const int w = width();
  const int h = height();
  if (w <= 0 || h <= 0) return;

  const int glance_road_w = theme::isWide(w) ? std::max(320, w - theme::DOCK_W) : w;
  if (speed_popup_) speed_popup_->setRoadWidth(glance_road_w);
  if (blinker_arrows_) blinker_arrows_->setRoadWidth(glance_road_w);

  if (theme::isWide(w)) {
    // Wide 1600x600 proportions: side wings flank the central road corridor,
    // staying below top HUD badges (y >= 172) and inset clear of BSD edge bars.
    const int side_w = static_cast<int>(w * 0.24);
    const int side_h = static_cast<int>(h * 0.62);
    const int side_y = 172;
    const int side_inset = 64;
    left_overlay_->setGeometry(side_inset, side_y, side_w, side_h);
    right_overlay_->setGeometry(w - side_w - side_inset, side_y, side_w, side_h);

    const int rear_w = static_cast<int>(w * 0.56);
    const int rear_h = static_cast<int>(h * 0.38);
    rear_overlay_->setGeometry((w - rear_w) / 2, h - rear_h - 12, rear_w, rear_h);
  } else {
    // 1024x600 side overlays: 28% width, 62% height, upper portion (avoid rear strip)
    const int side_w = static_cast<int>(w * 0.28);
    const int side_h = static_cast<int>(h * 0.62);
    left_overlay_->setGeometry(0, 0, side_w, side_h);
    right_overlay_->setGeometry(w - side_w, 0, side_w, side_h);

    // Rear overlay: full width, 35% height, bottom strip
    const int rear_h = static_cast<int>(h * 0.35);
    rear_overlay_->setGeometry(0, h - rear_h, w, rear_h);
  }
}

void OnroadWindow::updateOverlayVisibility(const UIState &s) {
  const auto &sm = *(s.sm);
  if (!sm.updated("carState")) return;

  const auto &cs = sm["carState"].getCarState();
  bool in_reverse = cs.getGearShifter() == cereal::CarState::GearShifter::REVERSE;
  bool left_blinker = cs.getLeftBlinker();
  bool right_blinker = cs.getRightBlinker();

  // Rear overlay: visible in reverse gear
  bool show_rear = in_reverse;
  if (show_rear && !rear_overlay_->isVisible()) {
    rear_overlay_->show();
    rear_overlay_->start();
  } else if (!show_rear && rear_overlay_->isVisible()) {
    rear_overlay_->hide();
    rear_overlay_->stop();
  }

  // Left overlay: visible when left blinker active
  bool show_left = left_blinker;
  if (show_left && !left_overlay_->isVisible()) {
    left_overlay_->show();
    left_overlay_->start();
  } else if (!show_left && left_overlay_->isVisible()) {
    left_overlay_->hide();
    left_overlay_->stop();
  }

  // Right overlay: visible when right blinker active
  bool show_right = right_blinker;
  if (show_right && !right_overlay_->isVisible()) {
    right_overlay_->show();
    right_overlay_->start();
  } else if (!show_right && right_overlay_->isVisible()) {
    right_overlay_->hide();
    right_overlay_->stop();
  }

  // Stack active overlays above alerts so they remain visible
  if (show_rear) rear_overlay_->raise();
  if (show_left) left_overlay_->raise();
  if (show_right) right_overlay_->raise();
  edge_border_->raise();
  blinker_arrows_->raise();
  speed_popup_->raise();
  alerts->raise();
}

void OnroadWindow::mousePressEvent(QMouseEvent* e) {
  QWidget::mousePressEvent(e);
}

void OnroadWindow::updateState(const UIState &s) {
  if (!s.scene.started) {
    return;
  }

  alerts->updateState(s);
  nvg->updateState(s);
  updateOverlayVisibility(s);
  edge_border_->updateState(s);
  blinker_arrows_->updateState(s);
  speed_popup_->updateState(s);

  const double t = millis_since_boot() / 1000.0;
  if (t - nav_checked >= 1.0) {  // the params, once a second (upstream reads them with its other UI params)
    nav_checked = t;
    navigation->setVisible(NavigationPanel::wanted());
  }
  if (navigation->isVisible()) {
    navigation->updateState(s);
  }
  updatePairingOverlay();

  QColor bgColor = bg_colors[s.scene.alcc_active && s.status == STATUS_DISENGAGED ? STATUS_ALCC : s.status];
  if (bg != bgColor) {
    // repaint border
    bg = bgColor;
    update();
  }
}

void OnroadWindow::updatePairingOverlay() {
  const std::string &pin = cached_pairing_pin_;
  bool active = cached_pairing_active_;

  if (active && !pin.empty()) {
    pairing_overlay_->setText(QString("PIN: %1").arg(QString::fromStdString(pin)));
    pairing_overlay_->adjustSize();
    // Position in top-right corner with padding
    int x = width() - pairing_overlay_->width() - 30;
    int y = 30;
    pairing_overlay_->move(x, y);
    pairing_overlay_->show();
    pairing_overlay_->raise();
  } else {
    pairing_overlay_->hide();
  }
}

void OnroadWindow::offroadTransition(bool offroad) {
  alerts->clear();
  speed_popup_->reset();
  if (offroad) {
    navigation->setVisible(false);
    navigation->reset();
  }
}

void OnroadWindow::paintEvent(QPaintEvent *event) {
  QPainter p(this);
  p.fillRect(rect(), QColor(bg.red(), bg.green(), bg.blue(), 255));
}

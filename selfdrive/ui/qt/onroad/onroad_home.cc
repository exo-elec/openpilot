#include "selfdrive/ui/qt/onroad/onroad_home.h"

#include "common/timing.h"

#include <algorithm>
#include <cmath>

#include <QGridLayout>
#include <QHBoxLayout>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMouseEvent>
#include <QDateTime>
#include <QLocale>
#include <QPainter>
#include <QStackedLayout>
#include <QVBoxLayout>

#include "common/params.h"

#include "selfdrive/ui/qt/qt_window.h"
#include "selfdrive/ui/qt/theme.h"
#include "selfdrive/ui/qt/util.h"

// ---- WideDockWidget (02M 1600x600 swipeable 520 px glance card) ------------

WideDockWidget::WideDockWidget(QWidget *parent) : QFrame(parent) {
  setFixedWidth(theme::DOCK_W);
  setObjectName("WideDock");
  setStyleSheet(QString(
      "#WideDock { background-color: %1; border-left: 1px solid %2; }")
      .arg(theme::CANVAS.name(), theme::BORDER.name()));

  auto *root = new QVBoxLayout(this);
  root->setContentsMargins(16, 16, 16, 14);
  root->setSpacing(12);

  // Clock (nagasware right-panel time display): local time, updated once a second in updateState()
  clock_ = new QLabel(this);
  clock_->setStyleSheet(QString("font-size: 26px; font-weight: 700; color: %1; background: transparent;")
                            .arg(theme::TEXT_PRIMARY.name()));
  root->addWidget(clock_);

  // Subtle horizontal card switcher pills (also swipeable left/right like iOS/Android widgets)
  auto *tabs = new QHBoxLayout();
  tabs->setSpacing(8);
  tab_group_ = new QButtonGroup(this);
  tab_group_->setExclusive(true);

  const QString tab_qss = QString(R"(
    QPushButton {
      min-height: 56px;
      border-radius: 12px;
      border: 1px solid %1;
      background-color: %2;
      color: %3;
      font-size: 18px;
      font-weight: 600;
      padding: 0 10px;
    }
    QPushButton:checked {
      background-color: %4;
      color: %5;
      border: 1px solid %4;
    }
    QPushButton:pressed {
      background-color: %6;
    }
  )").arg(theme::BORDER.name(), theme::SURFACE.name(), theme::TEXT_SECONDARY.name(),
          theme::PRIMARY.name(), theme::TEXT_ON_ACCENT.name(), theme::SURFACE_PRESSED.name());

  const std::array<QString, 3> tab_names = {tr("Next Turn"), tr("Surround"), tr("Trip")};
  for (int i = 0; i < 3; ++i) {
    auto *b = new QPushButton(tab_names[i], this);
    b->setCheckable(true);
    b->setStyleSheet(tab_qss);
    tab_group_->addButton(b, i);
    tabs->addWidget(b, 1);
  }
  root->addLayout(tabs);

  stack_ = new QStackedWidget(this);
  stack_->setStyleSheet("background: transparent; border: none;");

  // ---- Card 0: Next Turn (NavPilot) ----
  auto *turn_card = new QFrame(this);
  turn_card->setObjectName("WideTurnCard");
  turn_card->setStyleSheet(QString(
      "#WideTurnCard { background-color: %1; border: 1px solid %2; border-radius: 14px; }")
      .arg(theme::SURFACE.name(), theme::BORDER.name()));
  auto *tl = new QVBoxLayout(turn_card);
  tl->setContentsMargins(24, 24, 24, 24);
  tl->setSpacing(12);

  auto *turn_kicker = new QLabel(tr("NAVPILOT GUIDANCE"), turn_card);
  QFont tkf = turn_kicker->font();
  tkf.setPixelSize(14);
  tkf.setWeight(QFont::DemiBold);
  tkf.setLetterSpacing(QFont::AbsoluteSpacing, 2.0);
  turn_kicker->setFont(tkf);
  turn_kicker->setStyleSheet(QString("color: %1; background: transparent;").arg(theme::TEXT_MUTED.name()));
  tl->addWidget(turn_kicker);

  turn_dist_ = new QLabel(tr("--"), turn_card);
  turn_dist_->setStyleSheet(QString("font-size: 54px; font-weight: 700; color: %1; background: transparent;")
                                .arg(theme::PRIMARY.name()));
  tl->addWidget(turn_dist_);

  turn_primary_ = new QLabel(tr("No active route"), turn_card);
  turn_primary_->setWordWrap(true);
  turn_primary_->setStyleSheet(QString("font-size: 28px; font-weight: 700; color: %1; background: transparent;")
                                   .arg(theme::TEXT_PRIMARY.name()));
  tl->addWidget(turn_primary_);

  turn_secondary_ = new QLabel(tr("Start navigation in NavPilot to mirror next maneuver here."), turn_card);
  turn_secondary_->setWordWrap(true);
  turn_secondary_->setStyleSheet(QString("font-size: 19px; color: %1; background: transparent;")
                                     .arg(theme::TEXT_SECONDARY.name()));
  tl->addWidget(turn_secondary_);
  tl->addStretch(1);

  turn_footer_ = new QLabel(tr("NavPilot not paired · CornerPilot not installed · OBD2 not installed"), turn_card);
  turn_footer_->setWordWrap(true);
  turn_footer_->setStyleSheet(QString(
      "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
      "border-radius: 10px; padding: 10px 12px; font-size: 14px; font-weight: 600; }")
      .arg(theme::SURFACE_ELEVATED.name(), theme::TEXT_SECONDARY.name(), theme::BORDER.name()));
  tl->addWidget(turn_footer_);
  stack_->addWidget(turn_card);

  // ---- Card 1: Surround (CornerPilot + rear & rear blind-spot L/R) ----
  auto *surround_card = new QFrame(this);
  surround_card->setObjectName("WideSurroundCard");
  surround_card->setStyleSheet(QString(
      "#WideSurroundCard { background-color: %1; border: 1px solid %2; border-radius: 14px; }")
      .arg(theme::SURFACE.name(), theme::BORDER.name()));
  auto *sl = new QVBoxLayout(surround_card);
  sl->setContentsMargins(20, 20, 20, 20);
  sl->setSpacing(12);

  auto *s_kicker = new QLabel(tr("CORNERPILOT & REAR BLIND-SPOT"), surround_card);
  QFont skf = s_kicker->font();
  skf.setPixelSize(13);
  skf.setWeight(QFont::DemiBold);
  skf.setLetterSpacing(QFont::AbsoluteSpacing, 1.8);
  s_kicker->setFont(skf);
  s_kicker->setStyleSheet(QString("color: %1; background: transparent;").arg(theme::TEXT_MUTED.name()));
  sl->addWidget(s_kicker);

  surround_summary_ = new QLabel(tr("CornerPilot not installed"), surround_card);
  surround_summary_->setStyleSheet(QString("font-size: 22px; font-weight: 700; color: %1; background: transparent;")
                                       .arg(theme::TEXT_PRIMARY.name()));
  sl->addWidget(surround_summary_);

  auto *grid = new QGridLayout();
  grid->setSpacing(10);
  const std::array<QString, 4> corners = {tr("Front Left"), tr("Front Right"), tr("Rear Left"), tr("Rear Right")};
  for (int i = 0; i < 4; ++i) {
    auto *lbl = new QLabel(surround_card);
    lbl->setAlignment(Qt::AlignCenter);
    lbl->setMinimumHeight(96);
    lbl->setWordWrap(true);
    setCornerBadge(lbl, corners[i], tr("Not installed"), "neutral");
    corner_labels_[i] = lbl;
    grid->addWidget(lbl, i / 2, i % 2);
  }
  sl->addLayout(grid, 1);

  auto *rear_row = new QHBoxLayout();
  rear_row->setSpacing(8);
  for (const QString &cam : {tr("Rear"), tr("Blind-Spot L"), tr("Blind-Spot R")}) {
    auto *chip = new QLabel(cam, surround_card);
    chip->setAlignment(Qt::AlignCenter);
    chip->setFixedHeight(42);
    chip->setStyleSheet(QString(
        "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
        "border-radius: 10px; padding: 0 8px; font-size: 14px; font-weight: 600; }")
        .arg(theme::SURFACE_ELEVATED.name(), theme::TEXT_SECONDARY.name(), theme::BORDER.name()));
    rear_row->addWidget(chip, 1);
  }
  sl->addLayout(rear_row);
  stack_->addWidget(surround_card);

  // ---- Card 2: Trip (DriveStats) ----
  trip_stats_ = new DriveStats(this);
  stack_->addWidget(trip_stats_);

  root->addWidget(stack_, 1);

  // Centered iOS/Android page dots at bottom of glance card
  auto *dots_row = new QHBoxLayout();
  dots_row->setContentsMargins(0, 2, 0, 0);
  dots_row->setSpacing(8);
  dots_row->addStretch(1);
  for (int i = 0; i < 3; ++i) {
    auto *dot = new QPushButton(this);
    dot->setFixedHeight(8);
    dot->setCursor(Qt::PointingHandCursor);
    QObject::connect(dot, &QPushButton::clicked, this, [this, i]() { setCardIndex(i, true); });
    page_dots_[i] = dot;
    dots_row->addWidget(dot);
  }
  dots_row->addStretch(1);
  root->addLayout(dots_row);

  QObject::connect(tab_group_, QOverload<int>::of(&QButtonGroup::buttonClicked), this, [this](int id) {
    setCardIndex(id, true);
  });

  installEventFilter(this);
  stack_->installEventFilter(this);
  turn_card->installEventFilter(this);
  surround_card->installEventFilter(this);

  dock_watch_ = new ParamWatcher(this);
  dock_watch_->addParam("WideDockCard");
  dock_watch_->addParam("AccessoryStatus");
  QObject::connect(dock_watch_, &ParamWatcher::paramChanged, this, [this](const QString &name, const QString &) {
    if (name == "WideDockCard") {
      refreshFromParam();
    } else {
      refreshAccessoryCorners();
    }
  });

  refreshFromParam();
  refreshAccessoryCorners();
}

void WideDockWidget::setCornerBadge(QLabel *lbl, const QString &corner, const QString &text, const QString &tone) {
  QString fg = theme::TEXT_MUTED.name();
  QString border = theme::BORDER.name();
  QString bg = theme::SURFACE_ELEVATED.name();
  QString prefix = QString::fromUtf8("\u25CB ");
  if (tone == "good") {
    fg = theme::GOOD.name();
    border = theme::GOOD.name();
    bg = theme::SURFACE.name();
    prefix = QString::fromUtf8("\u25CF ");
  } else if (tone == "warn") {
    fg = theme::WARNING.name();
    border = theme::WARNING.name();
    bg = theme::SURFACE.name();
    prefix = QString::fromUtf8("? ");
  } else if (tone == "danger") {
    fg = theme::DANGER.name();
    border = theme::DANGER.name();
    bg = theme::SURFACE.name();
    prefix = QString::fromUtf8("\u25B2 ");
  }
  lbl->setText(corner + "\n" + prefix + text);
  lbl->setStyleSheet(QString(
      "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
      "border-radius: 12px; padding: 10px; font-size: 16px; font-weight: 600; }")
      .arg(bg, fg, border));
}

void WideDockWidget::updatePageDots() {
  const int cur = stack_ ? stack_->currentIndex() : 0;
  for (int i = 0; i < 3; ++i) {
    if (!page_dots_[i]) continue;
    const bool active = (i == cur);
    page_dots_[i]->setFixedWidth(active ? 26 : 8);
    page_dots_[i]->setStyleSheet(QString(
        "QPushButton { background-color: %1; border: none; border-radius: 4px; }")
        .arg(active ? theme::PRIMARY.name() : theme::BORDER.name()));
  }
}

void WideDockWidget::setCardIndex(int index, bool persist) {
  static constexpr const char *kKeys[] = {"next_turn", "surround", "trip"};
  const int idx = std::clamp(index, 0, 2);
  stack_->setCurrentIndex(idx);
  if (auto *b = tab_group_->button(idx)) {
    QSignalBlocker blk(tab_group_);
    b->setChecked(true);
  }
  updatePageDots();
  if (persist) {
    Params().put("WideDockCard", kKeys[idx]);
  }
}

void WideDockWidget::setCardByKey(const QString &key) {
  int idx = 1;  // default: Surround
  if (key == "next_turn") idx = 0;
  else if (key == "trip") idx = 2;
  setCardIndex(idx, false);
}

QString WideDockWidget::currentCardKey() const {
  static constexpr const char *kKeys[] = {"next_turn", "surround", "trip"};
  return kKeys[std::clamp(stack_->currentIndex(), 0, 2)];
}

bool WideDockWidget::eventFilter(QObject *obj, QEvent *event) {
  if (event->type() == QEvent::MouseButtonPress) {
    auto *me = static_cast<QMouseEvent *>(event);
    auto *w = qobject_cast<QWidget *>(obj);
    swipe_start_ = w ? w->mapTo(this, me->pos()) : me->pos();
    swipe_tracking_ = true;
  } else if (event->type() == QEvent::MouseButtonRelease && swipe_tracking_) {
    swipe_tracking_ = false;
    auto *me = static_cast<QMouseEvent *>(event);
    auto *w = qobject_cast<QWidget *>(obj);
    const QPoint end = w ? w->mapTo(this, me->pos()) : me->pos();
    const int dx = end.x() - swipe_start_.x();
    const int dy = end.y() - swipe_start_.y();
    if (std::abs(dx) >= 60 && std::abs(dx) > 1.5 * std::abs(dy)) {
      const int cur = stack_->currentIndex();
      setCardIndex(dx < 0 ? (cur + 1) % 3 : (cur + 2) % 3, true);
      return true;
    }
  }
  return QFrame::eventFilter(obj, event);
}

void WideDockWidget::refreshFromParam() {
  const std::string raw = Params().get("WideDockCard");
  setCardByKey(raw.empty() ? "surround" : QString::fromStdString(raw));
}

void WideDockWidget::refreshAccessoryCorners() {
  const std::string raw = Params().get("AccessoryStatus");
  QString nav_lbl = tr("NavPilot not paired");
  QString summary = tr("CornerPilot not installed");
  QString obd_lbl = tr("OBD2 not installed");
  QJsonObject corners_obj;
  if (!raw.empty()) {
    const QJsonObject root = QJsonDocument::fromJson(QByteArray::fromStdString(raw)).object();
    if (root.contains("phone")) {
      const QString lbl = root["phone"].toObject()["label"].toString();
      if (!lbl.isEmpty()) nav_lbl = lbl;
    }
    if (root.contains("radar")) {
      const QJsonObject ro = root["radar"].toObject();
      if (!ro["label"].toString().isEmpty()) summary = ro["label"].toString();
      corners_obj = ro["corners"].toObject();
    }
    if (root.contains("obd2")) {
      const QString lbl = root["obd2"].toObject()["label"].toString();
      if (!lbl.isEmpty()) obd_lbl = lbl;
    }
  }
  surround_summary_->setText(summary);
  if (turn_footer_) {
    turn_footer_->setText(nav_lbl + QString::fromUtf8(" · ") + summary + QString::fromUtf8(" · ") + obd_lbl);
  }

  static const std::array<std::pair<const char *, const char *>, 4> kCornerDefs = {{
      {"FL", "Front Left"}, {"FR", "Front Right"}, {"RL", "Rear Left"}, {"RR", "Rear Right"},
  }};
  for (int i = 0; i < 4; ++i) {
    const QString st = corners_obj[kCornerDefs[i].first].toString("not_installed");
    if (st == "ok" || st == "connected") {
      setCornerBadge(corner_labels_[i], tr(kCornerDefs[i].second), tr("Connected"), "good");
    } else if (st == "silent" || st == "searching") {
      setCornerBadge(corner_labels_[i], tr(kCornerDefs[i].second), tr("Silent"), "warn");
    } else {
      setCornerBadge(corner_labels_[i], tr(kCornerDefs[i].second), tr("Not installed"), "neutral");
    }
  }
}

void WideDockWidget::updateState(const UIState &s) {
  const auto &sm = *(s.sm);

  const QDateTime now = QDateTime::currentDateTime();
  const QString clock_text = now.toString("HH:mm") + QString::fromUtf8("  \u00B7  ") + QLocale().toString(now.date(), "ddd d MMM");
  if (clock_->text() != clock_text) clock_->setText(clock_text);

  // A turn that NavPilot stopped sending is not shown: navInstruction must be from this drive and still arriving.
  const bool nav_fresh = sm.rcv_frame("navInstruction") >= s.scene.started_frame && sm.alive("navInstruction");
  if (!nav_fresh) {
    if (turn_shown_) {
      turn_shown_ = false;
      turn_dist_->setText(tr("--"));
      turn_primary_->setText(tr("No active route"));
      turn_secondary_->setText(tr("Start navigation in NavPilot to mirror next maneuver here."));
    }
    return;
  }
  if (sm.updated("navInstruction")) {
    const auto instr = sm["navInstruction"].getNavInstruction();
    const QString prim = QString::fromStdString(instr.getManeuverPrimaryText());
    const QString sec = QString::fromStdString(instr.getManeuverSecondaryText());
    const float dist = instr.getManeuverDistance();
    if (!prim.isEmpty()) {
      turn_shown_ = true;
      turn_primary_->setText(prim);
      turn_secondary_->setText(sec.isEmpty() ? tr("Mirroring NavPilot route") : sec);
      if (dist >= 1000.0f) {
        turn_dist_->setText(QString("%1 km").arg(dist / 1000.0f, 0, 'f', 1));
      } else if (dist > 0.0f) {
        turn_dist_->setText(QString("%1 m").arg(static_cast<int>(dist)));
      }
    }
  }
}

// ---- OnroadWindow ----------------------------------------------------------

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
  split->addWidget(nvg, 1);

  if (getenv("DUAL_CAMERA_VIEW")) {
    CameraWidget *arCam = new CameraWidget("v4l2d", VISION_STREAM_ROAD, this);
    split->insertWidget(0, arCam);
  }

  navigation = new NavigationPanel(this);
  navigation->setVisible(false);
  split->addWidget(navigation);

  // 02M wide swipeable glance card (shown only when width >= theme::WIDE_MIN_W = 1280)
  wide_dock_ = new WideDockWidget(this);
  wide_dock_->setVisible(false);
  split->addWidget(wide_dock_, 0);
  applyWideLayout();

  stacked_layout->addWidget(split_wrapper);

  // Camera PIP overlays (reverse -> rear camera; turn signal -> rear blind-spot left/right)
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
  QObject::connect(pairing_watch_, &ParamWatcher::paramChanged, this, [this](const QString &, const QString &) {
    refreshPairingCache();
  });
  refreshPairingCache();
}

void OnroadWindow::applyWideLayout() {
  if (!wide_dock_ || !split) return;
  const int eff_w = width() > 0 ? width() : deviceScreenSize().width();
  const bool wide = theme::isWide(eff_w);
  wide_dock_->setVisible(wide);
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
  rear_overlay_->setAttribute(Qt::WA_TransparentForMouseEvents);

  // Rear blind-spot left camera overlay (BGR from uvcd)
  left_overlay_ = new OverlayCameraWidget("uvcd", VISION_STREAM_SIDE_LEFT, this);
  left_overlay_->setBorderColor(theme::OVERLAY_BORDER);
  left_overlay_->setBorderWidth(theme::OVERLAY_BORDER_PX);
  left_overlay_->setCornerRadius(12);
  left_overlay_->hide();
  left_overlay_->setAttribute(Qt::WA_TransparentForMouseEvents);

  // Rear blind-spot right camera overlay (BGR from uvcd)
  right_overlay_ = new OverlayCameraWidget("uvcd", VISION_STREAM_SIDE_RIGHT, this);
  right_overlay_->setBorderColor(theme::OVERLAY_BORDER);
  right_overlay_->setBorderWidth(theme::OVERLAY_BORDER_PX);
  right_overlay_->setCornerRadius(12);
  right_overlay_->hide();
  right_overlay_->setAttribute(Qt::WA_TransparentForMouseEvents);
}

void OnroadWindow::resizeEvent(QResizeEvent *event) {
  QWidget::resizeEvent(event);
  applyWideLayout();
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
    // Keep all camera PIP overlays strictly inside the 1080 px road viewport (clear of 520 px WideDockWidget).
    const int road_w = std::max(320, w - theme::DOCK_W);
    const int side_w = static_cast<int>(road_w * 0.28);
    const int side_h = static_cast<int>(h * 0.58);
    const int side_y = 172;
    const int side_inset = 24;
    left_overlay_->setGeometry(side_inset, side_y, side_w, side_h);
    right_overlay_->setGeometry(road_w - side_w - side_inset, side_y, side_w, side_h);

    const int rear_w = static_cast<int>(road_w * 0.72);
    const int rear_h = static_cast<int>(h * 0.38);
    rear_overlay_->setGeometry((road_w - rear_w) / 2, h - rear_h - 14, rear_w, rear_h);
  } else {
    const int side_w = static_cast<int>(w * 0.28);
    const int side_h = static_cast<int>(h * 0.62);
    left_overlay_->setGeometry(0, 0, side_w, side_h);
    right_overlay_->setGeometry(w - side_w, 0, side_w, side_h);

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

  bool show_rear = in_reverse;
  if (show_rear && !rear_overlay_->isVisible()) {
    rear_overlay_->show();
    rear_overlay_->start();
  } else if (!show_rear && rear_overlay_->isVisible()) {
    rear_overlay_->hide();
    rear_overlay_->stop();
  }

  bool show_left = left_blinker;
  if (show_left && !left_overlay_->isVisible()) {
    left_overlay_->show();
    left_overlay_->start();
  } else if (!show_left && left_overlay_->isVisible()) {
    left_overlay_->hide();
    left_overlay_->stop();
  }

  bool show_right = right_blinker;
  if (show_right && !right_overlay_->isVisible()) {
    right_overlay_->show();
    right_overlay_->start();
  } else if (!show_right && right_overlay_->isVisible()) {
    right_overlay_->hide();
    right_overlay_->stop();
  }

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
  if (t - nav_checked >= 1.0) {
    nav_checked = t;
    navigation->setVisible(NavigationPanel::wanted());
  }
  if (navigation->isVisible()) {
    navigation->updateState(s);
  }
  if (wide_dock_ && wide_dock_->isVisible()) {
    wide_dock_->updateState(s);
  }
  updatePairingOverlay();

  QColor bgColor = bg_colors[s.scene.alcc_active && s.status == STATUS_DISENGAGED ? STATUS_ALCC : s.status];
  if (bg != bgColor) {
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

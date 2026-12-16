#include "selfdrive/ui/qt/home.h"

#include <algorithm>
#include <cmath>
#include <cstdlib>

#include <QDateTime>
#include <QGridLayout>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMouseEvent>
#include <QVBoxLayout>

#include "common/params.h"
#include "selfdrive/ui/qt/offroad/drive_mode.h"
#include "selfdrive/ui/qt/qt_window.h"
#include "selfdrive/ui/qt/theme.h"
#include "selfdrive/ui/qt/util.h"
#include "selfdrive/ui/qt/widgets/drive_stats.h"

namespace {

int safeStoi(const std::string &s, int def) {
  if (s.empty()) return def;
  try {
    return std::stoi(s);
  } catch (...) {
    return def;
  }
}

QString sliderStyle() {
  return QString(R"(
    QSlider::groove:horizontal {
      height: 14px;
      background-color: %1;
      border-radius: 7px;
      border: 1px solid %2;
    }
    QSlider::sub-page:horizontal {
      background-color: %3;
      border-radius: 7px;
    }
    QSlider::handle:horizontal {
      background-color: %4;
      border: 2px solid %3;
      width: 30px;
      height: 30px;
      margin: -9px 0;
      border-radius: 15px;
    }
  )").arg(theme::SURFACE_ELEVATED.name(), theme::BORDER.name(),
          theme::PRIMARY.name(), theme::SURFACE.name());
}

}  // namespace

// ---- QuickShadeOverlay (Android/iPhone pull-down Control Center) -----------

QuickShadeOverlay::QuickShadeOverlay(QWidget *parent) : QFrame(parent) {
  setObjectName("QuickShadeScrim");
  setStyleSheet("#QuickShadeScrim { background-color: rgba(35, 30, 61, 96); }");
  hide();

  sheet = new QFrame(this);
  sheet->setObjectName("QuickShadeSheet");
  sheet->setStyleSheet(QString(R"(
    #QuickShadeSheet {
      background-color: %1;
      border-left: 1px solid %2;
      border-right: 1px solid %2;
      border-bottom: 1px solid %2;
      border-top: none;
      border-top-left-radius: 0px;
      border-top-right-radius: 0px;
      border-bottom-left-radius: 22px;
      border-bottom-right-radius: 22px;
    }
  )").arg(theme::SURFACE.name(), theme::BORDER.name()));

  auto *root = new QVBoxLayout(sheet);
  root->setContentsMargins(24, 16, 24, 12);
  root->setSpacing(12);

  // Header: title + compact status + All Settings button
  auto *head = new QHBoxLayout();
  head->setSpacing(12);
  auto *title = new QLabel(tr("Quick Controls"), sheet);
  title->setStyleSheet(QString("font-size: 24px; font-weight: 700; color: %1; background: transparent;")
                           .arg(theme::TEXT_PRIMARY.name()));
  head->addWidget(title);

  status_summary = new QLabel(tr("NavPilot not paired · CornerPilot not installed · OBD2 not installed"), sheet);
  status_summary->setStyleSheet(QString("font-size: 16px; font-weight: 500; color: %1; background: transparent;")
                                    .arg(theme::TEXT_MUTED.name()));
  head->addWidget(status_summary, 1);

  auto *all_settings_btn = new QPushButton(tr("All Settings"), sheet);
  all_settings_btn->setStyleSheet(theme::controlStyle(theme::Control::SECONDARY));
  QObject::connect(all_settings_btn, &QPushButton::clicked, this, [this]() {
    closeShade(false);
    emit openSettings(0, "");
  });
  head->addWidget(all_settings_btn);
  root->addLayout(head);

  // Row 1: Drive Mode segmented pills (Highway / Urban / Dynamic)
  auto *mode_row = new QHBoxLayout();
  mode_row->setSpacing(10);
  auto *mode_lbl = new QLabel(tr("Drive Mode"), sheet);
  mode_lbl->setStyleSheet(QString("font-size: 18px; font-weight: 600; color: %1; background: transparent;")
                              .arg(theme::TEXT_SECONDARY.name()));
  mode_row->addWidget(mode_lbl);
  mode_row->addSpacing(8);

  mode_group = new QButtonGroup(this);
  mode_group->setExclusive(true);
  const QString seg_qss = theme::controlStyle(theme::Control::SEGMENTED);
  const std::array<QString, 3> modes = {tr("Highway"), tr("Urban"), tr("Dynamic")};
  for (int i = 0; i < 3; ++i) {
    auto *btn = new QPushButton(modes[i], sheet);
    btn->setCheckable(true);
    btn->setMinimumHeight(56);
    btn->setStyleSheet(seg_qss);
    mode_group->addButton(btn, i);
    mode_row->addWidget(btn, 1);
  }
  QObject::connect(mode_group, QOverload<int>::of(&QButtonGroup::buttonClicked), this, [this](int id) {
    params.put("DlonMode", std::to_string(std::clamp(id, 0, 2)));
  });
  root->addLayout(mode_row);

  // Row 2: Quick toggle tiles (Surround View + Mute Alerts)
  auto *tile_row = new QHBoxLayout();
  tile_row->setSpacing(12);
  const QString tile_qss = QString(R"(
    QPushButton {
      min-height: 58px;
      border-radius: 14px;
      border: 1px solid %1;
      background-color: %2;
      color: %3;
      font-size: 19px;
      font-weight: 600;
      padding: 0 20px;
    }
    QPushButton:checked {
      background-color: %4;
      color: %5;
      border: 1px solid %4;
    }
    QPushButton:pressed {
      background-color: %6;
    }
  )").arg(theme::BORDER.name(), theme::SURFACE_ELEVATED.name(), theme::TEXT_PRIMARY.name(),
          theme::PRIMARY.name(), theme::TEXT_ON_ACCENT.name(), theme::SURFACE_PRESSED.name());

  bev_btn = new QPushButton(tr("Surround View"), sheet);
  bev_btn->setCheckable(true);
  bev_btn->setStyleSheet(tile_qss);
  QObject::connect(bev_btn, &QPushButton::toggled, this, [this](bool on) {
    params.putBool("BEVWidgetEnabled", on);
  });
  tile_row->addWidget(bev_btn, 1);

  mute_btn = new QPushButton(tr("Mute Alerts"), sheet);
  mute_btn->setCheckable(true);
  mute_btn->setStyleSheet(tile_qss);
  QObject::connect(mute_btn, &QPushButton::toggled, this, [this](bool on) {
    params.putBool("IsMuted", on);
  });
  tile_row->addWidget(mute_btn, 1);
  root->addLayout(tile_row);

  // Row 3: Wide touch-friendly Brightness & Volume sliders
  auto makeSliderRow = [&](const QString &label, QSlider *&slider, QLabel *&val_lbl,
                           std::function<void(int)> on_change) {
    auto *row = new QHBoxLayout();
    row->setSpacing(14);
    auto *lbl = new QLabel(label, sheet);
    lbl->setMinimumWidth(116);
    lbl->setStyleSheet(QString("font-size: 18px; font-weight: 600; color: %1; background: transparent;")
                           .arg(theme::TEXT_SECONDARY.name()));
    row->addWidget(lbl);

    slider = new QSlider(Qt::Horizontal, sheet);
    slider->setRange(0, 100);
    slider->setSingleStep(5);
    slider->setPageStep(10);
    slider->setMinimumHeight(44);
    slider->setStyleSheet(sliderStyle());
    row->addWidget(slider, 1);

    val_lbl = new QLabel("Auto", sheet);
    val_lbl->setMinimumWidth(68);
    val_lbl->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
    val_lbl->setStyleSheet(QString("font-size: 18px; font-weight: 700; color: %1; background: transparent;")
                               .arg(theme::TEXT_PRIMARY.name()));
    row->addWidget(val_lbl);

    QObject::connect(slider, &QSlider::valueChanged, this, on_change);
    root->addLayout(row);
  };

  makeSliderRow(tr("Brightness"), brightness_slider, brightness_val, [this](int v) {
    const int snapped = ((v + 2) / 5) * 5;
    brightness_val->setText(snapped == 0 ? tr("Auto") : QString("%1%").arg(snapped));
    params.put("UIBrightness", std::to_string(snapped));
  });

  makeSliderRow(tr("Volume"), volume_slider, volume_val, [this](int v) {
    const int snapped = ((v + 2) / 5) * 5;
    volume_val->setText(QString("%1%").arg(snapped));
    params.put("Volume", std::to_string(snapped));
  });

  // Sleek centered Android/iPhone bottom grab handle (swipe up or tap to close)
  auto *handle_row = new QHBoxLayout();
  handle_row->setContentsMargins(0, 6, 0, 2);
  auto *handle_btn = new QPushButton(sheet);
  handle_btn->setFixedSize(72, 20);
  handle_btn->setCursor(Qt::PointingHandCursor);
  handle_btn->setStyleSheet(QString(R"(
    QPushButton {
      background: transparent;
      border: none;
      border-bottom: 5px solid %1;
      border-radius: 2px;
      padding: 0;
      margin-bottom: 7px;
    }
    QPushButton:pressed { border-bottom-color: %2; }
  )").arg(theme::BORDER.name(), theme::PRIMARY.name()));
  QObject::connect(handle_btn, &QPushButton::clicked, this, [this]() { closeShade(true); });
  handle_row->addStretch(1);
  handle_row->addWidget(handle_btn);
  handle_row->addStretch(1);
  root->addLayout(handle_row);

  anim = new QPropertyAnimation(sheet, "pos", this);
  anim->setDuration(200);
  anim->setEasingCurve(QEasingCurve::OutCubic);
  QObject::connect(anim, &QPropertyAnimation::finished, this, [this]() {
    if (!open_state) {
      hide();
    }
  });

  watcher = new ParamWatcher(this);
  for (const char *k : {"DlonMode", "BEVWidgetEnabled", "IsMuted", "UIBrightness", "Volume", "AccessoryStatus"}) {
    watcher->addParam(k);
  }
  QObject::connect(watcher, &ParamWatcher::paramChanged, this, [this](const QString &, const QString &) {
    if (isVisible()) refresh();
  });
}

void QuickShadeOverlay::layoutSheet() {
  const bool wide = theme::isWide(width());
  const int sheet_w = wide ? std::min(width() - 280, 1280) : std::min(std::max(width() - 48, 320), 960);
  const int sheet_h = std::min(height() - 40, wide ? 412 : 388);
  const int x = (width() - sheet_w) / 2;
  sheet->setGeometry(x, open_state ? 0 : -sheet_h, sheet_w, sheet_h);
}

void QuickShadeOverlay::resizeEvent(QResizeEvent *event) {
  QFrame::resizeEvent(event);
  layoutSheet();
}

void QuickShadeOverlay::refreshStatusChips() {
  const std::string raw = params.get("AccessoryStatus");
  QString phone = tr("NavPilot not paired");
  QString radar = tr("CornerPilot not installed");
  QString obd = tr("OBD2 not installed");
  if (!raw.empty()) {
    const QJsonObject root = QJsonDocument::fromJson(QByteArray::fromStdString(raw)).object();
    if (root.contains("phone")) {
      const QString lbl = root["phone"].toObject()["label"].toString();
      if (!lbl.isEmpty()) phone = lbl;
    }
    if (root.contains("radar")) {
      const QString lbl = root["radar"].toObject()["label"].toString();
      if (!lbl.isEmpty()) radar = lbl;
    }
    if (root.contains("obd2")) {
      const QString lbl = root["obd2"].toObject()["label"].toString();
      if (!lbl.isEmpty()) obd = lbl;
    }
  }
  status_summary->setText(phone + QString::fromUtf8("  \u00B7  ") + radar + QString::fromUtf8("  \u00B7  ") + obd);
}

void QuickShadeOverlay::refresh() {
  const int mode = std::clamp(safeStoi(params.get("DlonMode"), 2), 0, 2);
  if (auto *b = mode_group->button(mode)) {
    QSignalBlocker blk(mode_group);
    b->setChecked(true);
  }

  {
    QSignalBlocker blk(bev_btn);
    bev_btn->setChecked(params.getBool("BEVWidgetEnabled"));
  }
  {
    QSignalBlocker blk(mute_btn);
    mute_btn->setChecked(params.getBool("IsMuted"));
  }

  const int bri = std::clamp(safeStoi(params.get("UIBrightness"), 0), 0, 100);
  {
    QSignalBlocker blk(brightness_slider);
    brightness_slider->setValue(bri);
  }
  brightness_val->setText(bri == 0 ? tr("Auto") : QString("%1%").arg(bri));

  const int vol = std::clamp(safeStoi(params.get("Volume"), 60), 0, 100);
  {
    QSignalBlocker blk(volume_slider);
    volume_slider->setValue(vol);
  }
  volume_val->setText(QString("%1%").arg(vol));

  refreshStatusChips();
}

void QuickShadeOverlay::openShade(bool animated) {
  refresh();
  open_state = true;
  if (parentWidget()) {
    setGeometry(parentWidget()->rect());
  }
  layoutSheet();
  const int x = sheet->x();
  const int sheet_h = sheet->height();
  show();
  raise();

  anim->stop();
  if (animated && width() > 0 && height() > 0) {
    sheet->move(x, -sheet_h);
    anim->setStartValue(QPoint(x, -sheet_h));
    anim->setEndValue(QPoint(x, 0));
    anim->start();
  } else {
    sheet->move(x, 0);
  }
}

void QuickShadeOverlay::closeShade(bool animated) {
  if (!open_state && !isVisible()) return;
  open_state = false;
  anim->stop();
  const int x = sheet->x();
  const int sheet_h = sheet->height();
  if (animated && isVisible() && sheet_h > 0) {
    anim->setStartValue(sheet->pos());
    anim->setEndValue(QPoint(x, -sheet_h));
    anim->start();
  } else {
    hide();
  }
}

void QuickShadeOverlay::mousePressEvent(QMouseEvent *event) {
  drag_start = event->pos();
  dragging = true;
  if (!sheet->geometry().contains(event->pos())) {
    closeShade(true);
    dragging = false;
  }
  event->accept();
}

void QuickShadeOverlay::mouseReleaseEvent(QMouseEvent *event) {
  if (dragging) {
    dragging = false;
    const int dy = event->pos().y() - drag_start.y();
    const int dx = event->pos().x() - drag_start.x();
    if (dy <= -40 && std::abs(dy) > std::abs(dx)) {
      closeShade(true);
    }
  }
  event->accept();
}

// ---- HomeWindow (full-bleed ambidextrous container, zero side rail) --------

HomeWindow::HomeWindow(QWidget *parent) : QWidget(parent) {
  slayout = new QStackedLayout(this);
  slayout->setContentsMargins(0, 0, 0, 0);

  home = new OffroadHome(this);
  QObject::connect(home, &OffroadHome::openSettings, this, &HomeWindow::openSettings);
  QObject::connect(home, &OffroadHome::openQuickShade, this, [this]() { openQuickShade(true); });
  slayout->addWidget(home);

  onroad = new OnroadWindow(this);
  onroad->installEventFilter(this);
  slayout->addWidget(onroad);

  body = new BodyWindow(this);
  slayout->addWidget(body);

  quick_shade = new QuickShadeOverlay(this);
  QObject::connect(quick_shade, &QuickShadeOverlay::openSettings, this, &HomeWindow::openSettings);

  setAttribute(Qt::WA_NoSystemBackground);
  QObject::connect(uiState(), &UIState::uiUpdate, this, &HomeWindow::updateState);
  QObject::connect(uiState(), &UIState::offroadTransition, this, &HomeWindow::offroadTransition);
}

void HomeWindow::setHomePage(int index) {
  if (home) home->setHomePage(index);
}

void HomeWindow::openQuickShade(bool animated) {
  if (quick_shade) {
    quick_shade->setGeometry(rect());
    quick_shade->openShade(animated);
  }
}

void HomeWindow::closeQuickShade(bool animated) {
  if (quick_shade) {
    quick_shade->closeShade(animated);
  }
}

void HomeWindow::resizeEvent(QResizeEvent *event) {
  QWidget::resizeEvent(event);
  if (quick_shade) {
    quick_shade->setGeometry(rect());
  }
}

void HomeWindow::updateState(const UIState &s) {
  const SubMaster &sm = *(s.sm);

  // switch to the generic robot UI
  if (onroad->isVisible() && !body->isEnabled() && sm["carParams"].getCarParams().getNotCar()) {
    body->setEnabled(true);
    slayout->setCurrentWidget(body);
  }
}

void HomeWindow::offroadTransition(bool offroad) {
  body->setEnabled(false);
  closeQuickShade(false);
  if (offroad) {
    slayout->setCurrentWidget(home);
  } else {
    slayout->setCurrentWidget(onroad);
  }
}

bool HomeWindow::eventFilter(QObject *obj, QEvent *event) {
  if (obj == onroad && onroad->isVisible()) {
    if (event->type() == QEvent::MouseButtonPress) {
      auto *me = static_cast<QMouseEvent *>(event);
      onroad_swipe_start = me->pos();
      onroad_swipe_tracking = true;
    } else if (event->type() == QEvent::MouseButtonRelease && onroad_swipe_tracking) {
      onroad_swipe_tracking = false;
      auto *me = static_cast<QMouseEvent *>(event);
      const int dx = me->pos().x() - onroad_swipe_start.x();
      const int dy = me->pos().y() - onroad_swipe_start.y();
      if (onroad_swipe_start.y() <= 110 && dy >= 52 && std::abs(dy) > 1.4 * std::abs(dx)) {
        openQuickShade(true);
        return true;
      }
      if (onroad_swipe_start.y() >= height() - 110 && dy <= -52 && std::abs(dy) > 1.4 * std::abs(dx)) {
        if (quick_shade->isVisible()) {
          closeQuickShade(true);
        } else {
          emit openSettings(0, "");
        }
        return true;
      }
      if (!theme::isWide(width()) && std::abs(dx) >= 84 && std::abs(dx) > 1.6 * std::abs(dy)) {
        Params p;
        p.putBool("BEVWidgetEnabled", !p.getBool("BEVWidgetEnabled"));
        return true;
      }
    }
  }
  return QWidget::eventFilter(obj, event);
}

void HomeWindow::mouseDoubleClickEvent(QMouseEvent *e) {
  const SubMaster &sm = *(uiState()->sm);
  if (sm["carParams"].getCarParams().getNotCar()) {
    if (onroad->isVisible()) {
      slayout->setCurrentWidget(body);
    } else if (body->isVisible()) {
      slayout->setCurrentWidget(onroad);
    }
    closeQuickShade(false);
  }
  QWidget::mouseDoubleClickEvent(e);
}

// ---- OffroadHome (full-width ambidextrous, Android/iPhone slide + swipe) ---

OffroadHome::OffroadHome(QWidget *parent) : QFrame(parent) {
  const bool wide = theme::isWide(deviceScreenSize().width());
  auto *main_layout = new QVBoxLayout(this);
  main_layout->setContentsMargins(wide ? 28 : 20, 8, wide ? 28 : 20, 6);
  main_layout->setSpacing(8);

  // Band 1: Quiet centered Android/iPhone top pull-down pill (swipe down or tap -> Quick Controls)
  auto *top_pull_row = new QHBoxLayout();
  top_pull_row->setContentsMargins(0, 0, 0, 0);
  top_pull_row->addStretch(1);

  auto *shade_pull_btn = new QPushButton(this);
  shade_pull_btn->setFixedSize(64, 16);
  shade_pull_btn->setCursor(Qt::PointingHandCursor);
  shade_pull_btn->setStyleSheet(QString(R"(
    QPushButton {
      background: transparent;
      border: none;
      border-bottom: 5px solid %1;
      border-radius: 2px;
      margin-bottom: 5px;
    }
    QPushButton:pressed { border-bottom-color: %2; }
  )").arg(theme::BORDER.name(), theme::PRIMARY.name()));
  QObject::connect(shade_pull_btn, &QPushButton::clicked, this, &OffroadHome::openQuickShade);
  top_pull_row->addWidget(shade_pull_btn);
  top_pull_row->addStretch(1);
  main_layout->addLayout(top_pull_row);

  // Band 2: Symmetric accessory & thermal status line
  auto *status_bar = new QHBoxLayout();
  status_bar->setContentsMargins(0, 0, 0, 0);
  status_bar->setSpacing(10);

  phone_pill = new QPushButton(tr("NavPilot not paired"), this);
  radar_pill = new QPushButton(tr("CornerPilot not installed"), this);
  obd_pill = new QPushButton(tr("OBD2 not installed"), this);
  for (QPushButton *pill : {phone_pill, radar_pill, obd_pill}) {
    pill->setFixedHeight(wide ? 42 : 38);
    pill->setCursor(Qt::PointingHandCursor);
    QObject::connect(pill, &QPushButton::clicked, this, [this]() { emit openSettings(0, "BluetoothPanel"); });
    status_bar->addWidget(pill);
  }

  status_bar->addStretch(1);

  temp_pill = new QLabel(tr("Temp OK"), this);
  temp_pill->setFixedHeight(wide ? 42 : 38);
  temp_pill->setAlignment(Qt::AlignCenter);
  temp_pill->setStyleSheet(QString(
      "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
      "border-radius: 12px; padding: 0 14px; font-size: %4px; font-weight: 600; }")
      .arg(theme::SURFACE.name(), theme::TEXT_SECONDARY.name(), theme::BORDER.name())
      .arg(wide ? 16 : 15));
  status_bar->addWidget(temp_pill);

  update_notif = new QPushButton(tr("UPDATE"), this);
  update_notif->setVisible(false);
  update_notif->setStyleSheet(theme::controlStyle(theme::Control::PRIMARY));
  QObject::connect(update_notif, &QPushButton::clicked, this, [this]() { center_layout->setCurrentIndex(1); });
  status_bar->addWidget(update_notif);

  alert_notif = new QPushButton(this);
  alert_notif->setVisible(false);
  alert_notif->setStyleSheet(theme::controlStyle(theme::Control::DANGER));
  QObject::connect(alert_notif, &QPushButton::clicked, this, [this]() { center_layout->setCurrentIndex(2); });
  status_bar->addWidget(alert_notif);

  date = new ElidedLabel(this);
  date->setStyleSheet(QString("color: %1; font-size: 17px; font-weight: 500; background: transparent;")
                          .arg(theme::TEXT_SECONDARY.name()));
  status_bar->addWidget(date);

  main_layout->addLayout(status_bar);

  // Band 3: Center stack (swipeable Home pages / update alert / offroad alerts)
  center_layout = new QStackedLayout();
  home_pages = new QStackedWidget(this);

  // ---- Page 0: Home Overview (symmetric, zero side rail) ----
  auto *page0 = new QWidget(home_pages);
  {
    // Hero card shared by 01M and 02M
    auto *hero_card = new QFrame(page0);
    hero_card->setObjectName("HeroCard");
    hero_card->setStyleSheet(QString(
        "#HeroCard { background-color: %1; border: 1px solid %2; border-radius: 14px; }")
        .arg(theme::SURFACE.name(), theme::BORDER.name()));
    auto *hero_layout = new QVBoxLayout(hero_card);
    hero_layout->setContentsMargins(wide ? 26 : 22, wide ? 24 : 14, wide ? 26 : 22, wide ? 22 : 14);
    hero_layout->setSpacing(wide ? 16 : 8);

    auto *hero_head = new QHBoxLayout();
    hero_status = new QLabel(tr("Ready to Drive"), hero_card);
    hero_status->setStyleSheet(QString("font-size: %1px; font-weight: 700; color: %2; background: transparent;")
                                   .arg(wide ? 34 : 26)
                                   .arg(theme::TEXT_PRIMARY.name()));
    hero_head->addWidget(hero_status, 1);

    version = new ElidedLabel(hero_card);
    version->setStyleSheet(QString("color: %1; font-size: %2px; font-weight: 500; background: transparent;")
                               .arg(theme::TEXT_MUTED.name())
                               .arg(wide ? 16 : 15));
    hero_head->addWidget(version, 0, Qt::AlignRight | Qt::AlignVCenter);
    hero_layout->addLayout(hero_head);

    hero_sub = new QLabel(
        tr("All systems ready. Control modes and settings here or from NavPilot."),
        hero_card);
    hero_sub->setWordWrap(true);
    hero_sub->setStyleSheet(QString("font-size: %1px; color: %2; background: transparent;")
                                .arg(wide ? 18 : 16)
                                .arg(theme::TEXT_SECONDARY.name()));
    hero_layout->addWidget(hero_sub);

    auto *drive_mode = new DriveModeButton(hero_card);
    QObject::connect(drive_mode, &DriveModeButton::openSettings, this, &OffroadHome::openSettings);
    hero_layout->addWidget(drive_mode);

    auto *stats = new DriveStats(page0);
    auto *setup_widget = new SetupWidget(page0);
    QObject::connect(setup_widget, &SetupWidget::openSettings, this, &OffroadHome::openSettings);

    if (wide) {
      // 02M (1600x600): balanced 3-column wide row (Trip | Ready Hero | NavPilot)
      auto *quick_row = new QHBoxLayout();
      quick_row->setSpacing(12);

      auto *sensors_btn = new QPushButton(tr("Surround Sensors"), hero_card);
      sensors_btn->setMinimumHeight(58);
      sensors_btn->setStyleSheet(theme::controlStyle(theme::Control::SECONDARY) +
                                 "QPushButton { font-size: 19px; padding: 0 14px; }");
      QObject::connect(sensors_btn, &QPushButton::clicked, this, [this]() { setHomePage(1); });
      quick_row->addWidget(sensors_btn, 1);

      auto *settings_btn = new QPushButton(tr("All Settings"), hero_card);
      settings_btn->setMinimumHeight(58);
      settings_btn->setStyleSheet(theme::controlStyle(theme::Control::SECONDARY) +
                                  "QPushButton { font-size: 19px; padding: 0 14px; }");
      QObject::connect(settings_btn, &QPushButton::clicked, this, [this]() { emit openSettings(0, ""); });
      quick_row->addWidget(settings_btn, 1);
      hero_layout->addLayout(quick_row);

      hero_layout->addStretch(1);
      auto *gesture_hint = new QLabel(
          tr("Pair NavPilot, CornerPilot, or an OBD2 dongle anytime in Settings."), hero_card);
      gesture_hint->setWordWrap(true);
      gesture_hint->setStyleSheet(QString("font-size: 16px; color: %1; background: transparent;")
                                      .arg(theme::TEXT_MUTED.name()));
      hero_layout->addWidget(gesture_hint);

      auto *wide_row = new QHBoxLayout(page0);
      wide_row->setContentsMargins(0, 0, 0, 0);
      wide_row->setSpacing(20);
      wide_row->addWidget(stats, 4);
      wide_row->addWidget(hero_card, 5);
      wide_row->addWidget(setup_widget, 4);
    } else {
      // 01M (1024x600): Hero card across full width + symmetric 50/50 Trip & NavPilot cards below
      auto *col = new QVBoxLayout(page0);
      col->setContentsMargins(0, 0, 0, 0);
      col->setSpacing(12);
      col->addWidget(hero_card, 0);

      auto *bottom_row = new QHBoxLayout();
      bottom_row->setContentsMargins(0, 0, 0, 0);
      bottom_row->setSpacing(14);
      bottom_row->addWidget(stats, 1);
      bottom_row->addWidget(setup_widget, 1);
      col->addLayout(bottom_row, 1);
    }
  }
  home_pages->addWidget(page0);

  // ---- Page 1: Surround Sensors & Quick Shortcuts (swipe left from Home) ----
  auto *page1 = new QWidget(home_pages);
  {
    auto *row = new QHBoxLayout(page1);
    row->setContentsMargins(0, 0, 0, 0);
    row->setSpacing(wide ? 20 : 14);

    // Left card: 4-Corner Radar + Rear & Rear Blind-Spot Cameras (no forward side cameras)
    auto *sensors_card = new QFrame(page1);
    sensors_card->setObjectName("SensorsCard");
    sensors_card->setStyleSheet(QString(
        "#SensorsCard { background-color: %1; border: 1px solid %2; border-radius: 14px; }")
        .arg(theme::SURFACE.name(), theme::BORDER.name()));
    auto *sl = new QVBoxLayout(sensors_card);
    sl->setContentsMargins(22, 18, 22, 18);
    sl->setSpacing(12);

    auto *stitle = new QLabel(tr("Surround Sensors"), sensors_card);
    stitle->setStyleSheet(QString("font-size: 24px; font-weight: 700; color: %1; background: transparent;")
                              .arg(theme::TEXT_PRIMARY.name()));
    sl->addWidget(stitle);

    sensor_summary = new QLabel(
        tr("CornerPilot sensors and rear blind-spot left/right cameras assist lane changes."),
        sensors_card);
    sensor_summary->setWordWrap(true);
    sensor_summary->setStyleSheet(QString("font-size: 16px; color: %1; background: transparent;")
                                      .arg(theme::TEXT_SECONDARY.name()));
    sl->addWidget(sensor_summary);

    auto *radar_grid = new QGridLayout();
    radar_grid->setSpacing(10);
    const std::array<QString, 4> corners = {tr("Front Left"), tr("Front Right"), tr("Rear Left"), tr("Rear Right")};
    for (int i = 0; i < 4; ++i) {
      auto *badge = new QLabel(sensors_card);
      badge->setAlignment(Qt::AlignCenter);
      badge->setMinimumHeight(74);
      badge->setWordWrap(true);
      styleCornerBadge(badge, corners[i], tr("Not installed"), "neutral");
      corner_badges[i] = badge;
      radar_grid->addWidget(badge, i / 2, i % 2);
    }
    sl->addLayout(radar_grid, 1);

    auto *cam_row = new QHBoxLayout();
    cam_row->setSpacing(8);
    const std::array<QString, 3> cam_labels = wide
        ? std::array<QString, 3>{tr("Rear Camera"), tr("Rear Blind-Spot Left"), tr("Rear Blind-Spot Right")}
        : std::array<QString, 3>{tr("Rear Camera"), tr("Blind-Spot Left"), tr("Blind-Spot Right")};
    for (const QString &cam_lbl : cam_labels) {
      auto *chip = new QLabel(cam_lbl, sensors_card);
      chip->setAlignment(Qt::AlignCenter);
      chip->setFixedHeight(40);
      chip->setStyleSheet(QString(
          "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
          "border-radius: 10px; padding: 0 8px; font-size: 14px; font-weight: 600; }")
          .arg(theme::SURFACE_ELEVATED.name(), theme::TEXT_SECONDARY.name(), theme::BORDER.name()));
      cam_row->addWidget(chip, 1);
    }
    sl->addLayout(cam_row);
    row->addWidget(sensors_card, wide ? 6 : 1);

    // Right card: Direct Shortcuts (1-tap access from either seat)
    auto *actions_card = new QFrame(page1);
    actions_card->setObjectName("ShortcutsCard");
    actions_card->setStyleSheet(QString(
        "#ShortcutsCard { background-color: %1; border: 1px solid %2; border-radius: 14px; }")
        .arg(theme::SURFACE.name(), theme::BORDER.name()));
    auto *al = new QVBoxLayout(actions_card);
    al->setContentsMargins(22, 18, 22, 18);
    al->setSpacing(12);

    auto *atitle = new QLabel(tr("Quick Shortcuts"), actions_card);
    atitle->setStyleSheet(QString("font-size: %1px; font-weight: 700; color: %2; background: transparent;")
                              .arg(wide ? 26 : 24)
                              .arg(theme::TEXT_PRIMARY.name()));
    al->addWidget(atitle);

    auto *asub = new QLabel(
        tr("Everything here can also be operated from NavPilot without reaching the windshield."),
        actions_card);
    asub->setWordWrap(true);
    asub->setStyleSheet(QString("font-size: %1px; color: %2; background: transparent;")
                            .arg(wide ? 17 : 16)
                            .arg(theme::TEXT_SECONDARY.name()));
    al->addWidget(asub);

    auto addShortcut = [&](const QString &label, const QString &panel, theme::Control kind) {
      auto *b = new QPushButton(label, actions_card);
      b->setMinimumHeight(wide ? 62 : 58);
      b->setStyleSheet(theme::controlStyle(kind) +
                       QString("QPushButton { font-size: %1px; padding: 0 14px; }").arg(wide ? 21 : 19));
      QObject::connect(b, &QPushButton::clicked, this, [this, panel]() { emit openSettings(0, panel); });
      al->addWidget(b);
    };
    addShortcut(tr("Pair NavPilot, CornerPilot && OBD2"), "BluetoothPanel", theme::Control::PRIMARY);
    addShortcut(tr("Driving && Speed Controls"), "DrivingPanel", theme::Control::SECONDARY);
    if (wide) {
      addShortcut(tr("Safety && Blind-Spot Alerts"), "SafetyPanel", theme::Control::SECONDARY);
      addShortcut(tr("Display && Wide Glance Card"), "DisplayPanel", theme::Control::SECONDARY);
    } else {
      addShortcut(tr("Display && Brightness"), "DisplayPanel", theme::Control::SECONDARY);
    }
    al->addStretch(1);
    row->addWidget(actions_card, wide ? 5 : 1);
  }
  home_pages->addWidget(page1);
  center_layout->addWidget(home_pages);

  // Update & offroad alert views
  update_widget = new UpdateAlert(this);
  QObject::connect(update_widget, &UpdateAlert::dismiss, this, [this]() { center_layout->setCurrentIndex(0); });
  center_layout->addWidget(update_widget);
  alerts_widget = new OffroadAlert(this);
  QObject::connect(alerts_widget, &OffroadAlert::dismiss, this, [this]() { center_layout->setCurrentIndex(0); });
  center_layout->addWidget(alerts_widget);

  main_layout->addLayout(center_layout, 1);

  // Band 4: Clean centered iOS/Android page dots + bottom home indicator pill (tap or swipe up -> Settings)
  auto *bottom_col = new QVBoxLayout();
  bottom_col->setContentsMargins(0, 2, 0, 2);
  bottom_col->setSpacing(6);

  auto *dots_row = new QHBoxLayout();
  dots_row->setContentsMargins(0, 0, 0, 0);
  dots_row->setSpacing(8);
  dots_row->addStretch(1);
  for (int i = 0; i < 2; ++i) {
    auto *dot = new QPushButton(this);
    dot->setFixedHeight(8);
    dot->setCursor(Qt::PointingHandCursor);
    QObject::connect(dot, &QPushButton::clicked, this, [this, i]() { setHomePage(i); });
    page_dots[i] = dot;
    dots_row->addWidget(dot);
  }
  dots_row->addStretch(1);
  bottom_col->addLayout(dots_row);

  auto *bar_row = new QHBoxLayout();
  bar_row->setContentsMargins(0, 0, 0, 0);
  bar_row->addStretch(1);
  auto *settings_bar_btn = new QPushButton(this);
  settings_bar_btn->setFixedSize(136, 18);
  settings_bar_btn->setCursor(Qt::PointingHandCursor);
  settings_bar_btn->setStyleSheet(QString(R"(
    QPushButton {
      background: transparent;
      border: none;
      border-bottom: 5px solid %1;
      border-radius: 2px;
      margin-bottom: 4px;
    }
    QPushButton:pressed { border-bottom-color: %2; }
  )").arg(theme::TEXT_MUTED.name(), theme::PRIMARY.name()));
  QObject::connect(settings_bar_btn, &QPushButton::clicked, this, [this]() { emit openSettings(0, ""); });
  bar_row->addWidget(settings_bar_btn);
  bar_row->addStretch(1);
  bottom_col->addLayout(bar_row);

  main_layout->addLayout(bottom_col);
  updatePageDots();

  // Track touch/mouse swipes across OffroadHome without stealing button clicks
  installEventFilter(this);
  home_pages->installEventFilter(this);
  page0->installEventFilter(this);
  page1->installEventFilter(this);

  status_watch = new ParamWatcher(this);
  status_watch->addParam("AccessoryStatus");
  QObject::connect(status_watch, &ParamWatcher::paramChanged, this, [this](const QString &, const QString &) {
    refreshAccessoryStatus();
  });

  timer = new QTimer(this);
  timer->callOnTimeout(this, &OffroadHome::refresh);

  setStyleSheet(QString(R"(
    * {
      color: %1;
    }
    OffroadHome {
      background-color: %2;
    }
  )").arg(theme::TEXT_PRIMARY.name(), theme::CANVAS.name()));

  refreshAccessoryStatus();
}

void OffroadHome::setHomePage(int index) {
  const int clamped = std::clamp(index, 0, home_pages->count() - 1);
  if (home_pages->currentIndex() != clamped) {
    home_pages->setCurrentIndex(clamped);
    updatePageDots();
  }
}

int OffroadHome::homePage() const {
  return home_pages ? home_pages->currentIndex() : 0;
}

void OffroadHome::updatePageDots() {
  const int cur = home_pages ? home_pages->currentIndex() : 0;
  for (int i = 0; i < 2; ++i) {
    if (!page_dots[i]) continue;
    const bool active = (i == cur);
    page_dots[i]->setFixedWidth(active ? 28 : 10);
    page_dots[i]->setStyleSheet(QString(
        "QPushButton { background-color: %1; border: none; border-radius: 5px; }")
        .arg(active ? theme::PRIMARY.name() : theme::BORDER.name()));
  }
}

bool OffroadHome::eventFilter(QObject *obj, QEvent *event) {
  if (event->type() == QEvent::MouseButtonPress) {
    auto *me = static_cast<QMouseEvent *>(event);
    auto *w = qobject_cast<QWidget *>(obj);
    swipe_start = w ? w->mapTo(this, me->pos()) : me->pos();
    swipe_tracking = true;
  } else if (event->type() == QEvent::MouseButtonRelease && swipe_tracking) {
    swipe_tracking = false;
    auto *me = static_cast<QMouseEvent *>(event);
    auto *w = qobject_cast<QWidget *>(obj);
    const QPoint end = w ? w->mapTo(this, me->pos()) : me->pos();
    const int dx = end.x() - swipe_start.x();
    const int dy = end.y() - swipe_start.y();
    if (dy >= 52 && std::abs(dy) > 1.4 * std::abs(dx)) {
      emit openQuickShade();
      return true;
    }
    if (dy <= -52 && std::abs(dy) > 1.4 * std::abs(dx)) {
      emit openSettings(0, "");
      return true;
    }
    if (std::abs(dx) >= 64 && std::abs(dx) > 1.5 * std::abs(dy)) {
      setHomePage(dx < 0 ? homePage() + 1 : homePage() - 1);
      return true;
    }
  }
  return QFrame::eventFilter(obj, event);
}

void OffroadHome::styleCornerBadge(QLabel *lbl, const QString &name, const QString &status, const QString &tone) {
  QString fg = theme::TEXT_MUTED.name();
  QString border = theme::BORDER.name();
  QString bg = theme::SURFACE_ELEVATED.name();
  QString icon = QString::fromUtf8("\u25CB ");
  if (tone == "good") {
    fg = theme::GOOD.name();
    border = theme::GOOD.name();
    bg = theme::SURFACE.name();
    icon = QString::fromUtf8("\u25CF ");
  } else if (tone == "warn") {
    fg = theme::WARNING.name();
    border = theme::WARNING.name();
    bg = theme::SURFACE.name();
    icon = QString::fromUtf8("? ");
  }
  lbl->setText(name + "\n" + icon + status);
  lbl->setStyleSheet(QString(
      "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
      "border-radius: 12px; padding: 8px; font-size: 16px; font-weight: 600; }")
      .arg(bg, fg, border));
}

void OffroadHome::styleStatusPill(QPushButton *pill, const QString &text, const QString &state) {
  QString bg = theme::SURFACE.name();
  QString fg = theme::TEXT_SECONDARY.name();
  QString border = theme::BORDER.name();
  QString dot = QString::fromUtf8("\u25CB ");

  if (state == "connected") {
    fg = theme::GOOD.name();
    border = theme::GOOD.name();
    dot = QString::fromUtf8("\u25CF ");
  } else if (state == "searching" || state == "no_data") {
    fg = theme::WARNING.name();
    border = theme::WARNING.name();
    dot = QString::fromUtf8("\u25D0 ");
  } else if (state == "blocked") {
    fg = theme::DANGER.name();
    border = theme::DANGER.name();
    dot = QString::fromUtf8("\u25B2 ");
  }

  pill->setText(dot + text);
  pill->setStyleSheet(QString(
      "QPushButton { background-color: %1; color: %2; border: 1px solid %3; "
      "border-radius: 12px; padding: 0 12px; font-size: 15px; font-weight: 600; }"
      "QPushButton:pressed { background-color: %4; }")
      .arg(bg, fg, border, theme::SURFACE_PRESSED.name()));
}

void OffroadHome::refreshAccessoryStatus() {
  const std::string raw = params.get("AccessoryStatus");
  QString phone_label = tr("NavPilot not paired"), phone_state = "not_paired";
  QString radar_label = tr("CornerPilot not installed"), radar_state = "not_installed";
  QString obd_label = tr("OBD2 not installed"), obd_state = "not_installed";
  QJsonObject corners_obj;

  if (!raw.empty()) {
    const QJsonObject root = QJsonDocument::fromJson(QByteArray::fromStdString(raw)).object();
    if (root.contains("phone")) {
      const QJsonObject o = root["phone"].toObject();
      if (!o["label"].toString().isEmpty()) phone_label = o["label"].toString();
      if (!o["state"].toString().isEmpty()) phone_state = o["state"].toString();
    }
    if (root.contains("radar")) {
      const QJsonObject o = root["radar"].toObject();
      if (!o["label"].toString().isEmpty()) radar_label = o["label"].toString();
      if (!o["state"].toString().isEmpty()) radar_state = o["state"].toString();
      corners_obj = o["corners"].toObject();
    }
    if (root.contains("obd2")) {
      const QJsonObject o = root["obd2"].toObject();
      if (!o["label"].toString().isEmpty()) obd_label = o["label"].toString();
      if (!o["state"].toString().isEmpty()) obd_state = o["state"].toString();
    }
  } else if (params.getBool("NavPilotPaired")) {
    phone_label = tr("NavPilot searching");
    phone_state = "searching";
  }

  styleStatusPill(phone_pill, phone_label, phone_state);
  styleStatusPill(radar_pill, radar_label, radar_state);
  styleStatusPill(obd_pill, obd_label, obd_state);

  static const std::array<std::pair<const char *, const char *>, 4> kCorners = {{
      {"FL", "Front Left"}, {"FR", "Front Right"}, {"RL", "Rear Left"}, {"RR", "Rear Right"},
  }};
  for (int i = 0; i < 4; ++i) {
    if (!corner_badges[i]) continue;
    const QString st = corners_obj[kCorners[i].first].toString("not_installed");
    if (st == "ok" || st == "connected") {
      styleCornerBadge(corner_badges[i], tr(kCorners[i].second), tr("Connected"), "good");
    } else if (st == "silent" || st == "searching") {
      styleCornerBadge(corner_badges[i], tr(kCorners[i].second), tr("Silent"), "warn");
    } else {
      styleCornerBadge(corner_badges[i], tr(kCorners[i].second), tr("Not installed"), "neutral");
    }
  }
}

void OffroadHome::showEvent(QShowEvent *event) {
  refresh();
  timer->start(10 * 1000);
  QFrame::showEvent(event);
}

void OffroadHome::hideEvent(QHideEvent *event) {
  timer->stop();
  QFrame::hideEvent(event);
}

void OffroadHome::refresh() {
  refreshAccessoryStatus();

  date->setText(QLocale().toString(QDateTime::currentDateTime(), "ddd, MMM d"));
  date->setVisible(util::system_time_valid());

  version->setText(getBrand() + " " + QString::fromStdString(params.get("UpdaterCurrentDescription")));

  const auto ts = (*uiState()->sm)["deviceState"].getDeviceState().getThermalStatus();
  if (ts == cereal::DeviceState::ThermalStatus::GREEN) {
    temp_pill->setText(tr("Temp OK"));
    temp_pill->setStyleSheet(QString(
        "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
        "border-radius: 12px; padding: 0 14px; font-size: 15px; font-weight: 600; }")
        .arg(theme::SURFACE.name(), theme::GOOD.name(), theme::GOOD.name()));
  } else if (ts == cereal::DeviceState::ThermalStatus::YELLOW) {
    temp_pill->setText(tr("Temp Warm"));
    temp_pill->setStyleSheet(QString(
        "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
        "border-radius: 12px; padding: 0 14px; font-size: 15px; font-weight: 600; }")
        .arg(theme::SURFACE.name(), theme::WARNING.name(), theme::WARNING.name()));
  } else {
    temp_pill->setText(tr("Temp High"));
    temp_pill->setStyleSheet(QString(
        "QLabel { background-color: %1; color: %2; border: 1px solid %3; "
        "border-radius: 12px; padding: 0 14px; font-size: 15px; font-weight: 600; }")
        .arg(theme::SURFACE.name(), theme::DANGER.name(), theme::DANGER.name()));
  }

  bool updateAvailable = update_widget->refresh();
  int alerts = alerts_widget->refresh();

  int idx = center_layout->currentIndex();
  if (!updateAvailable && !alerts) {
    idx = 0;
  } else if (updateAvailable && (!update_notif->isVisible() || (!alerts && idx == 2))) {
    idx = 1;
  } else if (alerts && (!alert_notif->isVisible() || (!updateAvailable && idx == 1))) {
    idx = 2;
  }
  center_layout->setCurrentIndex(idx);

  update_notif->setVisible(updateAvailable);
  alert_notif->setVisible(alerts);
  if (alerts) {
    alert_notif->setText(QString::number(alerts) + (alerts > 1 ? tr(" ALERTS") : tr(" ALERT")));
  }
}

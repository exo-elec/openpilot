#include <cassert>
#include <cmath>
#include <string>
#include <tuple>
#include <vector>

#include <algorithm>

#include <QDateTime>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QMouseEvent>
#include <QPainter>
#include <QNetworkInterface>
#include <QDebug>
#include <QEvent>

#include "common/watchdog.h"
#include "common/util.h"
#include "selfdrive/ui/qt/network/networking.h"
#include "selfdrive/ui/qt/offroad/settings.h"
#include "selfdrive/ui/qt/theme.h"
#include "selfdrive/ui/qt/qt_window.h"
#include "selfdrive/ui/qt/widgets/scrollview.h"
#include "selfdrive/ui/qt/offroad/exopilot_panel.h"
#include "selfdrive/ui/qt/widgets/bluetooth.h"
#include "selfdrive/ui/qt/network/bluetooth_manager.h"

TogglesPanel::TogglesPanel(SettingsWindow *parent) : ListWidget(parent) {
  // Settings -> Driving. Top: the three choices a driver actually makes;
  // then steering & lane change and speed (ExoPilotPanel::DRIVING).
  auto enable = new ParamControl("OpenpilotEnabledToggle", tr("Enable ExoPilot"),
      tr("Adaptive cruise control and lane keep assist. Pay attention at all times."),
      "../assets/icons/chffr_wheel.png", this);
  enable->setDescription(enable->getDescription() + tr(" Changing this setting will restart ExoPilot if the car is powered on."));
  QObject::connect(uiState(), &UIState::engagedChanged, [enable](bool engaged) { enable->setEnabled(!engaged); });
  QObject::connect(enable, &ParamControl::toggleFlipped, [=](bool) { params.putBool("OnroadCycleRequested", true); });
  addItem(enable);
  toggles["OpenpilotEnabledToggle"] = enable;

  // Drive Mode replaces openpilot's Experimental mode: DLON picks ACC (rule)
  // or E2E (AI), or switches between them (Dynamic). See DLON.md.
  if (params.get("DlonMode").empty()) params.put("DlonMode", "2");
  drive_mode_setting = new ButtonParamControl("DlonMode", tr("Drive Mode"),
      tr("Highway (Rule): rule-based cruise, best for open roads.\n"
         "Urban (AI): the driving model controls speed, stops for lights.\n"
         "Dynamic: switches between them automatically (recommended)."),
      "../assets/icons/speed_limit.png",
      {tr("Highway (Rule)"), tr("Urban (AI)"), tr("Dynamic")});
  addItem(drive_mode_setting);

  long_personality_setting = new ButtonParamControl("LongitudinalPersonality", tr("Driver Personality"),
      tr("How closely ExoPilot follows lead cars. Standard recommended. "
         "Also changeable while driving: tap the round button at the top right."),
      "../assets/icons/speed_limit.png",
      {tr("Aggressive"), tr("Standard"), tr("Relaxed")});
  addItem(long_personality_setting);

  auto doa = new ParamControl("DisengageOnAccelerator", tr("Disengage on Accelerator"),
      tr("Pressing the accelerator will disengage ExoPilot."),
      "../assets/icons/disengage_on_accelerator.svg", this);
  addItem(doa);
  toggles["DisengageOnAccelerator"] = doa;

  addItem(new ExoPilotPanel(parent, ExoPilotPanel::DRIVING));

  QObject::connect(uiState(), &UIState::uiUpdate, this, &TogglesPanel::updateState);
}

void TogglesPanel::updateState(const UIState &s) {
  const SubMaster &sm = *(s.sm);

  if (sm.updated("selfdriveState")) {
    auto personality = sm["selfdriveState"].getSelfdriveState().getPersonality();
    if (personality != s.scene.personality && s.scene.started && isVisible()) {
      long_personality_setting->setCheckedButton(static_cast<int>(personality));
    }
    uiState()->scene.personality = personality;
  }
}

void TogglesPanel::expandToggleDescription(const QString &param) {
  if (auto it = toggles.find(param.toStdString()); it != toggles.end()) it->second->showDescription();
}

void TogglesPanel::scrollToToggle(const QString &param) {
  if (auto it = toggles.find(param.toStdString()); it != toggles.end()) {
    auto scroll_area = qobject_cast<QScrollArea*>(parent()->parent());
    if (scroll_area) {
      scroll_area->ensureWidgetVisible(it->second);
    }
  }
}

void TogglesPanel::showEvent(QShowEvent *event) {
  updateToggles();
}

void TogglesPanel::updateToggles() {
  // Drive Mode and personality only act with ExoPilot longitudinal control.
  auto cp_bytes = params.get("CarParamsPersistent");
  if (!cp_bytes.empty()) {
    AlignedBuffer aligned_buf;
    capnp::FlatArrayMessageReader cmsg(aligned_buf.align(cp_bytes.data(), cp_bytes.size()));
    cereal::CarParams::Reader CP = cmsg.getRoot<cereal::CarParams>();
    const bool has_long = hasLongitudinalControl(CP);
    drive_mode_setting->setEnabled(has_long);
    long_personality_setting->setEnabled(has_long);
  }
}

DevicePanel::DevicePanel(SettingsWindow *parent) : ListWidget(parent) {
  setSpacing(50);
  // Only the last 6 characters: enough to tell devices apart on screen.
  auto tail6 = [](const QString &id) { return id.size() > 6 ? QString::fromUtf8("…") + id.right(6) : id; };
  auto dongle = new LabelControl(tr("Dongle ID"), tail6(getDongleId().value_or(tr("N/A"))),
      tr("This device's identity for logs and uploads."));
  // 8 quick taps anywhere on this row reveal the Advanced page.
  dongle->installEventFilter(this);
  for (auto *child : dongle->findChildren<QWidget *>()) child->installEventFilter(this);
  addItem(dongle);
  addItem(new LabelControl(tr("Serial"), tail6(QString::fromStdString(params.get("HardwareSerial"))),
      tr("The board's hardware serial number.")));

  // Network: refreshed every 2 s while the page is open.
  wifiLbl = new LabelControl(tr("Wi-Fi Signal"), "");
  ipLbl = new LabelControl(tr("IP Address"), "");
  addItem(wifiLbl);
  addItem(ipLbl);
  net_timer = new QTimer(this);
  connect(net_timer, &QTimer::timeout, this, &DevicePanel::updateNetworkInfo);

  // Vehicle (type, RHD) and calibration status
  addItem(new ExoPilotPanel(parent, ExoPilotPanel::DEVICE_VEHICLE));

  resetCalibBtn = new ButtonControl(tr("Reset Calibration"), tr("RESET"), "");
  connect(resetCalibBtn, &ButtonControl::showDescriptionEvent, this, &DevicePanel::updateCalibDescription);
  connect(resetCalibBtn, &ButtonControl::clicked, [&]() {
    if (!uiState()->engaged()) {
      if (ConfirmationDialog::confirm(tr("Are you sure you want to reset calibration? Factory camera intrinsics are kept."), tr("Reset"), this)) {
        // Check engaged again in case it changed while the dialog was open
        if (!uiState()->engaged()) {
          params.remove("CalibrationParams");
          params.remove("CameraCalibrationParams");
          params.remove("LiveTorqueParameters");
          params.remove("LiveParameters");
          params.remove("LiveParametersV2");
          params.remove("LiveDelay");
          params.putBool("OnroadCycleRequested", true);
          updateCalibDescription();
        }
      }
    } else {
      ConfirmationDialog::alert(tr("Disengage to Reset Calibration"), this);
    }
  });
  addItem(resetCalibBtn);

  // Software: one branch per product, so only check / download / install.
  addItem(settingsSection(tr("Software")));
  addItem(new SoftwarePanel(this));

  addOfflineMaps();

  // Phone, recording, language, power
  addItem(new ExoPilotPanel(parent, ExoPilotPanel::DEVICE_SYSTEM));

  auto retrainingBtn = new ButtonControl(tr("Review Training Guide"), tr("REVIEW"), "");
  connect(retrainingBtn, &ButtonControl::clicked, [=]() {
    if (ConfirmationDialog::confirm(tr("Are you sure you want to review the training guide?"), tr("Review"), this)) {
      emit reviewTrainingGuide();
    }
  });
  addItem(retrainingBtn);

  auto translateBtn = new ButtonControl(tr("Change Language"), tr("CHANGE"), "");
  connect(translateBtn, &ButtonControl::clicked, [=]() {
    QMap<QString, QString> langs = getSupportedLanguages();
    QString selection = MultiOptionDialog::getSelection(tr("Select a language"), langs.keys(), langs.key(uiState()->language), this);
    if (!selection.isEmpty()) {
      // Sync Language (2-letter TTS code) with UI language selection.
      // Mapping: main_xx[-YY] → 2-letter code; zh-CHS/CHT both → "zh"
      static const QMap<QString, QString> langToApp = {
        {"main_en", "en"}, {"main_de", "de"}, {"main_fr", "fr"},
        {"main_pt-BR", "pt"}, {"main_es", "es"}, {"main_tr", "tr"},
        {"main_ar", "ar"}, {"main_nl", "nl"}, {"main_pl", "pl"},
        {"main_zh-CHS", "zh"}, {"main_zh-CHT", "zh"},
        {"main_ja", "ja"}, {"main_ko", "ko"}, {"main_th", "th"},
      };
      QString langFile = langs[selection];
      QString appLang = langToApp.value(langFile, "en");
      params.put("Language", appLang.toStdString());
      params.put("LanguageSetting", langFile.toStdString());
      qApp->exit(18);
      watchdog_kick(0);
    }
  });
  addItem(translateBtn);

  QObject::connect(uiState(), &UIState::offroadTransition, [=](bool offroad) {
    for (auto btn : {retrainingBtn, translateBtn, mapRegionBtn, mapDownloadBtn}) {
      if (btn) btn->setEnabled(offroad);
    }
  });

  // power buttons
  QHBoxLayout *power_layout = new QHBoxLayout();
  power_layout->setSpacing(30);

  QPushButton *reboot_btn = new QPushButton(tr("Reboot"));
  reboot_btn->setObjectName("reboot_btn");
  power_layout->addWidget(reboot_btn);
  QObject::connect(reboot_btn, &QPushButton::clicked, this, &DevicePanel::reboot);

  QPushButton *poweroff_btn = new QPushButton(tr("Power Off"));
  poweroff_btn->setObjectName("poweroff_btn");
  power_layout->addWidget(poweroff_btn);
  QObject::connect(poweroff_btn, &QPushButton::clicked, this, &DevicePanel::poweroff);

  if (!Hardware::PC()) {
    connect(uiState(), &UIState::offroadTransition, poweroff_btn, &QPushButton::setVisible);
  }

  reboot_btn->setStyleSheet(theme::controlStyle(theme::Control::SECONDARY));
  poweroff_btn->setStyleSheet(theme::controlStyle(theme::Control::DANGER));
  addItem(power_layout);
}

bool DevicePanel::eventFilter(QObject *obj, QEvent *event) {
  // Fast taps arrive as press / double-click alternately, and a press on the
  // value label propagates to the row as well: count each tap once.
  if (event->type() == QEvent::MouseButtonPress || event->type() == QEvent::MouseButtonDblClick) {
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    if (now - last_tap_ms >= 40) {
      dongle_taps = (now - last_tap_ms <= 600) ? dongle_taps + 1 : 1;  // continuous taps only
      last_tap_ms = now;
      if (dongle_taps >= 8) {
        dongle_taps = 0;
        emit advancedUnlocked();
      }
    }
  }
  return ListWidget::eventFilter(obj, event);
}

void DevicePanel::showEvent(QShowEvent *event) {
  updateNetworkInfo();
  net_timer->start(2000);
  ListWidget::showEvent(event);
}

void DevicePanel::hideEvent(QHideEvent *event) {
  net_timer->stop();
  ListWidget::hideEvent(event);
}

void DevicePanel::updateNetworkInfo() {
  // IPv4 of the first interface that is up: Wi-Fi first, then Ethernet.
  QString ip;
  for (const QString &name : {QString("wlan0"), QString("eth0")}) {
    const QNetworkInterface iface = QNetworkInterface::interfaceFromName(name);
    if (!iface.isValid() || !(iface.flags() & QNetworkInterface::IsUp)) continue;
    for (const QNetworkAddressEntry &e : iface.addressEntries()) {
      if (e.ip().protocol() == QAbstractSocket::IPv4Protocol) { ip = e.ip().toString(); break; }
    }
    if (!ip.isEmpty()) break;
  }
  ipLbl->setText(ip.isEmpty() ? tr("not connected") : ip);

  // /proc/net/wireless: "wlan0: 0000   5.  -44.  -91. ..." (link, level dBm, noise).
  // The RTL8822CE's "link" column is not a 0-70 quality, so use the level:
  // -100 dBm -> 0 %, -50 dBm or better -> 100 %.
  QString signal = tr("not connected");
  QFile f("/proc/net/wireless");
  if (f.open(QIODevice::ReadOnly | QIODevice::Text)) {
    for (const QString &line : QString(f.readAll()).split('\n')) {
      const QStringList cols = line.simplified().split(' ');
      if (cols.size() >= 4 && cols[0] == "wlan0:") {
        const int dbm = int(cols[3].toFloat());
        const int quality = std::clamp(2 * (dbm + 100), 0, 100);
        const QString word = quality >= 70 ? tr("excellent") : quality >= 50 ? tr("good") : quality >= 30 ? tr("fair") : tr("weak");
        signal = tr("%1% %2 (%3 dBm)").arg(quality).arg(word).arg(dbm);
      }
    }
  }
  wifiLbl->setText(signal);
}

// Offline maps: OSM extracts for Valhalla routing and the onroad map.
// The UI only records the request (MapDownloadRequest); the tile manager
// downloads/builds and reports progress in MapStatus.
void DevicePanel::addOfflineMaps() {
  static const QMap<QString, QString> regions = {
    {tr("Thailand"), "thailand"}, {tr("Malaysia / Singapore"), "malaysia-singapore"},
    {tr("Japan"), "japan"}, {tr("South Korea"), "south-korea"}, {tr("Taiwan"), "taiwan"},
  };
  addItem(settingsSection(tr("Offline Maps")));

  mapRegionBtn = new ButtonControl(tr("Map Region"), tr("CHANGE"),
      tr("Region used for offline routing, speed limits and the map view."));
  connect(mapRegionBtn, &ButtonControl::clicked, [=]() {
    const QString cur = regions.key(QString::fromStdString(params.get("MapRegion")));
    const QString sel = MultiOptionDialog::getSelection(tr("Select a map region"), regions.keys(), cur, this);
    if (!sel.isEmpty()) {
      params.put("MapRegion", regions[sel].toStdString());
      updateMapStatus();
    }
  });
  addItem(mapRegionBtn);

  mapDownloadBtn = new ButtonControl(tr("Map Data"), tr("DOWNLOAD"),
      tr("Downloads the region's OpenStreetMap data and builds the offline routing tiles. "
         "Large download; Wi-Fi recommended."));
  connect(mapDownloadBtn, &ButtonControl::clicked, [=]() {
    params.put("MapDownloadRequest", params.get("MapRegion"));
    params.put("MapStatus", "requested");
    updateMapStatus();
  });
  addItem(mapDownloadBtn);

  addItem(new ParamControl("AutoTileEnabled", tr("Keep Maps Updated"),
      tr("Refresh the region's map data automatically when it is out of date."), "", this));
  addItem(new ParamControl("AutoTileWifiOnly", tr("Map Updates on Wi-Fi Only"), "", "", this));

  auto watch = new ParamWatcher(this);
  watch->addParam("MapStatus");
  connect(watch, &ParamWatcher::paramChanged, [=](const QString &, const QString &) { updateMapStatus(); });
  updateMapStatus();
}

void DevicePanel::updateMapStatus() {
  static const QMap<QString, QString> names = {
    {"thailand", tr("Thailand")}, {"malaysia-singapore", tr("Malaysia / Singapore")},
    {"japan", tr("Japan")}, {"south-korea", tr("South Korea")}, {"taiwan", tr("Taiwan")},
  };
  QString region = QString::fromStdString(params.get("MapRegion"));
  if (region.isEmpty()) {
    region = "thailand";
    params.put("MapRegion", region.toStdString());
  }
  mapRegionBtn->setValue(names.value(region, region));
  const QString status = QString::fromStdString(params.get("MapStatus"));
  mapDownloadBtn->setValue(status.isEmpty() ? tr("not downloaded") : status);
}

void DevicePanel::updateCalibDescription() {
  QString desc = tr("ExoPilot requires the device to be mounted within 4° left or right and within 5° up or 9° down.");
  std::string calib_bytes = params.get("CalibrationParams");
  if (!calib_bytes.empty()) {
    try {
      AlignedBuffer aligned_buf;
      capnp::FlatArrayMessageReader cmsg(aligned_buf.align(calib_bytes.data(), calib_bytes.size()));
      auto calib = cmsg.getRoot<cereal::Event>().getLiveCalibration();
      if (calib.getCalStatus() != cereal::LiveCalibrationData::Status::UNCALIBRATED) {
        double pitch = calib.getRpyCalib()[1] * (180 / M_PI);
        double yaw = calib.getRpyCalib()[2] * (180 / M_PI);
        desc += tr(" Your device is pointed %1° %2 and %3° %4.")
                    .arg(QString::number(std::abs(pitch), 'g', 1), pitch > 0 ? tr("down") : tr("up"),
                         QString::number(std::abs(yaw), 'g', 1), yaw > 0 ? tr("left") : tr("right"));
      }
    } catch (kj::Exception) {
      qInfo() << "invalid CalibrationParams";
    }
  }

  int lag_perc = 0;
  std::string lag_bytes = params.get("LiveDelay");
  if (!lag_bytes.empty()) {
    try {
      AlignedBuffer aligned_buf;
      capnp::FlatArrayMessageReader cmsg(aligned_buf.align(lag_bytes.data(), lag_bytes.size()));
      lag_perc = cmsg.getRoot<cereal::Event>().getLiveDelay().getCalPerc();
    } catch (kj::Exception) {
      qInfo() << "invalid LiveDelay";
    }
  }
  if (lag_perc < 100) {
    desc += tr("\n\nSteering lag calibration is %1% complete.").arg(lag_perc);
  } else {
    desc += tr("\n\nSteering lag calibration is complete.");
  }

  std::string torque_bytes = params.get("LiveTorqueParameters");
  if (!torque_bytes.empty()) {
    try {
      AlignedBuffer aligned_buf;
      capnp::FlatArrayMessageReader cmsg(aligned_buf.align(torque_bytes.data(), torque_bytes.size()));
      auto torque = cmsg.getRoot<cereal::Event>().getLiveTorqueParameters();
      // don't add for non-torque cars
      if (torque.getUseParams()) {
        int torque_perc = torque.getCalPerc();
        if (torque_perc < 100) {
          desc += tr(" Steering torque response calibration is %1% complete.").arg(torque_perc);
        } else {
          desc += tr(" Steering torque response calibration is complete.");
        }
      }
    } catch (kj::Exception) {
      qInfo() << "invalid LiveTorqueParameters";
    }
  }

  desc += "\n\n";
  desc += tr("Calibration resets rarely needed. Will restart ExoPilot if car is on.");
  resetCalibBtn->setDescription(desc);
}

void DevicePanel::reboot() {
  if (!uiState()->engaged()) {
    if (ConfirmationDialog::confirm(tr("Are you sure you want to reboot?"), tr("Reboot"), this)) {
      // Check engaged again in case it changed while the dialog was open
      if (!uiState()->engaged()) {
        params.putBool("DoReboot", true);
      }
    }
  } else {
    ConfirmationDialog::alert(tr("Disengage to Reboot"), this);
  }
}

void DevicePanel::poweroff() {
  if (!uiState()->engaged()) {
    if (ConfirmationDialog::confirm(tr("Are you sure you want to power off?"), tr("Power Off"), this)) {
      // Check engaged again in case it changed while the dialog was open
      if (!uiState()->engaged()) {
        params.putBool("DoShutdown", true);
      }
    }
  } else {
    ConfirmationDialog::alert(tr("Disengage to Power Off"), this);
  }
}

// ---- SettingsCategoryRow (Android / iOS style Settings list row) -----------

SettingsCategoryRow::SettingsCategoryRow(const QString &glyph, const QString &title,
                                         const QString &subtitle, QWidget *parent)
    : QPushButton(title, parent), glyph_(glyph), subtitle_(subtitle) {
  const bool wide = theme::isWide(deviceScreenSize().width());
  setFixedHeight(wide ? 116 : 74);
  setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
  setCursor(Qt::PointingHandCursor);
  setCheckable(true);
}

void SettingsCategoryRow::setSubtitle(const QString &subtitle) {
  if (subtitle_ != subtitle) {
    subtitle_ = subtitle;
    update();
  }
}

void SettingsCategoryRow::paintEvent(QPaintEvent *event) {
  Q_UNUSED(event);
  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);
  p.setRenderHint(QPainter::TextAntialiasing);

  const bool wide = height() >= 100;
  const QRect r = rect().adjusted(2, 2, -2, -2);
  p.setPen(Qt::NoPen);
  p.setBrush(isDown() ? theme::SURFACE_PRESSED : theme::SURFACE);
  p.drawRoundedRect(r, 12, 12);

  // Left icon badge (rounded square in soft lavender-tinted elevated surface)
  const int icon_sz = wide ? 56 : 46;
  const QRect icon_r(r.left() + (wide ? 22 : 18), r.center().y() - icon_sz / 2, icon_sz, icon_sz);
  p.setBrush(theme::SURFACE_ELEVATED);
  p.drawRoundedRect(icon_r, 14, 14);

  p.setPen(theme::PRIMARY);
  p.setFont(theme::inter(wide ? 26 : 22, QFont::DemiBold));
  p.drawText(icon_r, Qt::AlignCenter, glyph_);

  // Title + 1-line live subtitle, vertically centered inside row
  const int tx = icon_r.right() + (wide ? 20 : 18);
  const int tw = std::max(80, r.right() - tx - 48);
  const int title_h = wide ? 32 : 28;
  const int sub_h = wide ? 24 : 22;
  const int block_top = r.center().y() - (title_h + sub_h + 2) / 2;

  p.setPen(theme::TEXT_PRIMARY);
  p.setFont(theme::inter(wide ? 24 : 21, QFont::DemiBold));
  p.drawText(QRect(tx, block_top, tw, title_h), Qt::AlignLeft | Qt::AlignVCenter, text());

  p.setPen(theme::TEXT_MUTED);
  p.setFont(theme::inter(wide ? 17 : 15, QFont::Normal));
  p.drawText(QRect(tx, block_top + title_h + 2, tw, sub_h), Qt::AlignLeft | Qt::AlignVCenter, subtitle_);

  // Right disclosure chevron (standard Android / iOS drill-down affordance)
  p.setPen(theme::TEXT_MUTED);
  p.setFont(theme::inter(wide ? 32 : 28, QFont::Normal));
  p.drawText(QRect(r.right() - 44, r.top(), 32, r.height()), Qt::AlignCenter, QString::fromUtf8("\u203A"));
}

void SettingsWindow::showEvent(QShowEvent *event) {
  refreshCategorySubtitles();
  QFrame::showEvent(event);
}

void SettingsWindow::showRootList() {
  refreshCategorySubtitles();
  if (view_stack) {
    view_stack->setCurrentIndex(0);
  }
}

void SettingsWindow::openPanelIndex(int index) {
  if (!panel_widget || index < 0 || index >= panel_widget->count()) return;
  panel_widget->setCurrentIndex(index);
  if (index < nav_btns->buttons().size()) {
    nav_btns->buttons()[index]->setChecked(true);
    if (detail_title) {
      detail_title->setText(nav_btns->buttons()[index]->text());
    }
  }
  if (view_stack) {
    view_stack->setCurrentIndex(1);
  }
}

void SettingsWindow::setCurrentPanel(int index, const QString &param) {
  refreshCategorySubtitles();
  if (param.isEmpty() && index == 0) {
    showRootList();
    return;
  }

  if (!param.isEmpty()) {
    if (param.endsWith("Panel")) {
      QString panelName = param;
      panelName.chop(5);  // Remove "Panel" suffix

      for (int i = 0; i < nav_btns->buttons().size(); i++) {
        if (nav_btns->buttons()[i]->text() == tr(panelName.toStdString().c_str())) {
          index = i;
          break;
        }
      }
    } else {
      for (int i = 0; i < nav_btns->buttons().size(); i++) {
        if (nav_btns->buttons()[i]->text() == tr("Driving")) {
          index = i;
          break;
        }
      }
      emit expandToggleDescription(param);
      emit scrollToToggle(param);
    }
  }

  openPanelIndex(index);
}

void SettingsWindow::unlockAdvanced() {
  if (!advanced_btn) return;
  advanced_btn->setVisible(true);  // until the UI restarts
  openPanelIndex(nav_btns->buttons().size() - 1);
}

void SettingsWindow::refreshCategorySubtitles() {
  if (category_rows.size() < 6) return;
  Params p;

  // Driving summary
  const std::string dm = p.get("DlonMode");
  const QString dm_txt = (dm == "0") ? tr("Highway") : (dm == "1" ? tr("Urban") : tr("Dynamic"));
  category_rows[3]->setSubtitle(tr("Drive Mode: %1 · Steering, lane change & speed").arg(dm_txt));

  // Bluetooth / accessories summary
  const std::string acc = p.get("AccessoryStatus");
  if (!acc.empty()) {
    const QJsonObject root = QJsonDocument::fromJson(QByteArray::fromStdString(acc)).object();
    const QString ph = root["phone"].toObject()["label"].toString(tr("NavPilot not paired"));
    const QString rd = root["radar"].toObject()["label"].toString(tr("CornerPilot not installed"));
    const QString obd = root["obd2"].toObject()["label"].toString(tr("OBD2 not installed"));
    category_rows[2]->setSubtitle(ph + QString::fromUtf8(" · ") + rd + QString::fromUtf8(" · ") + obd);
  } else {
    category_rows[2]->setSubtitle(tr("NavPilot, CornerPilot & OBD2 pairing"));
  }

  // Display summary
  const std::string bri = p.get("UIBrightness");
  const QString bri_txt = (bri.empty() || bri == "0") ? tr("Auto") : QString("%1%").arg(QString::fromStdString(bri));
  category_rows[5]->setSubtitle(tr("Brightness: %1 · Units & driving view").arg(bri_txt));
}

bool SettingsWindow::eventFilter(QObject *obj, QEvent *event) {
  if (obj == header_handle) {
    if (event->type() == QEvent::MouseButtonPress) {
      swipe_start = static_cast<QMouseEvent *>(event)->pos();
      header_swipe_tracking = true;
    } else if (event->type() == QEvent::MouseButtonRelease && header_swipe_tracking) {
      header_swipe_tracking = false;
      const QPoint end = static_cast<QMouseEvent *>(event)->pos();
      if (end.y() - swipe_start.y() >= 40) {
        emit closeSettings();
        return true;
      }
    }
    return QFrame::eventFilter(obj, event);
  }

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
    // Bottom home bar swipe UP -> close Settings back to Home (Android/iPhone gesture)
    if (swipe_start.y() >= height() - 96 && dy <= -44 && std::abs(dy) > 1.4 * std::abs(dx)) {
      emit closeSettings();
      return true;
    }
    // Horizontal swipe RIGHT inside a detail page -> pop back to Settings root list (Android/iPhone Back gesture)
    if (view_stack && view_stack->currentIndex() == 1 && dx >= 76 && std::abs(dx) > 1.8 * std::abs(dy)) {
      showRootList();
      return true;
    }
  }
  return QFrame::eventFilter(obj, event);
}

SettingsWindow::SettingsWindow(QWidget *parent) : QFrame(parent) {
  const bool wide = theme::isWide(deviceScreenSize().width());

  // Quiet top drag pill (swipe down or tap -> close Settings)
  header_handle = new QWidget(this);
  header_handle->setFixedHeight(20);
  header_handle->installEventFilter(this);
  auto *handle_layout = new QHBoxLayout(header_handle);
  handle_layout->setContentsMargins(0, 6, 0, 2);
  auto *grab_btn = new QPushButton(header_handle);
  grab_btn->setFixedSize(64, 5);
  grab_btn->setCursor(Qt::PointingHandCursor);
  grab_btn->setStyleSheet(QString("QPushButton { background-color: %1; border: none; border-radius: 2px; }")
                              .arg(theme::BORDER.name()));
  QObject::connect(grab_btn, &QPushButton::clicked, this, &SettingsWindow::closeSettings);
  handle_layout->addStretch(1);
  handle_layout->addWidget(grab_btn);
  handle_layout->addStretch(1);

  // setup sub-panels
  DevicePanel *device = new DevicePanel(this);
  QObject::connect(device, &DevicePanel::reviewTrainingGuide, this, &SettingsWindow::reviewTrainingGuide);
  QObject::connect(device, &DevicePanel::advancedUnlocked, this, &SettingsWindow::unlockAdvanced);

  TogglesPanel *toggles = new TogglesPanel(this);
  QObject::connect(this, &SettingsWindow::expandToggleDescription, toggles, &TogglesPanel::expandToggleDescription);
  QObject::connect(this, &SettingsWindow::scrollToToggle, toggles, &TogglesPanel::scrollToToggle);

  auto networking = new Networking(this);
  auto bt_manager = new BluetoothManager(this);
  auto bluetooth_ui = new BluetoothUI(this, bt_manager);

  struct PanelEntry {
    QString glyph;
    QString name;
    QString subtitle;
    QWidget *panel;
  };
  QList<PanelEntry> entries = {
    {QString::fromUtf8("\u2699"), tr("Device"), tr("Calibration, offline maps, software & power"), device},
    {QString::fromUtf8("\u25CE"), tr("WiFi"), tr("Wireless network & hotspot"), networking},
    {QString::fromUtf8("\u21C4"), tr("Bluetooth"), tr("NavPilot, CornerPilot & OBD2 pairing"), bluetooth_ui},
    {QString::fromUtf8("\u25B6"), tr("Driving"), tr("Drive mode, steering, lane change & speed"), toggles},
    {QString::fromUtf8("\u25B3"), tr("Safety"), tr("Collision alerts, blind-spot & recording"), new ExoPilotPanel(this, ExoPilotPanel::SAFETY)},
    {QString::fromUtf8("\u2600"), tr("Display"), tr("Brightness, units & driving view"), new ExoPilotPanel(this, ExoPilotPanel::DISPLAY)},
    {QString::fromUtf8("\u2692"), tr("Advanced"), tr("Engineering & sensor tuning"), new ExoPilotPanel(this, ExoPilotPanel::ADVANCED)},
  };

  view_stack = new QStackedWidget(this);
  view_stack->setObjectName("SettingsViewStack");

  // ---- View 0: Android Settings Root List (zero left/right tabs, zero top tabs!) ----
  auto *root_page = new QWidget(view_stack);
  auto *root_vbox = new QVBoxLayout(root_page);
  root_vbox->setContentsMargins(28, 4, 28, 8);
  root_vbox->setSpacing(wide ? 14 : 10);

  auto *root_title_row = new QHBoxLayout();
  root_title_row->setContentsMargins(6, 0, 6, 4);
  auto *root_title = new QLabel(tr("Settings"), root_page);
  root_title->setStyleSheet(QString("font-size: %1px; font-weight: 700; color: %2; background: transparent;")
                                .arg(wide ? 32 : 28)
                                .arg(theme::TEXT_PRIMARY.name()));
  root_title_row->addWidget(root_title);
  root_title_row->addStretch(1);
  root_vbox->addLayout(root_title_row);

  auto makeListCard = [&](QWidget *parent_w) {
    auto *card = new QFrame(parent_w);
    card->setObjectName("SettingsListCard");
    card->setStyleSheet(QString(
        "#SettingsListCard { background-color: %1; border: 1px solid %2; border-radius: 16px; }")
        .arg(theme::SURFACE.name(), theme::BORDER.name()));
    auto *lay = new QVBoxLayout(card);
    lay->setContentsMargins(10, 8, 10, 8);
    lay->setSpacing(0);
    return std::make_pair(card, lay);
  };

  QWidget *root_container = nullptr;
  QVBoxLayout *left_col_layout = nullptr;
  QVBoxLayout *right_col_layout = nullptr;
  QVBoxLayout *wide_outer_layout = nullptr;
  if (wide) {
    // 02M (1600x600): clean 2-column x 3-row Android Tablet / Automotive Settings grid (zero wasted gutters)
    root_container = new QWidget(root_page);
    root_container->setStyleSheet("background: transparent;");
    wide_outer_layout = new QVBoxLayout(root_container);
    wide_outer_layout->setContentsMargins(0, 0, 0, 0);
    wide_outer_layout->setSpacing(14);

    auto *cols_row = new QHBoxLayout();
    cols_row->setContentsMargins(0, 0, 0, 0);
    cols_row->setSpacing(20);
    auto [left_card, l_lay] = makeListCard(root_container);
    auto [right_card, r_lay] = makeListCard(root_container);
    left_col_layout = l_lay;
    right_col_layout = r_lay;
    cols_row->addWidget(left_card, 1);
    cols_row->addWidget(right_card, 1);
    wide_outer_layout->addLayout(cols_row);
  } else {
    auto [list_card, l_lay] = makeListCard(root_page);
    root_container = list_card;
    left_col_layout = l_lay;
  }

  // ---- View 1: Detail Subpage (Android/iPhone Back header + full-height panel) ----
  auto *detail_page = new QWidget(view_stack);
  auto *detail_vbox = new QVBoxLayout(detail_page);
  detail_vbox->setContentsMargins(wide ? 84 : 0, 0, wide ? 84 : 0, 0);
  detail_vbox->setSpacing(8);

  auto *detail_bar = new QHBoxLayout();
  detail_bar->setContentsMargins(4, 0, 4, 0);
  auto *back_btn = new QPushButton(QString::fromUtf8("\u2039  ") + tr("Settings"), detail_page);
  back_btn->setFixedHeight(wide ? 52 : 48);
  back_btn->setCursor(Qt::PointingHandCursor);
  back_btn->setStyleSheet(QString(R"(
    QPushButton {
      background-color: %1;
      color: %2;
      border: 1px solid %3;
      border-radius: 12px;
      padding: 0 20px;
      font-size: %5px;
      font-weight: 600;
    }
    QPushButton:pressed { background-color: %4; }
  )").arg(theme::SURFACE.name(), theme::PRIMARY.name(), theme::BORDER.name(),
          theme::SURFACE_PRESSED.name()).arg(wide ? 20 : 19));
  QObject::connect(back_btn, &QPushButton::clicked, this, &SettingsWindow::showRootList);
  detail_bar->addWidget(back_btn, 0, Qt::AlignLeft | Qt::AlignVCenter);

  detail_title = new QLabel(tr("Device"), detail_page);
  detail_title->setAlignment(Qt::AlignCenter);
  detail_title->setStyleSheet(QString("font-size: %1px; font-weight: 700; color: %2; background: transparent;")
                                  .arg(wide ? 26 : 24)
                                  .arg(theme::TEXT_PRIMARY.name()));
  detail_bar->addWidget(detail_title, 1);

  // Symmetric spacer matching Back button width so title stays dead-center for both LHD & RHD
  auto *right_spacer = new QWidget(detail_page);
  right_spacer->setFixedWidth(wide ? 148 : 136);
  detail_bar->addWidget(right_spacer, 0);
  detail_vbox->addLayout(detail_bar);

  auto *panel_card = new QFrame(detail_page);
  panel_card->setObjectName("SettingsPanelCard");
  panel_card->setStyleSheet(QString(
      "#SettingsPanelCard { background-color: %1; border: 1px solid %2; border-radius: 16px; }")
      .arg(theme::SURFACE.name(), theme::BORDER.name()));
  auto *panel_card_layout = new QVBoxLayout(panel_card);
  panel_card_layout->setContentsMargins(2, 2, 2, 2);
  panel_card_layout->setSpacing(0);

  panel_widget = new QStackedWidget(panel_card);
  panel_widget->setObjectName("SettingsPanelStack");
  panel_card_layout->addWidget(panel_widget);
  detail_vbox->addWidget(panel_card, 1);

  nav_btns = new QButtonGroup(this);
  int idx = 0;
  for (const auto &entry : entries) {
    QWidget *row_parent = root_container;
    auto *row = new SettingsCategoryRow(entry.glyph, entry.name, entry.subtitle, row_parent);
    nav_btns->addButton(row, idx);
    category_rows.append(row);

    auto addRowWithDivider = [&](QVBoxLayout *target_lay, bool need_sep) {
      if (need_sep) {
        auto *sep = new QFrame(row_parent);
        sep->setFrameShape(QFrame::NoFrame);
        sep->setFixedHeight(1);
        sep->setStyleSheet(QString("border: none; background-color: %1; margin: 0 22px;").arg(theme::BORDER.name()));
        target_lay->addWidget(sep);
      }
      target_lay->addWidget(row);
    };

    if (wide) {
      if (entry.name == tr("Advanced")) {
        auto adv_pair = makeListCard(root_container);
        QFrame *adv_card = adv_pair.first;
        adv_pair.second->addWidget(row);
        adv_card->setVisible(false);
        wide_outer_layout->addWidget(adv_card);
        advanced_btn = row;
        QObject::connect(device, &DevicePanel::advancedUnlocked, adv_card, [adv_card]() { adv_card->setVisible(true); });
      } else if (idx < 3) {
        addRowWithDivider(left_col_layout, idx > 0);
      } else {
        addRowWithDivider(right_col_layout, idx > 3);
      }
    } else {
      addRowWithDivider(left_col_layout, idx > 0 && entry.name != tr("Advanced"));
      if (entry.name == tr("Advanced")) {
        advanced_btn = row;
        row->setVisible(false);
      }
    }

    const bool full_bleed = (entry.name == tr("WiFi") || entry.name == tr("Bluetooth"));
    const int lr_margin = wide ? (full_bleed ? 24 : 48) : (full_bleed ? 0 : 40);
    entry.panel->setContentsMargins(lr_margin, 22, lr_margin, 22);

    ScrollView *panel_frame = new ScrollView(entry.panel, panel_widget);
    // QScrollArea::setWidget() forces autoFillBackground(true) with Fusion Window grey;
    // reset AFTER setWidget() so Settings detail cards render on crisp theme::SURFACE white.
    entry.panel->setAutoFillBackground(false);
    QPalette ep = entry.panel->palette();
    ep.setColor(QPalette::Window, theme::SURFACE);
    entry.panel->setPalette(ep);
    panel_frame->setStyleSheet("ScrollView { background-color: transparent; border: none; }");
    panel_frame->viewport()->setAutoFillBackground(false);
    panel_frame->viewport()->setStyleSheet("background-color: transparent;");
    panel_frame->viewport()->installEventFilter(this);
    panel_widget->addWidget(panel_frame);

    QObject::connect(row, &QPushButton::clicked, this, [this, idx]() {
      openPanelIndex(idx);
    });
    ++idx;
  }

  auto *root_scroll = new ScrollView(root_container, root_page);
  root_container->setAutoFillBackground(false);
  root_scroll->setStyleSheet("ScrollView { background-color: transparent; border: none; }");
  root_scroll->viewport()->setAutoFillBackground(false);
  root_scroll->viewport()->setStyleSheet("background-color: transparent;");
  root_scroll->viewport()->installEventFilter(this);
  root_vbox->addWidget(root_scroll, 1);

  view_stack->addWidget(root_page);    // 0: Android Settings root list
  view_stack->addWidget(detail_page);  // 1: Selected section detail view
  view_stack->setCurrentIndex(0);

  // Clean centered iOS/Android bottom home indicator bar (swipe up or tap -> return Home)
  auto *done_row = new QHBoxLayout();
  done_row->setContentsMargins(0, 2, 0, 2);
  done_row->addStretch(1);
  auto *done_btn = new QPushButton(this);
  done_btn->setFixedSize(136, 18);
  done_btn->setCursor(Qt::PointingHandCursor);
  done_btn->setStyleSheet(QString(R"(
    QPushButton {
      background: transparent;
      border: none;
      border-bottom: 5px solid %1;
      border-radius: 2px;
      margin-bottom: 4px;
    }
    QPushButton:pressed { border-bottom-color: %2; }
  )").arg(theme::TEXT_MUTED.name(), theme::PRIMARY.name()));
  QObject::connect(done_btn, &QPushButton::clicked, this, &SettingsWindow::closeSettings);
  done_row->addWidget(done_btn);
  done_row->addStretch(1);

  auto *main_layout = new QVBoxLayout(this);
  main_layout->setContentsMargins(16, 4, 16, 6);
  main_layout->setSpacing(6);
  main_layout->addWidget(header_handle);
  main_layout->addWidget(view_stack, 1);
  main_layout->addLayout(done_row);

  installEventFilter(this);
  refreshCategorySubtitles();

  setStyleSheet(QString(R"(
    * {
      color: %1;
      font-size: 24px;
    }
    SettingsWindow {
      background-color: %2;
    }
    QStackedWidget#SettingsViewStack {
      background-color: transparent;
      border: none;
    }
    QStackedWidget#SettingsPanelStack {
      background-color: transparent;
      border: none;
    }
    ScrollView {
      background-color: transparent;
      border: none;
    }
  )").arg(theme::TEXT_PRIMARY.name(), theme::CANVAS.name()));
}

#include "selfdrive/ui/qt/widgets/bluetooth.h"

#include <algorithm>

#include <QHBoxLayout>
#include <QPainter>
#include <QPixmap>
#include <QTimer>

#include "selfdrive/ui/qt/theme.h"
#include "selfdrive/ui/qt/util.h"

// BluetoothDeviceButton implementation

BluetoothDeviceButton::BluetoothDeviceButton(const BluetoothDevice &device, QWidget *parent)
    : QPushButton(parent), device_(device) {
  setFlat(true);
  setMinimumHeight(84);
  setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Minimum);

  auto *root = new QHBoxLayout(this);
  root->setContentsMargins(20, 14, 20, 14);
  root->setSpacing(16);

  auto *text_col = new QVBoxLayout();
  text_col->setContentsMargins(0, 0, 0, 0);
  text_col->setSpacing(4);

  title_label_ = new QLabel(this);
  title_label_->setStyleSheet(QString("font-size: 22px; font-weight: 600; color: %1; background: transparent;")
                                  .arg(theme::TEXT_PRIMARY.name()));
  title_label_->setWordWrap(true);
  text_col->addWidget(title_label_);

  detail_label_ = new QLabel(this);
  detail_label_->setStyleSheet(QString("font-size: 16px; font-weight: 400; color: %1; background: transparent;")
                                   .arg(theme::TEXT_MUTED.name()));
  detail_label_->setWordWrap(true);
  text_col->addWidget(detail_label_);

  root->addLayout(text_col, 1);

  status_badge_ = new QLabel(this);
  status_badge_->setAlignment(Qt::AlignCenter);
  status_badge_->setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Fixed);
  root->addWidget(status_badge_, 0, Qt::AlignRight | Qt::AlignVCenter);

  updateText();

  QObject::connect(this, &QPushButton::clicked, [this]() {
    emit deviceClicked(device_);
  });
}

void BluetoothDeviceButton::updateDevice(const BluetoothDevice &device) {
  device_ = device;
  updateText();
}

QString BluetoothDeviceButton::getDeviceIcon() const {
  switch (device_.deviceType) {
    case DeviceType::PHONE:
      return tr("NAVPILOT");
    case DeviceType::COMPUTER:
      return tr("HOST");
    case DeviceType::OBD_ADAPTER:
      return tr("OBD-II");
    case DeviceType::NAVIGATION:
      return tr("NAV");
    default:
      return tr("BT");
  }
}

QString BluetoothDeviceButton::getDeviceTypeLabel() const {
  switch (device_.deviceType) {
    case DeviceType::PHONE:
      return tr("NavPilot Companion");
    case DeviceType::COMPUTER:
      return tr("Computer");
    case DeviceType::OBD_ADAPTER:
      return tr("OBD-II Adapter");
    case DeviceType::NAVIGATION:
      return tr("Navigation");
    default:
      return tr("Bluetooth Device");
  }
}

QString BluetoothDeviceButton::getSignalStrengthIcon() const {
  if (device_.rssi > -55) return tr("Strong");
  if (device_.rssi > -72) return tr("Good");
  if (device_.rssi > -85) return tr("Fair");
  return tr("Weak");
}

void BluetoothDeviceButton::updateText() {
  title_label_->setText(device_.name.isEmpty() ? device_.address : device_.name);
  detail_label_->setText(QString("%1 · %2 · %3 (%4 dBm)")
                             .arg(getDeviceIcon(),
                                  getDeviceTypeLabel(),
                                  getSignalStrengthIcon(),
                                  QString::number(device_.rssi)));

  QString badge_text = tr("Not Paired");
  QString badge_bg = theme::SURFACE_ELEVATED.name();
  QString badge_fg = theme::TEXT_SECONDARY.name();
  QString border_col = theme::BORDER.name();
  if (device_.connected) {
    badge_text = tr("Connected");
    badge_bg = theme::PRIMARY.name();
    badge_fg = theme::TEXT_ON_ACCENT.name();
    border_col = theme::PRIMARY.name();
  } else if (device_.paired) {
    badge_text = tr("Paired");
    badge_bg = theme::SURFACE_PRESSED.name();
    badge_fg = theme::TEXT_PRIMARY.name();
  }

  status_badge_->setText(badge_text);
  status_badge_->setStyleSheet(QString(
      "QLabel { font-size: 16px; font-weight: 600; color: %1; background-color: %2; "
      "border-radius: 8px; padding: 6px 14px; }")
      .arg(badge_fg, badge_bg));

  setStyleSheet(QString(R"(
    BluetoothDeviceButton {
      background-color: %2;
      border: 1px solid %1;
      border-radius: 12px;
    }
    BluetoothDeviceButton:pressed {
      background-color: %3;
    }
  )").arg(border_col, theme::SURFACE.name(), theme::SURFACE_PRESSED.name()));
}

// BluetoothUI implementation

BluetoothUI::BluetoothUI(QWidget *parent, BluetoothManager *manager)
    : QWidget(parent), bt_manager(manager) {
  main_layout = new QVBoxLayout(this);
  main_layout->setContentsMargins(24, 16, 24, 16);
  main_layout->setSpacing(12);

  device_buttons = new QButtonGroup(this);
  device_buttons->setExclusive(false);

  // Status labels (word-wrapped so long addresses/errors never clip horizontally)
  status_label = new QLabel(this);
  status_label->setWordWrap(true);
  status_label->setStyleSheet(QString("font-size: 20px; font-weight: 500; padding: 6px 4px; color: %1;")
                                  .arg(theme::TEXT_PRIMARY.name()));
  status_label->setVisible(false);
  main_layout->addWidget(status_label);

  scanning_label = new QLabel(tr("Scanning for devices..."), this);
  scanning_label->setWordWrap(true);
  scanning_label->setStyleSheet(QString("font-size: 18px; padding: 4px 4px; color: %1;")
                                    .arg(theme::TEXT_MUTED.name()));
  scanning_label->setVisible(false);
  main_layout->addWidget(scanning_label);

  // Connect signals
  QObject::connect(bt_manager, &BluetoothManager::devicesChanged, this, &BluetoothUI::refresh);
  QObject::connect(bt_manager, &BluetoothManager::scanningChanged, this, [this](bool scanning) {
    scanning_label->setVisible(scanning);
  });

  QObject::connect(bt_manager, &BluetoothManager::pairingSuccess, this, [this](const QString &address) {
    status_label->setStyleSheet(QString("font-size: 20px; font-weight: 600; padding: 6px 4px; color: %1;")
                                    .arg(theme::GOOD.name()));
    status_label->setText(tr("Paired with %1").arg(address));
    status_label->setVisible(true);
    QTimer::singleShot(3000, this, [this]() {
      status_label->clear();
      status_label->setVisible(false);
    });
  });

  QObject::connect(bt_manager, &BluetoothManager::pairingFailed, this, [this](const QString &address, const QString &error) {
    status_label->setStyleSheet(QString("font-size: 20px; font-weight: 600; padding: 6px 4px; color: %1;")
                                    .arg(theme::DANGER.name()));
    status_label->setText(tr("Failed to pair with %1: %2").arg(address, error));
    status_label->setVisible(true);
    QTimer::singleShot(5000, this, [this]() {
      status_label->clear();
      status_label->setVisible(false);
    });
  });

  refresh();
}

void BluetoothUI::refresh() {
  clearDeviceList();

  if (!bt_manager->isBluetoothAvailable()) {
    QLabel *no_bt = new QLabel(tr("NavPilot, CornerPilot & OBD2 radio not available"), this);
    no_bt->setWordWrap(true);
    no_bt->setStyleSheet(QString("font-size: 22px; font-weight: 500; color: %1; padding: 28px 16px;")
                             .arg(theme::TEXT_SECONDARY.name()));
    no_bt->setAlignment(Qt::AlignCenter);
    main_layout->addWidget(no_bt);
    return;
  }

  if (!bt_manager->isBluetoothPowered()) {
    QLabel *bt_off = new QLabel(tr("NavPilot, CornerPilot & OBD2 radio is turned off"), this);
    bt_off->setWordWrap(true);
    bt_off->setStyleSheet(QString("font-size: 22px; font-weight: 600; color: %1; padding: 28px 16px;")
                              .arg(theme::WARNING.name()));
    bt_off->setAlignment(Qt::AlignCenter);
    main_layout->addWidget(bt_off);
    return;
  }

  showDeviceCategories();
}

void BluetoothUI::showDeviceCategories() {
  // Group devices by ADAS function
  QList<BluetoothDevice> obdAdapters = bt_manager->getOBDAdapters();
  QList<BluetoothDevice> navDevices = bt_manager->getNavigationDevices();
  QList<BluetoothDevice> phones = bt_manager->getPhones();
  QList<BluetoothDevice> otherDevices;

  for (const auto &device : bt_manager->seenDevices) {
    if (device.deviceType != DeviceType::PHONE &&
        device.deviceType != DeviceType::OBD_ADAPTER &&
        device.deviceType != DeviceType::NAVIGATION) {
      otherDevices.append(device);
    }
  }

  std::sort(otherDevices.begin(), otherDevices.end(), compare_by_rssi);

  if (!phones.isEmpty()) {
    addDeviceCategory(tr("NAVPILOT"), phones);
  }

  if (!obdAdapters.isEmpty()) {
    addDeviceCategory(tr("OBD-II ADAPTERS"), obdAdapters);
  }

  if (!navDevices.isEmpty()) {
    addDeviceCategory(tr("NAVIGATION"), navDevices);
  }

  if (!otherDevices.isEmpty()) {
    addDeviceCategory(tr("OTHER DEVICES"), otherDevices);
  }

  if (bt_manager->seenDevices.isEmpty()) {
    QLabel *no_devices = new QLabel(
        tr("No accessories found yet.\n\nPut NavPilot, CornerPilot, or an OBD2 adapter into pairing mode to connect."),
        this);
    no_devices->setWordWrap(true);
    no_devices->setStyleSheet(QString("font-size: 20px; color: %1; padding: 28px 16px;").arg(theme::TEXT_MUTED.name()));
    no_devices->setAlignment(Qt::AlignCenter);
    main_layout->addWidget(no_devices);
  }
}

void BluetoothUI::addDeviceCategory(const QString &title, const QList<BluetoothDevice> &devices) {
  QLabel *category_label = new QLabel(title, this);
  QFont cf = category_label->font();
  cf.setPixelSize(15);
  cf.setWeight(QFont::DemiBold);
  cf.setLetterSpacing(QFont::AbsoluteSpacing, 2.0);
  category_label->setFont(cf);
  category_label->setStyleSheet(QString("padding: 12px 4px 4px 4px; color: %1;").arg(theme::TEXT_MUTED.name()));
  main_layout->addWidget(category_label);

  for (const auto &device : devices) {
    BluetoothDeviceButton *btn = new BluetoothDeviceButton(device, this);
    device_buttons->addButton(btn);
    main_layout->addWidget(btn);

    QObject::connect(btn, &BluetoothDeviceButton::deviceClicked, this, [this](const BluetoothDevice &device) {
      if (device.paired && device.connected) {
        bt_manager->disconnectDevice(device.address);
      } else if (device.paired) {
        bt_manager->connectDevice(device.address);
      } else {
        status_label->setStyleSheet(QString("font-size: 20px; font-weight: 500; padding: 6px 4px; color: %1;")
                                        .arg(theme::TEXT_PRIMARY.name()));
        status_label->setText(tr("Pairing with %1...").arg(device.name.isEmpty() ? device.address : device.name));
        status_label->setVisible(true);
        bt_manager->pairDevice(device.address);
      }
    });
  }
}

void BluetoothUI::clearDeviceList() {
  // Remove all device buttons
  for (auto *button : device_buttons->buttons()) {
    device_buttons->removeButton(button);
    main_layout->removeWidget(button);
    delete button;
  }

  // Remove all widgets except status and scanning labels
  while (main_layout->count() > 2) {
    QLayoutItem *item = main_layout->takeAt(2);
    if (item->widget()) {
      delete item->widget();
    }
    delete item;
  }
}

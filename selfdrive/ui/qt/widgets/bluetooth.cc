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
  title_label_->setStyleSheet("font-size: 22px; font-weight: 600; color: #e6ebea; background: transparent;");
  title_label_->setWordWrap(true);
  text_col->addWidget(title_label_);

  detail_label_ = new QLabel(this);
  detail_label_->setStyleSheet("font-size: 16px; font-weight: 400; color: #7c8b8d; background: transparent;");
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
      return tr("PHONE");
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
      return tr("Mobile Companion");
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
  QString badge_bg = "#131a1c";
  QString badge_fg = "#7c8b8d";
  QString border_col = "#2a3639";
  if (device_.connected) {
    badge_text = tr("Connected");
    badge_bg = "#2f7566";
    badge_fg = "#ffffff";
    border_col = "#2f7566";
  } else if (device_.paired) {
    badge_text = tr("Paired");
    badge_bg = "#2a3639";
    badge_fg = "#e6ebea";
  }

  status_badge_->setText(badge_text);
  status_badge_->setStyleSheet(QString(
      "QLabel { font-size: 16px; font-weight: 600; color: %1; background-color: %2; "
      "border-radius: 8px; padding: 6px 14px; }")
      .arg(badge_fg, badge_bg));

  setStyleSheet(QString(R"(
    BluetoothDeviceButton {
      background-color: #1d2629;
      border: 1px solid %1;
      border-radius: 12px;
    }
    BluetoothDeviceButton:pressed {
      background-color: #2a3639;
    }
  )").arg(border_col));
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
  status_label->setStyleSheet("font-size: 20px; font-weight: 500; padding: 6px 4px; color: #e6ebea;");
  status_label->setVisible(false);
  main_layout->addWidget(status_label);

  scanning_label = new QLabel(tr("Scanning for Bluetooth devices..."), this);
  scanning_label->setWordWrap(true);
  scanning_label->setStyleSheet("font-size: 18px; padding: 4px 4px; color: #7c8b8d;");
  scanning_label->setVisible(false);
  main_layout->addWidget(scanning_label);

  // Connect signals
  QObject::connect(bt_manager, &BluetoothManager::devicesChanged, this, &BluetoothUI::refresh);
  QObject::connect(bt_manager, &BluetoothManager::scanningChanged, this, [this](bool scanning) {
    scanning_label->setVisible(scanning);
  });

  QObject::connect(bt_manager, &BluetoothManager::pairingSuccess, this, [this](const QString &address) {
    status_label->setStyleSheet("font-size: 20px; font-weight: 500; padding: 6px 4px; color: #1b9ffa;");
    status_label->setText(tr("Paired with %1").arg(address));
    status_label->setVisible(true);
    QTimer::singleShot(3000, this, [this]() {
      status_label->clear();
      status_label->setVisible(false);
    });
  });

  QObject::connect(bt_manager, &BluetoothManager::pairingFailed, this, [this](const QString &address, const QString &error) {
    status_label->setStyleSheet("font-size: 20px; font-weight: 500; padding: 6px 4px; color: #c92231;");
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
    QLabel *no_bt = new QLabel(tr("Bluetooth adapter not found"), this);
    no_bt->setWordWrap(true);
    no_bt->setStyleSheet("font-size: 22px; font-weight: 500; color: #c92231; padding: 28px 16px;");
    no_bt->setAlignment(Qt::AlignCenter);
    main_layout->addWidget(no_bt);
    return;
  }

  if (!bt_manager->isBluetoothPowered()) {
    QLabel *bt_off = new QLabel(tr("Bluetooth is powered off"), this);
    bt_off->setWordWrap(true);
    bt_off->setStyleSheet("font-size: 22px; font-weight: 500; color: #ffc900; padding: 28px 16px;");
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
    addDeviceCategory(tr("MOBILE COMPANION"), phones);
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
        tr("No Bluetooth devices found.\n\nPut your phone or OBD-II adapter into pairing mode to connect."),
        this);
    no_devices->setWordWrap(true);
    no_devices->setStyleSheet("font-size: 20px; color: #7c8b8d; padding: 28px 16px;");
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
  category_label->setStyleSheet("padding: 12px 4px 4px 4px; color: #7c8b8d;");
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
        status_label->setStyleSheet("font-size: 20px; font-weight: 500; padding: 6px 4px; color: #e6ebea;");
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

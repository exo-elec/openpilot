#include "selfdrive/ui/qt/widgets/offroad_alerts.h"

#include <algorithm>
#include <string>
#include <vector>
#include <utility>

#include <QHBoxLayout>
#include <QJsonDocument>
#include <QJsonObject>

#include "common/util.h"
#include "selfdrive/ui/qt/theme.h"
#include "system/hardware/hw.h"
#include "selfdrive/ui/qt/widgets/scrollview.h"

AbstractAlert::AbstractAlert(bool hasRebootBtn, QWidget *parent) : QFrame(parent) {
  QVBoxLayout *main_layout = new QVBoxLayout(this);
  main_layout->setMargin(50);
  main_layout->setSpacing(30);

  QWidget *widget = new QWidget;
  scrollable_layout = new QVBoxLayout(widget);
  widget->setStyleSheet("background-color: transparent;");
  main_layout->addWidget(new ScrollView(widget));

  // bottom footer, dismiss + reboot buttons
  QHBoxLayout *footer_layout = new QHBoxLayout();
  main_layout->addLayout(footer_layout);

  QPushButton *dismiss_btn = new QPushButton(tr("Close"));
  dismiss_btn->setFixedSize(140, 45);
  footer_layout->addWidget(dismiss_btn, 0, Qt::AlignBottom | Qt::AlignLeft);
  QObject::connect(dismiss_btn, &QPushButton::clicked, this, &AbstractAlert::dismiss);

  action_btn = new QPushButton();
  action_btn->setVisible(false);
  action_btn->setFixedHeight(45);
  footer_layout->addWidget(action_btn, 0, Qt::AlignBottom | Qt::AlignRight);
  QObject::connect(action_btn, &QPushButton::clicked, [=]() {
    if (!alerts["Offroad_ExcessiveActuation"]->text().isEmpty()) {
      params.remove("Offroad_ExcessiveActuation");
    } else {
      params.putBool("SnoozeUpdate", true);
    }
  });
  QObject::connect(action_btn, &QPushButton::clicked, this, &AbstractAlert::dismiss);
  action_btn->setStyleSheet(theme::controlStyle(theme::Control::SECONDARY));

  if (hasRebootBtn) {
    QPushButton *rebootBtn = new QPushButton(tr("Reboot and Update"));
    rebootBtn->setMinimumHeight(52);
    rebootBtn->setStyleSheet(theme::controlStyle(theme::Control::PRIMARY));
    footer_layout->addWidget(rebootBtn, 0, Qt::AlignBottom | Qt::AlignRight);
    QObject::connect(rebootBtn, &QPushButton::clicked, [=]() { system("reboot"); });
  }

  setStyleSheet(QString(R"(
    * {
      font-size: 30px;
      color: %1;
    }
    QFrame {
      border-radius: 12px;
      background-color: %2;
      border: 1px solid %3;
    }
  )").arg(theme::TEXT_PRIMARY.name(), theme::SURFACE.name(), theme::BORDER.name()));
}

int OffroadAlert::refresh() {
  // build widgets for each offroad alert on first refresh
  if (alerts.empty()) {
    QString json = util::read_file("../selfdrived/alerts_offroad.json").c_str();
    QJsonObject obj = QJsonDocument::fromJson(json.toUtf8()).object();

    // descending sort labels by severity
    std::vector<std::pair<std::string, int>> sorted;
    for (auto it = obj.constBegin(); it != obj.constEnd(); ++it) {
      sorted.push_back({it.key().toStdString(), it.value()["severity"].toInt()});
    }
    std::sort(sorted.begin(), sorted.end(), [=](auto &l, auto &r) { return l.second > r.second; });

    for (auto &[key, severity] : sorted) {
      QLabel *l = new QLabel(this);
      alerts[key] = l;
      l->setMargin(60);
      l->setWordWrap(true);
      l->setStyleSheet(severity > 0
          ? QString("background-color: %1; color: %2; border-radius: 12px;").arg(theme::DANGER.name(), theme::TEXT_ON_ACCENT.name())
          : QString("background-color: %1; color: %2; border: 1px solid %3; border-radius: 12px;").arg(theme::SURFACE_ELEVATED.name(), theme::TEXT_PRIMARY.name(), theme::BORDER.name()));
      scrollable_layout->addWidget(l);
    }
    scrollable_layout->addStretch(1);
  }

  int alertCount = 0;
  for (const auto &[key, label] : alerts) {
    QString text;
    std::string bytes = params.get(key);
    if (bytes.size()) {
      auto doc_par = QJsonDocument::fromJson(bytes.c_str());
      text = tr(doc_par["text"].toString().toUtf8().data());
      auto extra = doc_par["extra"].toString();
      if (!extra.isEmpty()) {
        text = text.arg(extra);
      }
    }
    label->setText(text);
    label->setVisible(!text.isEmpty());
    alertCount += !text.isEmpty();
  }

  action_btn->setVisible(!alerts["Offroad_ExcessiveActuation"]->text().isEmpty() || !alerts["Offroad_ConnectivityNeeded"]->text().isEmpty());
  if (!alerts["Offroad_ExcessiveActuation"]->text().isEmpty()) {
    action_btn->setText(tr("Acknowledge Excessive Actuation"));
  } else {
    action_btn->setText(tr("Snooze Update"));
  }

  return alertCount;
}

UpdateAlert::UpdateAlert(QWidget *parent) : AbstractAlert(true, parent) {
  releaseNotes = new QLabel(this);
  releaseNotes->setWordWrap(true);
  releaseNotes->setAlignment(Qt::AlignTop);
  scrollable_layout->addWidget(releaseNotes);
}

bool UpdateAlert::refresh() {
  bool updateAvailable = params.getBool("UpdateAvailable");
  if (updateAvailable) {
    releaseNotes->setText(params.get("UpdaterNewReleaseNotes").c_str());
  }
  return updateAvailable;
}

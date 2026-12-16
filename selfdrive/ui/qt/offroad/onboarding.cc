#include "selfdrive/ui/qt/offroad/onboarding.h"

#include <string>

#include <QHBoxLayout>
#include <QLabel>
#include <QPainter>
#include <QTransform>
#include <QVBoxLayout>

#include "common/util.h"
#include "common/params.h"
#include "selfdrive/ui/qt/theme.h"
#include "selfdrive/ui/qt/util.h"
#include "selfdrive/ui/qt/widgets/input.h"

TrainingGuide::TrainingGuide(QWidget *parent) : QFrame(parent) {
  setAttribute(Qt::WA_OpaquePaintEvent);
}

void TrainingGuide::mouseReleaseEvent(QMouseEvent *e) {
  if (click_timer.elapsed() < 250) {
    return;
  }
  click_timer.restart();

  auto contains = [this](QRect r, const QPoint &pt) {
    if (image.size() != image_raw_size) {
      QTransform transform;
      transform.translate((width()- image.width()) / 2.0, (height()- image.height()) / 2.0);
      transform.scale(image.width() / (float)image_raw_size.width(), image.height() / (float)image_raw_size.height());
      r= transform.mapRect(r);
    }
    return r.contains(pt);
  };

  if (contains(boundingRect[currentIndex], e->pos())) {
    currentIndex += 1;
  } else if (currentIndex == (boundingRect.size() - 2) && contains(boundingRect.last(), e->pos())) {
    currentIndex = 0;
  }

  if (currentIndex >= (boundingRect.size() - 1)) {
    emit completedTraining();
  } else {
    update();
  }
}

void TrainingGuide::showEvent(QShowEvent *event) {
  currentIndex = 0;
  click_timer.start();
}

QImage TrainingGuide::loadImage(int id) {
  QImage img(img_path + QString("step%1.png").arg(id));
  image_raw_size = img.size();
  if (image_raw_size != rect().size()) {
    img = img.scaled(width(), height(), Qt::KeepAspectRatio, Qt::SmoothTransformation);
  }
  return img;
}

void TrainingGuide::paintEvent(QPaintEvent *event) {
  QPainter painter(this);

  QRect bg(0, 0, painter.device()->width(), painter.device()->height());
  painter.fillRect(bg, theme::CANVAS);

  image = loadImage(currentIndex);
  QRect rect(image.rect());
  rect.moveCenter(bg.center());
  painter.drawImage(rect.topLeft(), image);

  // progress bar (Dark Automotive PRIMARY teal)
  if (currentIndex > 0 && currentIndex < (boundingRect.size() - 2)) {
    const int h = 14;
    const int w = (currentIndex / (float)(boundingRect.size() - 2)) * width();
    painter.fillRect(QRect(0, height() - h, width(), h), theme::SURFACE);
    painter.fillRect(QRect(0, height() - h, w, h), theme::PRIMARY);
  }
}

void TermsPage::showEvent(QShowEvent *event) {
  if (layout()) {
    return;
  }

  const bool wide = theme::isWide(deviceScreenSize().width());
  QVBoxLayout *outer = new QVBoxLayout(this);
  outer->setContentsMargins(wide ? 260 : 48, 36, wide ? 260 : 48, 36);
  outer->setSpacing(0);

  QFrame *card = new QFrame(this);
  card->setObjectName("OnboardingCard");
  card->setStyleSheet(QString("#OnboardingCard { background-color: %1; border: 1px solid %2; border-radius: 12px; }")
                          .arg(theme::SURFACE.name(), theme::BORDER.name()));
  QVBoxLayout *vlayout = new QVBoxLayout(card);
  vlayout->setContentsMargins(44, 38, 44, 38);
  vlayout->setSpacing(18);

  QLabel *eyebrow = new QLabel(tr("TERMS & SAFETY"), card);
  QFont ef = eyebrow->font();
  ef.setPixelSize(15);
  ef.setWeight(QFont::DemiBold);
  ef.setLetterSpacing(QFont::AbsoluteSpacing, 2.5);
  eyebrow->setFont(ef);
  eyebrow->setStyleSheet(QString("color: %1; background: transparent;").arg(theme::TEXT_MUTED.name()));
  vlayout->addWidget(eyebrow);

  QLabel *title = new QLabel(getBrand(), card);
  title->setStyleSheet(QString("font-size: 40px; font-weight: 700; color: %1; background: transparent;")
                           .arg(theme::TEXT_PRIMARY.name()));
  vlayout->addWidget(title);

  QLabel *desc = new QLabel(tr("You must accept the Terms and Conditions to use ExoPilot.\n\nKeep your eyes on the road and be ready to take control at all times."), card);
  desc->setWordWrap(true);
  desc->setStyleSheet(QString("font-size: 24px; font-weight: 400; color: %1; background: transparent;")
                          .arg(theme::TEXT_SECONDARY.name()));
  vlayout->addWidget(desc);

  vlayout->addStretch();

  QHBoxLayout *buttons = new QHBoxLayout;
  buttons->setMargin(0);
  buttons->setSpacing(18);

  QPushButton *decline_btn = new QPushButton(tr("Decline"), card);
  decline_btn->setStyleSheet(theme::controlStyle(theme::Control::SECONDARY));
  buttons->addWidget(decline_btn, 1);
  QObject::connect(decline_btn, &QPushButton::clicked, this, &TermsPage::declinedTerms);

  accept_btn = new QPushButton(tr("Agree"), card);
  accept_btn->setStyleSheet(theme::controlStyle(theme::Control::PRIMARY));
  buttons->addWidget(accept_btn, 1);
  QObject::connect(accept_btn, &QPushButton::clicked, this, &TermsPage::acceptedTerms);

  vlayout->addLayout(buttons);
  outer->addWidget(card, 1);
}

void DeclinePage::showEvent(QShowEvent *event) {
  if (layout()) {
    return;
  }

  const bool wide = theme::isWide(deviceScreenSize().width());
  QVBoxLayout *outer = new QVBoxLayout(this);
  outer->setContentsMargins(wide ? 260 : 48, 36, wide ? 260 : 48, 36);
  outer->setSpacing(0);

  QFrame *card = new QFrame(this);
  card->setObjectName("OnboardingCard");
  card->setStyleSheet(QString("#OnboardingCard { background-color: %1; border: 1px solid %2; border-radius: 12px; }")
                          .arg(theme::SURFACE.name(), theme::BORDER.name()));
  QVBoxLayout *vlayout = new QVBoxLayout(card);
  vlayout->setContentsMargins(44, 38, 44, 38);
  vlayout->setSpacing(20);

  QLabel *title = new QLabel(tr("Terms Declined"), card);
  title->setStyleSheet(QString("font-size: 36px; font-weight: 700; color: %1; background: transparent;")
                           .arg(theme::TEXT_PRIMARY.name()));
  vlayout->addWidget(title);

  QLabel *text = new QLabel(tr("You must accept the Terms and Conditions in order to use ExoPilot."), card);
  text->setStyleSheet(QString("font-size: 24px; font-weight: 400; color: %1; background: transparent;")
                          .arg(theme::TEXT_SECONDARY.name()));
  text->setWordWrap(true);
  vlayout->addWidget(text);

  vlayout->addStretch();

  QHBoxLayout *buttons = new QHBoxLayout;
  buttons->setMargin(0);
  buttons->setSpacing(18);

  QPushButton *back_btn = new QPushButton(tr("Back"), card);
  back_btn->setStyleSheet(theme::controlStyle(theme::Control::SECONDARY));
  buttons->addWidget(back_btn, 1);
  QObject::connect(back_btn, &QPushButton::clicked, this, &DeclinePage::getBack);

  QPushButton *uninstall_btn = new QPushButton(tr("Decline, uninstall %1").arg(getBrand()), card);
  uninstall_btn->setStyleSheet(theme::controlStyle(theme::Control::DANGER));
  buttons->addWidget(uninstall_btn, 1);
  QObject::connect(uninstall_btn, &QPushButton::clicked, [=]() {
    Params().putBool("DoUninstall", true);
  });

  vlayout->addLayout(buttons);
  outer->addWidget(card, 1);
}

void OnboardingWindow::updateActiveScreen() {
  if (!accepted_terms) {
    setCurrentIndex(0);
  } else if (!training_done) {
    setCurrentIndex(1);
  } else {
    emit onboardingDone();
  }
}

OnboardingWindow::OnboardingWindow(QWidget *parent) : QStackedWidget(parent) {
  std::string current_terms_version = params.get("TermsVersion");
  std::string current_training_version = params.get("TrainingVersion");
  accepted_terms = params.get("HasAcceptedTerms") == current_terms_version;
  training_done = params.get("CompletedTrainingVersion") == current_training_version;

  TermsPage* terms = new TermsPage(this);
  addWidget(terms);
  connect(terms, &TermsPage::acceptedTerms, [=]() {
    params.put("HasAcceptedTerms", current_terms_version);
    accepted_terms = true;
    updateActiveScreen();
  });
  connect(terms, &TermsPage::declinedTerms, [=]() { setCurrentIndex(2); });

  TrainingGuide* tr = new TrainingGuide(this);
  addWidget(tr);
  connect(tr, &TrainingGuide::completedTraining, [=]() {
    training_done = true;
    params.put("CompletedTrainingVersion", current_training_version);
    updateActiveScreen();
  });

  DeclinePage* declinePage = new DeclinePage(this);
  addWidget(declinePage);
  connect(declinePage, &DeclinePage::getBack, [=]() { updateActiveScreen(); });

  setStyleSheet(QString(R"(
    OnboardingWindow, TermsPage, DeclinePage {
      background-color: %1;
      color: %2;
    }
  )").arg(theme::CANVAS.name(), theme::TEXT_PRIMARY.name()));
  updateActiveScreen();
}

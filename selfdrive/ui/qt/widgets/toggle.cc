#include "selfdrive/ui/qt/widgets/toggle.h"

#include <QPainter>

#include "selfdrive/ui/qt/theme.h"

Toggle::Toggle(QWidget *parent) : QAbstractButton(parent),
_height(55),
_height_rect(40),
on(false),
_anim(new QPropertyAnimation(this, "offset_circle", this))
{
  _radius = _height / 2;
  _x_circle = _radius;
  _y_circle = _radius;
  _y_rect = (_height - _height_rect)/2;
  circleColor = theme::TOGGLE_KNOB;
  green = theme::TOGGLE_ON;
  setEnabled(true);
}

void Toggle::paintEvent(QPaintEvent *e) {
  this->setFixedHeight(_height);
  QPainter p(this);
  p.setPen(Qt::NoPen);
  p.setRenderHint(QPainter::Antialiasing, true);

  // Draw toggle background left (active accent)
  p.setBrush(green);
  p.drawRoundedRect(QRect(0, _y_rect, _x_circle + _radius, _height_rect), _height_rect/2, _height_rect/2);

  // Draw toggle background right (inactive track)
  p.setBrush(theme::TOGGLE_OFF);
  p.drawRoundedRect(QRect(_x_circle - _radius, _y_rect, width() - (_x_circle - _radius), _height_rect), _height_rect/2, _height_rect/2);

  // Draw toggle circle with a crisp border so the white knob reads clearly on light #FFFFFF cards
  p.setBrush(circleColor);
  p.setPen(QPen(on ? theme::PRIMARY : theme::BORDER, 2.0));
  p.drawEllipse(QRectF(_x_circle - _radius + 2.0, _y_circle - _radius + 2.0, 2 * _radius - 4.0, 2 * _radius - 4.0));
}

void Toggle::mouseReleaseEvent(QMouseEvent *e) {
  if (!enabled) {
    return;
  }
  const int left = _radius;
  const int right = width() - _radius;
  if ((_x_circle != left && _x_circle != right) || !this->rect().contains(e->localPos().toPoint())) {
    // If mouse release isn't in rect or animation is running, don't parse touch events
    return;
  }
  if (e->button() & Qt::LeftButton) {
    togglePosition();
    emit stateChanged(on);
  }
}

void Toggle::togglePosition() {
  on = !on;
  const int left = _radius;
  const int right = width() - _radius;
  _anim->setStartValue(on ? left + immediateOffset : right - immediateOffset);
  _anim->setEndValue(on ? right : left);
  _anim->setDuration(animation_duration);
  _anim->start();
  repaint();
}

void Toggle::enterEvent(QEvent *e) {
  QAbstractButton::enterEvent(e);
}

bool Toggle::getEnabled() {
  return enabled;
}

void Toggle::setEnabled(bool value) {
  enabled = value;
  if (value) {
    circleColor = theme::TOGGLE_KNOB;
    green = theme::TOGGLE_ON;
  } else {
    circleColor = theme::TOGGLE_KNOB_DISABLED;
    green = theme::TOGGLE_ON_DISABLED;
  }
}

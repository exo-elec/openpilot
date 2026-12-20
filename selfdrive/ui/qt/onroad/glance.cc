#include "selfdrive/ui/qt/onroad/glance.h"

#include <algorithm>

#include <QLinearGradient>
#include <QPainter>
#include <QPainterPath>

#include "common/timing.h"
#include "common/util.h"
#include "selfdrive/ui/qt/theme.h"

namespace {

constexpr int SET_SPEED_NA = 255;     // same marker hud.cc uses
constexpr double POPUP_SECONDS = 2.0;
constexpr int BLINK_PERIOD_MS = 800;  // a typical turn signal: about 1.25 Hz
constexpr int CRITICAL_PERIOD_MS = 340;
constexpr int EDGE_PX = 36;

const QColor CARD_BG(0, 0, 0, 175);
const QColor SET_SPEED_TITLE(0x2e, 0xcc, 0x71);
const QColor ARROW_ON(0x2e, 0xcc, 0x71);
const QColor ARROW_DIM(255, 255, 255, 55);

// The width of the road view: the whole widget unless the 02M dock is beside it.
int roadWidth(const QWidget *w, int road_w) { return road_w > 0 ? std::min(road_w, w->width()) : w->width(); }

bool fresh(const SubMaster &sm, const char *name, uint64_t started_frame) {
  return sm.rcv_frame(name) >= started_frame && sm.alive(name);
}

}  // namespace

// ---- SetSpeedPopup ----------------------------------------------------------

SetSpeedPopup::SetSpeedPopup(QWidget *parent) : QWidget(parent) {
  setAttribute(Qt::WA_TransparentForMouseEvents, true);
}

void SetSpeedPopup::reset() {
  set_speed_.reset();
  speed_limit_.reset();
  shown_until_ = 0;
  update();
}

void SetSpeedPopup::popup(const QString &title, const QColor &title_color, int value, const QString &unit) {
  title_ = title;
  title_color_ = title_color;
  value_ = value;
  unit_ = unit;
  shown_until_ = millis_since_boot() / 1000.0 + POPUP_SECONDS;
  update();
}

void SetSpeedPopup::updateState(const UIState &s) {
  const SubMaster &sm = *(s.sm);
  const bool metric = s.scene.is_metric;
  const QString unit = metric ? tr("km/h") : tr("mph");

  if (fresh(sm, "carState", s.scene.started_frame)) {
    const auto &cs = sm["carState"].getCarState();
    float set_speed = cs.getVCruiseCluster() == 0.0 ? sm["controlsState"].getControlsState().getVCruiseDEPRECATED()
                                                    : cs.getVCruiseCluster();
    const bool cruise_set = set_speed > 0 && set_speed != SET_SPEED_NA;
    if (cruise_set && !metric) set_speed *= KM_TO_MILE;
    if (set_speed_.update(set_speed, cruise_set)) {
      popup(tr("SET SPEED"), SET_SPEED_TITLE, set_speed_.last(), unit);
    }
  }

  const float limit_ms = s.scene.nav_speed_limit_ms;
  const float limit = limit_ms * (metric ? MS_TO_KPH : MS_TO_MPH);
  if (speed_limit_.update(limit, limit_ms > 0.0f)) {
    popup(tr("SPEED LIMIT"), theme::ALERT_WARNING, speed_limit_.last(), unit);
  }

  // Repaint while the card shows and once more when it ends, so it clears.
  const bool showing = millis_since_boot() / 1000.0 < shown_until_;
  if (showing || was_showing_) update();
  was_showing_ = showing;
}

void SetSpeedPopup::paintEvent(QPaintEvent *event) {
  if (millis_since_boot() / 1000.0 >= shown_until_) return;

  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);
  const int rw = roadWidth(this, road_w_);
  const QRect card(rw / 2 - 160, static_cast<int>(height() * 0.30), 320, 160);

  QPainterPath path;
  path.addRoundedRect(card, 24, 24);
  p.fillPath(path, CARD_BG);

  p.setPen(title_color_);
  p.setFont(theme::inter(30, QFont::Bold));
  p.drawText(card.adjusted(0, 14, 0, -100), Qt::AlignHCenter | Qt::AlignTop, title_);

  p.setPen(theme::WHITE);
  p.setFont(theme::inter(76, QFont::Bold));
  p.drawText(card.adjusted(0, 40, 0, -26), Qt::AlignCenter, QString::number(value_));

  p.setPen(QColor(255, 255, 255, 200));
  p.setFont(theme::inter(24));
  p.drawText(card.adjusted(0, 0, 0, -10), Qt::AlignHCenter | Qt::AlignBottom, unit_);
}

// ---- BlinkerArrows ----------------------------------------------------------

BlinkerArrows::BlinkerArrows(QWidget *parent) : QWidget(parent) {
  setAttribute(Qt::WA_TransparentForMouseEvents, true);
}

void BlinkerArrows::updateState(const UIState &s) {
  const SubMaster &sm = *(s.sm);
  bool l = false, r = false, lb = false, rb = false;
  if (fresh(sm, "carState", s.scene.started_frame)) {
    const auto &cs = sm["carState"].getCarState();
    l = cs.getLeftBlinker();
    r = cs.getRightBlinker();
    lb = cs.getLeftBlindspot();
    rb = cs.getRightBlindspot();
    if (fresh(sm, "controlsState", s.scene.started_frame)) {
      const auto &ctrl = sm["controlsState"].getControlsState();
      lb = lb || ctrl.getLeftBlindSpot() > 0;
      rb = rb || ctrl.getRightBlindSpot() > 0;
    }
  }
  const bool changed = l != left_ || r != right_ || lb != left_bsd_ || rb != right_bsd_;
  left_ = l; right_ = r; left_bsd_ = lb; right_bsd_ = rb;
  if (changed || left_ || right_) update();
}

void BlinkerArrows::paintEvent(QPaintEvent *event) {
  if (!left_ && !right_) return;

  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);
  p.setPen(Qt::NoPen);
  const bool on = flashOn(millis_since_boot(), BLINK_PERIOD_MS);
  const int rw = roadWidth(this, road_w_);
  const int cy = 110, half_h = 44, len = 88, gap = 230;

  auto arrow = [&](bool left, bool active, bool occupied) {
    if (!active) return;
    // An occupied blind spot shows red and steady, like the side band: the driver should not change lane.
    const QColor c = occupied ? theme::ALERT_CRITICAL : (on ? ARROW_ON : ARROW_DIM);
    const int tip_x = left ? rw / 2 - gap - len : rw / 2 + gap + len;
    const int base_x = left ? tip_x + len : tip_x - len;
    const int stem_x = left ? base_x + len / 2 : base_x - len / 2;
    QPainterPath path;
    path.moveTo(tip_x, cy);
    path.lineTo(base_x, cy - half_h);
    path.lineTo(base_x, cy - half_h / 2);
    path.lineTo(stem_x, cy - half_h / 2);
    path.lineTo(stem_x, cy + half_h / 2);
    path.lineTo(base_x, cy + half_h / 2);
    path.lineTo(base_x, cy + half_h);
    path.closeSubpath();
    p.fillPath(path, c);
  };
  arrow(true, left_, left_bsd_);
  arrow(false, right_, right_bsd_);
}

// ---- EdgeAlertBorder --------------------------------------------------------

EdgeAlertBorder::EdgeAlertBorder(QWidget *parent) : QWidget(parent) {
  setAttribute(Qt::WA_TransparentForMouseEvents, true);
}

void EdgeAlertBorder::updateState(const UIState &s) {
  const SubMaster &sm = *(s.sm);
  int level = 0;
  if (theme::isWide(width()) && fresh(sm, "selfdriveState", s.scene.started_frame)) {
    const auto &ss = sm["selfdriveState"].getSelfdriveState();
    if (ss.getAlertSize() != cereal::SelfdriveState::AlertSize::NONE) {
      if (ss.getAlertStatus() == cereal::SelfdriveState::AlertStatus::CRITICAL) level = 2;
      else if (ss.getAlertStatus() == cereal::SelfdriveState::AlertStatus::USER_PROMPT) level = 1;
    }
  }
  if (level != level_ || level == 2) {
    level_ = level;
    update();
  }
}

void EdgeAlertBorder::paintEvent(QPaintEvent *event) {
  if (level_ == 0) return;
  if (level_ == 2 && !flashOn(millis_since_boot(), CRITICAL_PERIOD_MS)) return;

  QPainter p(this);
  const QColor base = level_ == 2 ? theme::ALERT_CRITICAL : theme::ALERT_WARNING;
  QColor solid = base, clear = base;
  solid.setAlpha(210);
  clear.setAlpha(0);
  const int w = width(), h = height();

  auto band = [&](const QRect &r, QPointF from, QPointF to) {
    QLinearGradient g(from, to);
    g.setColorAt(0, solid);
    g.setColorAt(1, clear);
    p.fillRect(r, g);
  };
  band(QRect(0, 0, w, EDGE_PX), QPointF(0, 0), QPointF(0, EDGE_PX));
  band(QRect(0, h - EDGE_PX, w, EDGE_PX), QPointF(0, h), QPointF(0, h - EDGE_PX));
  band(QRect(0, 0, EDGE_PX, h), QPointF(0, 0), QPointF(EDGE_PX, 0));
  band(QRect(w - EDGE_PX, 0, EDGE_PX, h), QPointF(w, 0), QPointF(w - EDGE_PX, 0));
}

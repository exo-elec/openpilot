#include "selfdrive/ui/qt/onroad/alerts.h"

#include <algorithm>
#include <utility>

#include <QLinearGradient>
#include <QPainter>
#include <QPolygon>

#include "selfdrive/ui/qt/theme.h"
#include "selfdrive/ui/qt/util.h"

namespace {

void drawEdgeGlow(QPainter &p, const QRect &bounds, const QColor &base, int depth) {
  auto makeGrad = [&](const QPointF &start, const QPointF &end) {
    QLinearGradient g(start, end);
    const std::pair<qreal, int> stops[] = {{0.0, 200}, {0.3, 120}, {0.6, 60}, {1.0, 0}};
    for (const auto &[pos, alpha] : stops) {
      g.setColorAt(pos, QColor(base.red(), base.green(), base.blue(), alpha));
    }
    return g;
  };

  const int w = bounds.width();
  const int h = bounds.height();
  const int d = std::min({depth, w / 2, h / 2});
  p.setPen(Qt::NoPen);

  // Mitered 4-edge trapezoids prevent corner alpha double-accumulation
  const QPolygon left_edge({{0, 0}, {d, d}, {d, h - d}, {0, h}});
  p.setBrush(makeGrad({0, 0}, {static_cast<qreal>(d), 0}));
  p.drawPolygon(left_edge);

  const QPolygon right_edge({{w, 0}, {w, h}, {w - d, h - d}, {w - d, d}});
  p.setBrush(makeGrad({static_cast<qreal>(w), 0}, {static_cast<qreal>(w - d), 0}));
  p.drawPolygon(right_edge);

  const QPolygon top_edge({{0, 0}, {w, 0}, {w - d, d}, {d, d}});
  p.setBrush(makeGrad({0, 0}, {0, static_cast<qreal>(d)}));
  p.drawPolygon(top_edge);

  const QPolygon bottom_edge({{0, h}, {d, h - d}, {w - d, h - d}, {w, h}});
  p.setBrush(makeGrad({0, static_cast<qreal>(h)}, {0, static_cast<qreal>(h - d)}));
  p.drawPolygon(bottom_edge);
}

}  // namespace

void OnroadAlerts::updateState(const UIState &s) {
  Alert a = getAlert(*(s.sm), s.scene.started_frame);
  if (!alert.equal(a)) {
    alert = a;
    update();
  }
}

void OnroadAlerts::clear() {
  alert = {};
  update();
}

OnroadAlerts::Alert OnroadAlerts::getAlert(const SubMaster &sm, uint64_t started_frame) {
  const cereal::SelfdriveState::Reader &ss = sm["selfdriveState"].getSelfdriveState();
  const uint64_t selfdrive_frame = sm.rcv_frame("selfdriveState");

  Alert a = {};
  if (selfdrive_frame >= started_frame) {  // Don't get old alert.
    a = {ss.getAlertText1().cStr(), ss.getAlertText2().cStr(),
         ss.getAlertType().cStr(), ss.getAlertSize(), ss.getAlertStatus()};
  }

  if (!sm.updated("selfdriveState") && (sm.frame - started_frame) > 5 * UI_FREQ) {
    const int SELFDRIVE_STATE_TIMEOUT = 5;
    const int ss_missing = (nanos_since_boot() - sm.rcv_time("selfdriveState")) / 1e9;

    // Handle selfdrive timeout
    if (selfdrive_frame < started_frame) {
      // car is started, but selfdriveState hasn't been seen at all
      a = {tr("ExoPilot Unavailable"), tr("Waiting to start"),
           "selfdriveWaiting", cereal::SelfdriveState::AlertSize::MID,
           cereal::SelfdriveState::AlertStatus::NORMAL};
    } else if (ss_missing > SELFDRIVE_STATE_TIMEOUT && !Hardware::PC()) {
      // car is started, but selfdrive is lagging or died
      if (ss.getEnabled() && (ss_missing - SELFDRIVE_STATE_TIMEOUT) < 10) {
        a = {tr("TAKE CONTROL IMMEDIATELY"), tr("System Unresponsive"),
             "selfdriveUnresponsive", cereal::SelfdriveState::AlertSize::FULL,
             cereal::SelfdriveState::AlertStatus::CRITICAL};
      } else {
        a = {tr("System Unresponsive"), tr("Reboot Device"),
             "selfdriveUnresponsivePermanent", cereal::SelfdriveState::AlertSize::MID,
             cereal::SelfdriveState::AlertStatus::NORMAL};
      }
    }
  }
  return a;
}

void OnroadAlerts::paintEvent(QPaintEvent *event) {
  if (alert.size == cereal::SelfdriveState::AlertSize::NONE) {
    return;
  }

  int h = height();
  if (alert.size == cereal::SelfdriveState::AlertSize::SMALL) {
    h = theme::ALERT_SMALL_H;
  } else if (alert.size == cereal::SelfdriveState::AlertSize::MID) {
    h = theme::ALERT_MID_H;
  }

  const bool is_full = (alert.size == cereal::SelfdriveState::AlertSize::FULL);
  const bool wide = theme::isWide(width());
  const int margin = is_full ? 0 : 24;
  const int radius = is_full ? 0 : 16;

  // On wide panels (02M 1600x600), center SMALL/MID banners inside the 1080 px road viewport
  // so they never straddle the WideDockWidget seam, while FULL critical alerts span all 1600 px.
  const int target_w = (!is_full && wide) ? std::max(320, width() - theme::DOCK_W) : width();
  const int max_w = (!is_full && wide) ? std::min(960, target_w - margin * 2) : (width() - margin * 2);
  const int box_w = std::max(1, std::min(target_w - margin * 2, max_w));
  const int box_x = (target_w - box_w) / 2;
  const QRect r(box_x, height() - h + margin, box_w, std::max(1, h - margin * 2));

  QPainter p(this);
  p.setRenderHint(QPainter::Antialiasing);
  p.setRenderHint(QPainter::TextAntialiasing);

  // 4-edge peripheral warning gradient for USER_PROMPT (amber) and CRITICAL (red) banners
  if (!is_full && alert.status != cereal::SelfdriveState::AlertStatus::NORMAL) {
    const QColor glow = (alert.status == cereal::SelfdriveState::AlertStatus::CRITICAL)
        ? theme::ALERT_CRITICAL
        : theme::WARNING;
    drawEdgeGlow(p, rect(), glow, wide ? 44 : 34);
  }

  // Banner surface fill + depth gradient + crisp border
  const bool is_normal = (alert.status == cereal::SelfdriveState::AlertStatus::NORMAL);
  QColor fill = is_normal
      ? QColor(theme::SURFACE.red(), theme::SURFACE.green(), theme::SURFACE.blue(), 0xf0)
      : alert_colors[alert.status];
  if (is_full) {
    fill.setAlpha(0xfa);
  }

  p.setPen(Qt::NoPen);
  p.setBrush(fill);
  p.drawRoundedRect(r, radius, radius);

  // Depth gradient on saturated warning/critical cards only; keep light NORMAL cards crisp #FFFFFF (>= 8.8:1 contrast).
  if (!is_normal) {
    QLinearGradient g(0, r.y(), 0, r.bottom());
    g.setColorAt(0, QColor::fromRgbF(0, 0, 0, 0.04));
    g.setColorAt(1, QColor::fromRgbF(0, 0, 0, 0.24));
    p.setBrush(g);
    p.drawRoundedRect(r, radius, radius);
  }

  if (!is_full) {
    p.setPen(QPen(is_normal ? theme::BORDER : QColor(255, 255, 255, 75), 2));
    p.setBrush(Qt::NoBrush);
    p.drawRoundedRect(r, radius, radius);
  }

  // Typography sized cleanly for 600px panel height (and scales cleanly on taller screens)
  // light card for NORMAL, saturated card for warnings: text colour follows the card
  const QColor fg = is_normal ? theme::TEXT_PRIMARY : theme::WHITE;
  const QColor fg_soft = is_normal ? theme::TEXT_SECONDARY : QColor(255, 255, 255, 225);
  p.setPen(fg);
  const QRect inner = r.adjusted(28, 16, -28, -16);
  if (alert.size == cereal::SelfdriveState::AlertSize::SMALL) {
    p.setFont(InterFont(38, QFont::DemiBold));
    p.drawText(inner, Qt::AlignCenter | Qt::TextWordWrap, alert.text1);
  } else if (alert.size == cereal::SelfdriveState::AlertSize::MID) {
    const int split_y = inner.y() + inner.height() * 54 / 100;
    p.setFont(InterFont(42, QFont::Bold));
    p.drawText(QRect(inner.x(), inner.y(), inner.width(), split_y - inner.y()),
               Qt::AlignHCenter | Qt::AlignBottom | Qt::TextWordWrap, alert.text1);
    p.setPen(fg_soft);
    p.setFont(InterFont(28, QFont::Normal));
    p.drawText(QRect(inner.x(), split_y + 8, inner.width(), inner.bottom() - split_y - 8),
               Qt::AlignHCenter | Qt::AlignTop | Qt::TextWordWrap, alert.text2);
  } else if (alert.size == cereal::SelfdriveState::AlertSize::FULL) {
    const bool long_title = alert.text1.length() > 15;
    const QRect full_inner = r.adjusted(48, 40, -48, -40);
    const int split_y = full_inner.y() + full_inner.height() * 58 / 100;
    p.setFont(InterFont(long_title ? 62 : 76, QFont::Bold));
    p.drawText(QRect(full_inner.x(), full_inner.y(), full_inner.width(), split_y - full_inner.y() - 12),
               Qt::AlignHCenter | Qt::AlignBottom | Qt::TextWordWrap, alert.text1);
    p.setPen(fg_soft);
    p.setFont(InterFont(36, QFont::Normal));
    p.drawText(QRect(full_inner.x(), split_y + 12, full_inner.width(), full_inner.bottom() - split_y - 12),
               Qt::AlignHCenter | Qt::AlignTop | Qt::TextWordWrap, alert.text2);
  }
}

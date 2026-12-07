#include "selfdrive/ui/qt/offroad/features_panel.h"
#include <QComboBox>
#include <QFont>
#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>

namespace {

QWidget *makeSectionHeader(const QString &title, QWidget *parent) {
  auto *w = new QWidget(parent);
  auto *layout = new QHBoxLayout(w);
  layout->setContentsMargins(0, 24, 0, 8);
  auto *lbl = new QLabel(title.toUpper(), w);
  QFont f = lbl->font();
  f.setPixelSize(36);
  f.setWeight(QFont::DemiBold);
  f.setLetterSpacing(QFont::AbsoluteSpacing, 3.0);
  lbl->setFont(f);
  lbl->setStyleSheet("color: #B3C0C0;");
  layout->addWidget(lbl);
  layout->addStretch(1);
  return w;
}

void styleChoiceCombo(QComboBox *combo) {
  combo->setStyleSheet(R"(
    QComboBox {
      min-height: 92px;
      min-width: 340px;
      padding: 0 24px;
      border: 1px solid #4A4A4A;
      border-radius: 14px;
      background-color: #393939;
      color: #E4E4E4;
      font-size: 42px;
      font-weight: 500;
    }
    QComboBox:pressed {
      background-color: #4A4A4A;
    }
    QComboBox::drop-down {
      border: none;
      width: 56px;
    }
    QComboBox QAbstractItemView {
      background-color: #292929;
      color: #FFFFFF;
      border: 1px solid #4A4A4A;
      selection-background-color: #2F7566;
      selection-color: #FFFFFF;
      font-size: 42px;
      padding: 8px;
    }
  )");
}

QWidget *makeChoiceRow(const QString &title, QComboBox *combo, QWidget *parent) {
  auto *widget = new QWidget(parent);
  auto *layout = new QHBoxLayout(widget);
  layout->setContentsMargins(0, 12, 0, 12);
  layout->setSpacing(24);
  auto *lbl = new QLabel(title, widget);
  lbl->setStyleSheet("font-size: 50px; font-weight: 400; color: #FFFFFF;");
  layout->addWidget(lbl, 1);
  styleChoiceCombo(combo);
  layout->addWidget(combo, 0, Qt::AlignRight | Qt::AlignVCenter);
  return widget;
}

}  // namespace

void FeaturesPanel::add_lateral_toggles() {
  std::vector<std::tuple<QString, QString, QString>> toggle_defs{
    {
      "",
      tr("Lateral Ctrl"),
      "",
    },
    {
      "LatALCC",
      tr("Always-on Lane Centering Control (ALCC)"),
      tr("Requires live authorization from the configured Panda. Vehicle safety limits remain active."),
    },
    {
      "LatRoadEdgeDetection",
      tr("Road Edge Detection (RED)"),
      tr("Block lane change assist when the system detects the road edge.\nNOTE: This will show 'Car Detected in Blindspot' warning.")
    },
    {
      "DLPCurvesEnabled",
      tr("Curve Assist (DLP)"),
      tr("Adjust lane-confidence policy for tight curves. This does not select a different steering trajectory."),
    },
  };
  // Default values below match the registered defaults in common/params_keys.h
  // (LatLCASpeed=20, AutoLaneChangeDelay=0.0) -- Params::get() has no
  // registered-default fallback of its own, unlike the Python side's
  // return_default=True (see modeld.py), so a fresh device with no param file
  // yet written would otherwise show 0/Off here while the daemon actually runs at 20.
  auto lca_speed_toggle = new ParamSpinBoxControl("LatLCASpeed", tr("LCA Speed:"), tr("Off = Disable LCA\n1 mph ≈ 1.6 km/h"), "", 0, 100, 5, tr(" mph"), tr("Off"), 20);
  lca_sec_toggle = new ParamDoubleSpinBoxControl("AutoLaneChangeDelay", tr("Auto Lane Change Delay:"), tr("Off = Disable Auto Lane Change."), "", 0, 5.0, 0.5, tr(" sec"), tr("Off"), 0.0);

  QWidget *label = nullptr;
  bool has_toggle = false;

  for (auto &[param, title, desc] : toggle_defs) {
    if (param.isEmpty()) {
      label = makeSectionHeader(title, this);
      addItem(label);
      addItem(lca_speed_toggle);
      addItem(lca_sec_toggle);
      has_toggle = true;
      continue;
    }

    has_toggle = true;
    auto toggle = new ParamControl(param, title, desc, "", this);
    bool locked = params.getBool((param + "Lock").toStdString());
    toggle->setEnabled(!locked);
    addItem(toggle);
    toggles[param.toStdString()] = toggle;
  }

  // DLAT (Dynamic Lateral Profile) is a default, always-on behavior of this
  // branch -- automatic Laneful/Laneless confidence arbitration, not a
  // user-selectable mode. No panel control by design.

  // If no toggles were added, hide the label
  if (!has_toggle && label) {
    label->hide();
  }
}

void FeaturesPanel::add_longitudinal_toggles() {
  std::vector<std::tuple<QString, QString, QString>> toggle_defs{
    {
      "",
      tr("Longitudinal Ctrl"),
      "",
    },
    {
      "BRSCEnabled",
      tr("Bumpy Road Speed Controller (BRSC)"),
      tr("Reduce speed and acceleration on rough pavement, detected from "
         "vertical IMU acceleration. Recovers gradually a few seconds "
         "after the road smooths out."),
    },
    {
      "VTSCEnabled",
      tr("Vision Turn Speed Control (VTSC)"),
      tr("Slow down for upcoming curves (0-250m) using vision data."),
    },
  };

  QWidget *label = nullptr;
  bool has_toggle = false;

  for (auto &[param, title, desc] : toggle_defs) {
    if (param.isEmpty()) {
      label = makeSectionHeader(title, this);
      addItem(label);
      continue;
    }

    has_toggle = true;
    auto toggle = new ParamControl(param, title, desc, "", this);
    bool locked = params.getBool((param + "Lock").toStdString());
    toggle->setEnabled(!locked);
    addItem(toggle);
    toggles[param.toStdString()] = toggle;
  }

  // ALCC brake behaviour (ALCCBrakeMode)
  addItem(new ButtonParamControl("ALCCBrakeMode", tr("ALCC Brake Behaviour"),
      tr("What ALCC does when the brake pedal is pressed.\n"
         "Maintain: keep steering.\n"
         "Pause: steer again when the brake is released.\n"
         "Disengage: release ALCC until you press LKAS, SET or RESUME, or switch cruise off and on."),
      "", {tr("Maintain"), tr("Pause"), tr("Disengage")}));

  // Drive Mode (DLON): rule-based cruise, the driving model, or automatic switching (default 2 = Dynamic).
  addItem(new DefaultButtonParamControl("DlonMode", tr("Drive Mode"),
      tr("Highway (Rule): rule-based cruise, best for open roads.\n"
         "Urban (AI): the driving model controls speed, stops for lights.\n"
         "Dynamic: switches between them automatically (recommended)."),
      "", {tr("Highway (Rule)"), tr("Urban (AI)"), tr("Dynamic")}, 2));

  // If no toggles were added, hide the label
  if (!has_toggle && label) {
    label->hide();
  }
}

void FeaturesPanel::add_extended_controls() {
  addItem(makeSectionHeader(tr("Additional Features"), this));
  const std::vector<std::tuple<QString, QString, QString>> definitions{
    {"SOCControllerEnabled", tr("SOC · Smart Offset"), tr("Optional bounded offset away from adjacent threats.")},
    {"RedControllerEnabled", tr("RED · Edge Guard"), tr("Optional curvature guard near a road edge.")},
    {"CATEnabled", tr("CAT · Adaptive Tuning"), tr("Use filtered live vehicle parameters.")},
    {"CATManualSREnabled", tr("CAT · Fixed Steer Ratio"), tr("Use the steer ratio set below instead of the learned one.")},
    {"LCAGapEvalEnabled", tr("LCA · Gap Check"), tr("Check the adjacent lane before lane changes.")},
    {"LCALaneWidthEnabled", tr("LCA · Lane Width Check"), tr("Check that the adjacent lane has sufficient width.")},
    {"AdaptiveGapEnabled", tr("AFG · Adaptive Following Gap"), tr("Adjust following comfort from lead motion.")},
    {"LCAdjacentLeadHandoff", tr("LCH · Lane Change Lead Handoff"), tr("Consider camera leads in the target lane.")},
    {"GreenLightAlert", tr("GLN · Green Light Notice"), tr("Notify when a planner stop is released.")},
    {"LeadDepartAlert", tr("LDN · Lead Departure Notice"), tr("Notify when the lead vehicle moves away.")},
    {"MapdEnabled", tr("OSM · Map Data"), tr("Fetch map data for speed and curve policies.")},
    {"MTSCEnabled", tr("MTSC · Map Turn Speed"), tr("EOP-origin policy for upcoming map curves.")},
    {"MSLCEnabled", tr("MSLC · Map Speed Limit"), tr("EOP-origin posted speed-limit policy.")},
    {"TLSCEnabled", tr("TLSC · Traffic Light Speed"), tr("Requires a valid traffic-light perception source.")},
    {"DDSCEnabled", tr("DDSC · Distraction Speed"), tr("Requires valid driver-awareness data.")},
    {"RCSCEnabled", tr("RCSC · Road Condition Speed"), tr("Requires a valid road-condition source.")},
    {"MonoDEnabled", tr("MONO · Camera Detection"), tr("Requires a provisioned detector model.")},
    {"PathdEnabled", tr("PATH · Object Protection Planner"), tr("Publish bounded protection proposals. Consumer switches are separate.")},
    {"PathdLateral", tr("PATH · Lateral Proposals"), tr("Requires the protection planner.")},
    {"PathdLongitudinal", tr("PATH · Speed Proposals"), tr("Requires the protection planner.")},
    {"PathdNudgesEnabled", tr("NUDGE · Camera Proposals"), tr("Run EOP-origin nudge policies on camera-only inputs.")},
    {"CutInSpeedEnabled", tr("CUT · Cut-in Speed"), tr("Requires valid tracked objects.")},
    {"DashboardEnabled", tr("WEB · Status Viewer"), tr("Read-only device and trip viewer at localhost:9091. Remote viewing uses an SSH tunnel.")},
    {"TripdEnabled", tr("TRIP · Trip Statistics"), tr("Record non-controlling trip statistics.")},
  };
  for (const auto &[key, title, description] : definitions) {
    auto control = new ParamControl(key, title, description, "", this);
    control->setEnabled(!params.getBool((key + "Lock").toStdString()));
    addItem(control);
    toggles[key.toStdString()] = control;
    if (key == "MapdEnabled") new MapdAreaRows(this, tr("OSM · "));  // map areas, download, refresh (mapd_areas.h)
  }
  addItem(new ParamSpinBoxControl("BlinkerPauseLateralSpeed", tr("BP · Blinker Pause Below"), "", "", 0, 50, 5, tr(" mph"), tr("Off")));
  addItem(new ParamSpinBoxControl("TurnDesireSpeed", tr("TURN · Turn Hint Below"), "", "", 0, 50, 5, tr(" mph"), tr("Off")));
  addItem(new ParamDoubleSpinBoxControl("CATManualSR", tr("CAT · Steer Ratio"), tr("Used when Fixed Steer Ratio is on. Off = the car's own value."),
                                        "", 0.0, 30.0, 0.1, "", tr("Off"), 0.0));
  addItem(new ParamSpinBoxControl("SpeedLimitOffset", tr("SPO · Cruise Speed Offset"), "", "", -20, 20, 1, tr(" km/h")));
  auto add_choice = [this](const QString &key, const QString &title, const QStringList &options) {
    auto *combo = new QComboBox(this);
    combo->addItems(options);
    const auto value = QString::fromStdString(params.get(key.toStdString()));
    combo->setCurrentIndex(std::max(0, combo->findText(value)));
    addItem(makeChoiceRow(title, combo, this));
    connect(combo, qOverload<int>(&QComboBox::activated), this, [=](int index) {
      params.put(key.toStdString(), options[index].toStdString());
    });
  };
  add_choice("DriveMode", tr("DRV · Drive Mode"), {"custom", "eco", "normal", "sport"});
  add_choice("AccelerationProfile", tr("ACC · Acceleration Profile"), {"normal", "eco", "sport"});
  add_choice("DriverActivityPolicy", tr("SAM · Steering Activity Decay"), {"strict", "relaxed", "tight"});
  addItem(new ParamSpinBoxControl("DPPMaxMode", tr("DPP · Maximum Planner Mode"), tr("0 idle, 1 shadow, 2 supervise, 3 longitudinal, 4 lateral, 5 both. Requires valid planner inputs."), "", 0, 5, 1));
  addItem(makeSectionHeader(tr("Device and Display"), this));
  addItem(new ParamSpinBoxControl("OffroadShutdownMinutes", tr("ASD · Offroad Shutdown"), tr("Stock power policy at -1. Configured timeouts retain a five-minute grace and power safeguards."), "", -1, 300, 5, tr(" min"), tr("Stock"), -1));
  addItem(new ParamSpinBoxControl("LoggerStartDelay", tr("RDL · Recording Start Delay"), tr("Delay recorded logs and video at drive start. Diagnostics and control processes keep running."), "", 0, 300, 5, tr(" s"), tr("Off")));
  addItem(new ParamSpinBoxControl("UIHideHudSpeedKph", tr("HUD · Hide Above Speed"), tr("Camera and alerts remain visible."), "", 0, 120, 5, tr(" km/h"), tr("Off")));
  addItem(new ParamSpinBoxControl("UIBrightness", tr("BRI · Display Brightness"), "", "", 0, 100, 5, tr(" %"), tr("Automatic")));
  addItem(new ButtonParamControl("AlertSoundMode", tr("SND · Engagement Chimes"), tr("Safety warnings remain audible."), "", {tr("Standard"), tr("Quiet")}));
  auto *selector = new QComboBox(this);
  selector->addItem(tr("Automatic vehicle detection"), "");
  const auto models = QJsonDocument::fromJson(QByteArray::fromStdString(params.get("VehicleModelList"))).array();
  for (const auto &model : models) selector->addItem(model.toString(), model.toString());
  selector->setCurrentIndex(std::max(0, selector->findData(QString::fromStdString(params.get("DeviceModelSelected")))));
  addItem(makeChoiceRow(tr("VEH · Vehicle Selection"), selector, this));
  connect(selector, qOverload<int>(&QComboBox::activated), this, [=](int index) {
    params.put("DeviceModelSelected", selector->itemData(index).toString().toStdString());
    params.remove("CarParamsCache");
  });
}

FeaturesPanel::FeaturesPanel(SettingsWindow *parent) : ListWidget(parent) {
  add_lateral_toggles();
  add_longitudinal_toggles();
  add_extended_controls();

  fs_watch = new ParamWatcher(this);
  QObject::connect(fs_watch, &ParamWatcher::paramChanged, [=](const QString &param_name, const QString &param_value) {
    updateStates();
  });

  connect(uiState(), &UIState::offroadTransition, [=](bool offroad) {
    updateStates();
  });

  updateStates();
}

void FeaturesPanel::showEvent(QShowEvent *event) {
  updateStates();
}

void FeaturesPanel::updateStates() {
  // do fs_watch here
  fs_watch->addParam("LatLCASpeed");

  if (!isVisible()) {
    return;
  }

  // do state change logic here (empty LatLCASpeed falls back to registered default 20 mph)
  const std::string lca_speed_raw = params.get("LatLCASpeed");
  const int lca_speed = lca_speed_raw.empty() ? 20 : std::atoi(lca_speed_raw.c_str());
  lca_sec_toggle->setVisible(lca_speed > 0);
}

void FeaturesPanel::expandToggleDescription(const QString &param) {
  toggles[param.toStdString()]->showDescription();
}

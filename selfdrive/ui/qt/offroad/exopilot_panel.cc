#include "selfdrive/ui/qt/offroad/exopilot_panel.h"
#include "selfdrive/ui/qt/palette.h"
#include "selfdrive/ui/qt/offroad/mapd_areas.h"

#include <cstdlib>
#include <array>
#include <memory>

#include <QFile>
#include <QComboBox>
#include <QFrame>
#include <QLabel>
#include <QProcess>
#include <QDialog>
#include <QListWidget>
#include <QMap>
#include <QVBoxLayout>
#include <QHBoxLayout>

#include "selfdrive/ui/qt/qt_window.h"
#include "selfdrive/ui/qt/widgets/controls.h"
#include "selfdrive/ui/qt/widgets/input.h"
#include "selfdrive/ui/qt/widgets/scrollview.h"
#include "system/hardware/hw.h"

static QWidget *makeDivider(const QString &title) {
  auto *w = new QWidget();
  w->setFixedHeight(52);
  auto *layout = new QHBoxLayout(w);
  layout->setContentsMargins(40, 16, 40, 0);
  layout->setSpacing(16);

  auto makeLine = [&]() {
    auto *l = new QFrame();
    l->setFrameShape(QFrame::HLine);
    l->setFixedHeight(1);
    l->setStyleSheet(QString("background-color: %1;").arg(theme::css(theme::BORDER)));
    return l;
  };

  auto *lbl = new QLabel(title.toUpper());
  lbl->setStyleSheet(QString("font-size: 16px; font-weight: bold; color: %1; letter-spacing: 3px;").arg(theme::css(theme::TEXT_SECONDARY)));
  lbl->setSizePolicy(QSizePolicy::Minimum, QSizePolicy::Preferred);

  layout->addWidget(makeLine(), 1);
  layout->addWidget(lbl, 0, Qt::AlignCenter);
  layout->addWidget(makeLine(), 1);
  return w;
}

void ExoPilotPanel::add_lateral_toggles() {
  std::vector<std::tuple<QString, QString, QString>> toggle_defs{
      {
          "",
          tr("Lateral Control"),
          "",
      },
      {
          "LatALCC",
          tr("Always-on Lane Centering Control (ALCC)"),
          tr("Keeps lane centering while cruise main is on. You can always steer over it, and it needs"
             " the Panda's live authorization."),
      },
      {
          "LatRoadEdgeDetection",
          tr("Road Edge Detection (RED)"),
          tr("Block lane change when road edge is detected."),
      },
      {
          "DLPCurvesEnabled",
          tr("Curve Assist (DLP)"),
          tr("Switch to laneless mode pre-emptively for tight curves."),
      },
      {
          "LCAControllerEnabled",
          tr("Lane Change Assistant (LCA)"),
          tr("Multi-camera blind spot detection for safer lane changes."),
      },
  };
  auto lca_speed_toggle = new ParamSpinBoxControl(
      "LatLCASpeed", tr("Lane Change Assist (LCA) Speed:"),
      tr("Off = Disable Lane Change Assist"), "", 0, 160, 5, tr(" km/h"),
      tr("Off"));
  auto alcc_brake_mode = new ButtonParamControl(
      "ALCCBrakeMode", tr("ALCC Brake Behaviour"),
      tr("What ALCC does when the brake pedal is pressed."
         "\nMaintain: keep steering."
         "\nPause: steer again when the brake is released."
         "\nDisengage: release ALCC until you press LKAS, SET or RESUME, or switch cruise off and on."),
      "", {tr("Maintain"), tr("Pause"), tr("Disengage")});
  // DLAT (Dynamic Lateral Profile) is a default, always-on automatic
  // Laneful/Laneless arbitration -- no user-selectable mode, matching
  // dev/NGP10's design. No panel control by design.

  // Auto Lane Change controls
  auto auto_lane_change_toggle = new ParamControl(
      "AutoLaneChange", tr("Auto Lane Change"),
      tr("Enable automatic lane changes when turn signal is activated."), "",
      this);
  lane_change_delay_slider = new ParamDoubleSpinBoxControl(
      "LaneChangeDelay", tr("Lane Change Delay:"),
      tr("Delay before executing lane change after turn signal activation."),
      "", 0.5, 5.0, 0.1, tr(" s"), tr(""));
  minimum_lane_width_slider = new ParamDoubleSpinBoxControl(
      "MinimumLaneWidth", tr("Minimum Lane Width:"),
      tr("Minimum lane width required for lane change assist."), "", 2.0, 4.0,
      0.1, tr(" m"), tr(""));
  auto one_lane_change_toggle = new ParamControl(
      "OneLaneChange", tr("One Lane Change Only"),
      tr("Limit to one lane change per turn signal activation for safety."), "",
      this);

  QWidget *label = nullptr;
  bool has_toggle = false;

  for (auto &[param, title, desc] : toggle_defs) {
    if (param.isEmpty()) {
      label = new LabelControl(title, "");
      addItem(label);
      addItem(lca_speed_toggle);
      addItem(alcc_brake_mode);
      addItem(auto_lane_change_toggle);
      addItem(lane_change_delay_slider);
      addItem(minimum_lane_width_slider);
      addItem(one_lane_change_toggle);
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

  // If no toggles were added, hide the label
  if (!has_toggle && label) {
    label->hide();
  }
}

void ExoPilotPanel::add_enhanced_perception_toggles() {
  std::vector<std::tuple<QString, QString, QString>> toggle_defs{
      {
          "",
          QString::fromUtf8("🔍 ") + tr("Enhanced Perception"),
          "",
      },
      {
          "StereoEnabled",
          tr("Stereo Depth Perception"),
          tr("Enable stereo vision for 3D object detection and depth "
             "estimation.\nEssential for accurate distance and height "
             "measurements.\nDisabled by default for upstream compatibility."),
      },
      {
          "LeftCameraEnabled",
          tr("Rear Blind-Spot Left Camera"),
          tr("Optional rear blind-spot left camera (AHD/UVC) for lane-change "
             "and blind-spot assist alongside corner radar."),
      },
      {
          "RightCameraEnabled",
          tr("Rear Blind-Spot Right Camera"),
          tr("Optional rear blind-spot right camera (AHD/UVC) for lane-change "
             "and blind-spot assist alongside corner radar."),
      },
      {
          "SideCamerasSwapped",
          tr("Swap Rear Blind-Spot Left/Right Cameras"),
          tr("Enable if the rear blind-spot left and right cameras are "
             "physically installed swapped.\nThis corrects the data output "
             "without rewiring."),
      },
      {
          "GridEnabled",
          tr("Spatial Mapping (gridd)"),
          tr("Enable occupancy grid mapping for spatial awareness.\nCreates "
             "cost map for path planning and obstacle avoidance.\nUses stereo "
             "depth from v4l2d, SceneSeg on NPU Core 1, and optional PP-LiteSeg "
             "on AX650N PCIe.\nDisabled by default for upstream compatibility."),
      },
  };

  QWidget *label = nullptr;
  bool has_toggle = false;

  for (auto &[param, title, desc] : toggle_defs) {
    if (param.isEmpty()) {
      label = new LabelControl(title, "");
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

  // If no toggles were added, hide the label
  if (!has_toggle && label) {
    label->hide();
  }
}

void ExoPilotPanel::add_enhanced_controllers_section() {
  bool has_stereo = params.getBool("StereoEnabled");

  addItem(new LabelControl(QString::fromUtf8("🔮 ") + tr("Enhanced Controllers (Stereo Required)"), ""));

  if (!has_stereo) {
    addItem(new LabelControl(tr("Stereo cameras not detected. Enhanced features unavailable."), ""));
  }

  // Stereo Nudge Toggle
  auto nudge_toggle = new ParamControl(
      "NudgeEnabled",
      tr("Stereo Path Nudge"),
      tr("Enable stereo-based path enhancements:\n"
         "• LatNudge — lateral obstacle avoidance using stereo boundaries\n"
         "• LonNudge — speed reduction based on drivable distance and occupancy"),
      "", this);
  nudge_toggle->setEnabled(has_stereo);
  addItem(nudge_toggle);
  toggles["NudgeEnabled"] = nudge_toggle;

  // AEB Toggle (with warning)
  auto aeb_toggle = new ParamControl(
      "AEBEnabled",
      tr("Automatic Emergency Braking (AEB)"),
      tr("⚠️ SAFETY-CRITICAL: Requires extensive testing.\n"
         "RSS-based emergency braking for collision avoidance.\n"
         "Uses radar + vision + monod detections.\n"
         "Disabled by default - enable only after validation."),
      "", this);
  aeb_toggle->setEnabled(has_stereo);
  addItem(aeb_toggle);
  toggles["AEBEnabled"] = aeb_toggle;
  
  // RCSC Toggle
  auto rcsc_toggle = new ParamControl(
      "RCSCEnabled",
      tr("Road Condition Speed Controller (RCSC)"),
      tr("Detects wet, icy, snowy, or debris-covered roads.\n"
         "Automatically reduces speed for hazardous conditions.\n"
         "Uses surfaced's surface score, else the camera card's road segmentation."),
      "", this);
  rcsc_toggle->setEnabled(has_stereo);
  addItem(rcsc_toggle);
  toggles["RCSCEnabled"] = rcsc_toggle;
}

void ExoPilotPanel::add_longitudinal_toggles() {
  std::vector<std::tuple<QString, QString, QString>> toggle_defs{
      {
          "",
          tr("Speed Control"),
          "",
      },
      {
          "LonExtRadar",
          tr("Use External Radar"),
          tr("See https://github.com/eFiniLan/openpilot-ext-radar-addon for "
             "more information."),
      },

      {
          "VTSCEnabled",
          tr("Vision Turn Speed Control (VTSC)"),
          tr("Slow down for upcoming curves (0-250m) using vision data."),
      },
      {
          "MTSCEnabled",
          tr("Map Turn Speed Control (MTSC)"),
          tr("Slow down for upcoming curves (250-500m) using OSM data."),
      },
      {
          "TLSCEnabled",
          tr("Traffic Light Speed Control (TLSC)"),
          tr("Slow down for yellow/red lights when no lead vehicle is ahead."),
      },
      {
          "MSLCEnabled",
          tr("Map Speed Limit Control (MSLC)"),
          tr("Automatically adjust speed based on posted speed limits from OSM."),
      },
      {
          "TJAEnabled",
          tr("Traffic Jam Assist (TJA)"),
          tr("Gentle acceleration ramp after stops in stop-and-go traffic."),
      },
      {
          "BRSCEnabled",
          tr("Bumpy Road Speed Controller (BRSC)"),
          tr("Reduce speed and acceleration on rough pavement, detected from "
             "vertical IMU acceleration. Recovers gradually a few seconds "
             "after the road smooths out."),
      },
  };

  QWidget *label = nullptr;
  bool has_toggle = false;

  for (auto &[param, title, desc] : toggle_defs) {
    if (param.isEmpty()) {
      label = new LabelControl(title, "");
      addItem(label);
      continue;
    }
    if (param == "LonExtRadar" && !vehicle_has_radar_unavailable) {
      continue;
    }
    has_toggle = true;
    auto toggle = new ParamControl(param, title, desc, "", this);
    bool locked = params.getBool((param + "Lock").toStdString());
    toggle->setEnabled(!locked);
    addItem(toggle);
    toggles[param.toStdString()] = toggle;
  }

  // DLON (Dynamic Longitudinal Profile) is a default, always-on automatic
  // ACC/E2E switch -- no user-selectable mode, matching dev/NGP10's design.
  // No panel control by design: users cannot force pure E2E (Experimental)
  // or pure ACC directly.

  tsc_lat_accel_toggle = new ParamDoubleSpinBoxControl(
      "TSCTargetLatAccel",
      tr("Curve Speed Limit:"),
      tr("Max lateral acceleration for curve speed control. Lower = more cautious."),
      "", 1.0, 2.5, 0.1, tr(" m/s²"), tr(""));
  addItem(tsc_lat_accel_toggle);

  // Offline map areas for mapd (which MTSC / MSLC read): pick, download, keep updated. Shared with NGP10.
  new MapdAreaRows(this, QString());

  // BLE navigation app toggle
  addItem(new ParamControl(
      "NavBleEnabled",
      tr("BLE Navigation App"),
      tr("Bluetooth connection for wireless destination input via mobile app."),
      "", this));

  // NavPilot link features (owner 2026-12-30): each one can be turned off on its own; driving never depends on them.
  for (auto &[param, title, desc] : std::vector<std::tuple<QString, QString, QString>>{
      {"NavPilotWifiShare", tr("NavPilot \u00B7 Share Wi-Fi"), tr("Share the Wi-Fi login with NavPilot over Bluetooth, both ways, so both join the same network. Joins only when not on Wi-Fi.")},
      {"NavPilotLanLink", tr("NavPilot \u00B7 Wi-Fi Link"), tr("Talk to NavPilot over the shared Wi-Fi for bigger data. Bluetooth stays as the fallback. Driving never depends on it.")},
      {"NavPilotCameraView", tr("NavPilot \u00B7 Camera View"), tr("Show the side camera on NavPilot while a blinker is on and the rear camera in reverse.")},
      {"NavPilotRealityView", tr("NavPilot \u00B7 Reality View"), tr("Send lanes, path and the cars around us so NavPilot can draw a 3D view.")},
      {"NavPilotTrafficLights", tr("NavPilot \u00B7 Traffic Lights"), tr("Include the traffic lights the road camera sees in NavPilot's 3D view. Display only.")},
      {"NavPilotTripLog", tr("NavPilot \u00B7 Trip Replay"), tr("Keep a small record of each drive so NavPilot can replay it in 3D. Stored on this device.")},
  }) {
    addItem(new ParamControl(param, title, desc, "", this));
  }

  // If no toggles were added, hide the label
  if (!has_toggle && label) {
    label->hide();
  }
}

void ExoPilotPanel::add_ui_toggles() {
  std::vector<std::tuple<QString, QString, QString>> toggle_defs{
      {
          "",
          tr("UI"),
          "",
      },
      {
          "UIRadarTracks",
          tr("Display Radar Tracks"),
          "",
      },
      {
          "UIRainbow",
          tr("Rainbow Driving Path"),
          tr("Why not?"),
      },
      {
          "UIDisplayMode",
          tr("UI Display Mode"),
          tr("Advanced UI display mode with enhanced visualizations."),
      },
  };
  auto hide_hud = new ParamSpinBoxControl(
      "UIHideHudSpeedKph", tr("Hide HUD When Moves above:"),
      tr("To prevent screen burn-in, hide Speed, MAX Speed, and Steering "
         "Icons when the car moves.\nOff = Stock Behavior"),
      "", 0, 120, 5, tr(" km/h"), tr("Off"));

  QWidget *label = nullptr;
  bool has_toggle = false;

  for (auto &[param, title, desc] : toggle_defs) {
    if (param.isEmpty()) {
      label = new LabelControl(title, "");
      addItem(label);
      addItem(hide_hud);
      has_toggle = true;
      continue;
    }
    if (param == "UIRadarTracks" && !vehicle_has_long_ctrl) {
      continue;
    }

    has_toggle = true;
    auto toggle = new ParamControl(param, title, desc, "", this);
    bool locked = params.getBool((param + "Lock").toStdString());
    toggle->setEnabled(!locked);
    addItem(toggle);
    toggles[param.toStdString()] = toggle;
  }

  // If no toggles were added, hide the label
  if (!has_toggle && label) {
    label->hide();
  }
}

void ExoPilotPanel::add_car_adaptive_toggles() {
  addItem(new LabelControl(tr("Car Adaptive Tuning (CAT)"),
                           tr("Learns and corrects steer ratio and stiffness from real driving data.")));

  auto cat_manual_sr_toggle = new ParamControl(
      "CATManualSREnabled",
      tr("Use Fixed Steer Ratio"),
      tr("Disable learning and apply a fixed steer ratio instead."),
      "", this);
  addItem(cat_manual_sr_toggle);
  toggles["CATManualSREnabled"] = cat_manual_sr_toggle;
}

void ExoPilotPanel::add_recording_controls() {
  auto ensure_bool = [&](const std::string &key, bool val) {
    if (params.get(key).empty()) {
      params.putBool(key, val);
    }
  };

  ensure_bool("RecordEnabled", true);

  addItem(new LabelControl(tr("Recording"),
                           tr("Enable or disable on-road recording")));

  recorders_toggle = new ParamControl(
      "RecordEnabled", tr("Enable On-Road Recording"),
      tr("When enabled and storage is present, recordd runs "
         "automatically for loop recording, impact detection, and snapshots."),
      "", this);
  addItem(recorders_toggle);
}

void ExoPilotPanel::add_calibration_section() {
  addItem(new LabelControl(tr("Camera Calibration"),
                           tr("Factory and runtime camera calibration settings.")));

  // Factory Calibration Status
  bool factory_calibrated = params.getBool("FactoryCalibrated");
  QString factory_status = factory_calibrated ? tr("✓ Calibrated") : tr("✗ Not Calibrated");
  auto factory_status_label = new LabelControl(
      tr("Factory Calibration Status"),
      factory_status);
  addItem(factory_status_label);

  // Runtime calibration reset button
  auto reset_runtime_btn = new ButtonControl(
      tr("Reset Calibration"),
      tr("RESET"),
      tr("Reset on-road calibration. Use after remounting camera."));
  QObject::connect(reset_runtime_btn, &ButtonControl::clicked, [=]() {
    if (uiState()->engaged()) {
      ConfirmationDialog::alert(tr("Disengage to reset calibration"), this);
      return;
    }
    if (ConfirmationDialog::confirm(tr("Reset runtime calibration? Factory intrinsics are preserved."), tr("Reset"), this)) {
      params.remove("CalibrationParams");
      params.remove("CameraCalibrationParams");
      params.putBool("OnroadCycleRequested", true);
    }
  });
  addItem(reset_runtime_btn);
}

void ExoPilotPanel::add_gps_rtk_toggles() {
  addItem(new LabelControl(tr("🛰 GPS / RTK Corrections"),
                           tr("Requires u-blox ZED-F9P-04B on UART7 "
                              "and an NTRIP-capable internet connection for RTK Fixed mode.")));

  auto rtk_toggle = new ParamControl(
      "RTKEnabled",
      tr("Enable RTK GPS"),
      tr("Activate centimeter-level positioning via u-blox ZED-F9P-04B.\n"
         "Baud is auto-negotiated from 38400 (factory) to 115200 on boot."),
      "", this);
  addItem(rtk_toggle);
  toggles["RTKEnabled"] = rtk_toggle;

  auto ntrip_toggle = new ParamControl(
      "NTRIPEnabled",
      tr("Enable NTRIP Corrections"),
      tr("Receive RTCM3.3 differential corrections for RTK Fixed mode."),
      "", this);
  addItem(ntrip_toggle);
  toggles["NTRIPEnabled"] = ntrip_toggle;
}

void ExoPilotPanel::add_vehicle_platform_section() {
  addItem(new LabelControl(tr("Vehicle Platform"),
                           tr("Select your vehicle size category for baseline physics tuning.")));

  // Vehicle type options (ordered by size)
  const std::vector<QString> vehicle_types = {
    tr("A-Hatch"),    // Micro hatchback (Seagull, etc.)
    tr("B-Hatch"),    // Small hatchback (Dolphin, MG4, etc.)
    tr("B-Sedan"),    // Small sedan
    tr("B-SUV"),      // Small SUV (Aion Y, Yuan Up, etc.)
    tr("C-Sedan"),    // Compact sedan (Qin Plus, Aion S, etc.)
    tr("C-SUV"),      // Compact SUV (Atto 3, Song Plus, etc.)
    tr("D-Sedan"),    // Mid-size sedan (Han, Model 3, P7, etc.)
    tr("D-SUV"),      // Mid-size SUV (Model Y, Tang, G6, etc.)
    tr("E-SUV"),      // Full-size SUV (L7/L8/L9, ES8, etc.)
    tr("MPV"),        // Minivan / people mover (D9, X9, Mega, etc.)
  };

  QString current_type = QString::fromStdString(params.get("VehicleType"));
  if (current_type.isEmpty()) {
    current_type = "SUV_C";
    params.put("VehicleType", current_type.toStdString());
  }

  // Map param value to display name
  auto param_to_display = [](const QString &param) -> QString {
    static const QMap<QString, QString> map = {
      {"HATCH_A", QObject::tr("A-Hatch")},
      {"HATCH_B", QObject::tr("B-Hatch")},
      {"SEDAN_B", QObject::tr("B-Sedan")},
      {"SUV_B", QObject::tr("B-SUV")},
      {"SEDAN_C", QObject::tr("C-Sedan")},
      {"SUV_C", QObject::tr("C-SUV")},
      {"SEDAN_D", QObject::tr("D-Sedan")},
      {"SUV_D", QObject::tr("D-SUV")},
      {"SUV_E", QObject::tr("E-SUV")},
      {"MPV", QObject::tr("MPV")},
    };
    return map.value(param, param);
  };

  auto display_to_param = [](const QString &display) -> QString {
    static const QMap<QString, QString> map = {
      {QObject::tr("A-Hatch"), "HATCH_A"},
      {QObject::tr("B-Hatch"), "HATCH_B"},
      {QObject::tr("B-Sedan"), "SEDAN_B"},
      {QObject::tr("B-SUV"), "SUV_B"},
      {QObject::tr("C-Sedan"), "SEDAN_C"},
      {QObject::tr("C-SUV"), "SUV_C"},
      {QObject::tr("D-Sedan"), "SEDAN_D"},
      {QObject::tr("D-SUV"), "SUV_D"},
      {QObject::tr("E-SUV"), "SUV_E"},
      {QObject::tr("MPV"), "MPV"},
    };
    return map.value(display, display);
  };

  auto vehicle_type_btn = new ButtonControl(
      tr("Vehicle Type"),
      param_to_display(current_type),
      tr("Vehicle size category for baseline physics. CAT will refine automatically."));

  QObject::connect(vehicle_type_btn, &ButtonControl::clicked, [=]() {
    QDialog dialog(this);
    dialog.setWindowTitle(tr("Select Vehicle Type"));
    dialog.setStyleSheet("QDialog { background-color: #1a1a1a; }");

    QVBoxLayout *layout = new QVBoxLayout(&dialog);
    QListWidget *list = new QListWidget(&dialog);
    list->setStyleSheet(R"(
      QListWidget {
        background-color: #2a2a2a;
        color: #E4E4E4;
        font-size: 24px;
        border-radius: 10px;
        padding: 10px;
      }
      QListWidget::item {
        padding: 15px;
        border-bottom: 1px solid #3a3a3a;
      }
      QListWidget::item:selected {
        background-color: #33Ab4C;
      }
    )");

    for (const QString &type : vehicle_types) {
      list->addItem(type);
    }

    // Select current item
    QString current_display = param_to_display(QString::fromStdString(params.get("VehicleType")));
    for (int i = 0; i < list->count(); ++i) {
      if (list->item(i)->text() == current_display) {
        list->setCurrentRow(i);
        break;
      }
    }

    layout->addWidget(list);
    dialog.setLayout(layout);
    dialog.resize(450, 500);

    QObject::connect(list, &QListWidget::itemClicked, [&](QListWidgetItem *item) {
      QString selected = display_to_param(item->text());
      params.put("VehicleType", selected.toStdString());
      vehicle_type_btn->setText(param_to_display(selected));
      dialog.accept();
    });

    dialog.exec();
  });

  addItem(vehicle_type_btn);
}

void ExoPilotPanel::add_device_toggles() {
  std::vector<std::tuple<QString, QString, QString>> toggle_defs{
      {
          "",
          tr("Device"),
          "",
      },
      {
          "DeviceIsRhd",
          tr("Right-Hand Drive Mode"),
          tr("Follow right-hand traffic rules (right-seat driver)."),
      },
      {
          "DeviceBeep",
          tr("Warning Beep"),
          "",
      }};
  std::vector<QString> audible_alert_mode_texts{tr("Std."), tr("Warning"),
                                                tr("Off")};
  ButtonParamControl *audible_alert_mode_setting = new ButtonParamControl(
      "DeviceAudibleAlertMode", tr("Alert Sound"),
      tr("Std - all alerts. Warning - warnings only. Off - silent."),
      "", audible_alert_mode_texts);

  auto auto_shutdown_toggle = new ParamSpinBoxControl(
      "DeviceAutoShutdownIn", tr("Auto Shutdown In:"),
      tr("0 mins = Immediately"), "", -5, 300, 5, tr(" mins"), tr("Off"));

  QWidget *label = nullptr;
  bool has_toggle = false;

  for (auto &[param, title, desc] : toggle_defs) {
    if (param.isEmpty()) {
      label = new LabelControl(title, "");
      addItem(label);
      addItem(auto_shutdown_toggle);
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
  addItem(audible_alert_mode_setting);
  has_toggle = true;

  // If no toggles were added, hide the label
  if (!has_toggle && label) {
    label->hide();
  }
}

ExoPilotPanel::ExoPilotPanel(SettingsWindow *parent) : ListWidget(parent) {
  is_metric = params.getBool("IsMetric");
  auto cp_bytes = params.get("CarParamsPersistent");
  if (!cp_bytes.empty()) {
    AlignedBuffer aligned_buf;
    capnp::FlatArrayMessageReader cmsg(
        aligned_buf.align(cp_bytes.data(), cp_bytes.size()));
    cereal::CarParams::Reader CP = cmsg.getRoot<cereal::CarParams>();
    vehicle_has_long_ctrl = hasLongitudinalControl(CP);
    vehicle_has_radar_unavailable = CP.getRadarUnavailable();
  }

  // Ensure always-on features: safety-critical and background daemons
  auto ensure_on = [&](const char *key) {
    if (params.get(key).empty()) params.putBool(key, true);
  };
  ensure_on("MapdEnabled");    // auto-started by MTSC/MSLC/NAV
  ensure_on("CATEnabled");     // always learns from driving
  ensure_on("BSDEnabled");     // safety: blind spot detection always active
  // driveractivityd is always registered onroad; there is no monitoring-off key.

  // ── DRIVING ─────────────────────────────────────────
  addItem(makeDivider(QString::fromUtf8("🚗  ") + tr("Driving")));
  add_lateral_toggles();
  add_longitudinal_toggles();
  add_safety_toggles();

  // ── ASSISTANCE ───────────────────────────────────────
  addItem(makeDivider(QString::fromUtf8("👁  ") + tr("Assistance")));
  add_driver_toggles();

  // ── DISPLAY ──────────────────────────────────────────
  addItem(makeDivider(QString::fromUtf8("🖥  ") + tr("Display")));
  add_ui_toggles();

  // ── DEVICE ───────────────────────────────────────────
  addItem(makeDivider(QString::fromUtf8("⚙️  ") + tr("Device")));
  add_recording_controls();
  add_device_toggles();

  // ── SETUP ────────────────────────────────────────────
  addItem(makeDivider(QString::fromUtf8("🔧  ") + tr("Setup")));
  add_calibration_section();
  add_car_adaptive_toggles();

  fs_watch = new ParamWatcher(this);

  // Register all watched params once in the constructor
  for (const char *p : {
    "LatLCASpeed", "LonExtRadar",
    "VTSCEnabled", "MTSCEnabled", "NavBleEnabled",
    "LCAControllerEnabled",
    "AutoLaneChange", "LaneChangeDelay", "MinimumLaneWidth", "OneLaneChange",
    "UIDisplayMode",
    "MSLCEnabled",
    "MultiCameraCalibEnabled", "FactoryCalibrated",
    "RearCameraEnabled",
  }) {
    fs_watch->addParam(p);
  }

  QObject::connect(fs_watch, &ParamWatcher::paramChanged,
                   [=](const QString &param_name, const QString &param_value) {
                     updateStates();
                   });

  connect(uiState(), &UIState::offroadTransition, [=](bool offroad) {
    is_onroad = !offroad;
    updateStates();
  });

  updateStates();
}

void ExoPilotPanel::showEvent(QShowEvent *event) { updateStates(); }

void ExoPilotPanel::updateStates() {
  if (!isVisible()) return;

  if (vehicle_has_long_ctrl) {
  }

  tsc_lat_accel_toggle->setVisible(params.getBool("VTSCEnabled") || params.getBool("MTSCEnabled"));
}

void ExoPilotPanel::add_safety_toggles() {
  addItem(new LabelControl(
      tr("Safety"),
      tr("Blind spot detection and driver safety.")));

  auto monitor_row = new QWidget(this);
  auto monitor_layout = new QHBoxLayout(monitor_row);
  monitor_layout->addWidget(new QLabel(tr("SAM · Steering Activity Decay"), monitor_row));
  auto monitor_policy = new QComboBox(monitor_row);
  monitor_policy->addItem(tr("Relaxed (legacy)"), "relaxed");
  monitor_policy->addItem(tr("Tight"), "tight");
  monitor_policy->setCurrentIndex(std::max(0, monitor_policy->findData(
    QString::fromStdString(params.get("DriverActivityPolicy")))));
  monitor_layout->addWidget(monitor_policy);
  addItem(monitor_row);
  connect(monitor_policy, qOverload<int>(&QComboBox::activated), this, [=](int index) {
    params.put("DriverActivityPolicy", monitor_policy->itemData(index).toString().toStdString());
  });

  // BSD chime — user audio preference (BSD itself is always on)
  auto bsd_chime_toggle = new ParamControl(
      "BSDChimeEnabled",
      tr("BSD Warning Chime"),
      tr("Audible warning when a fast-approaching vehicle enters the blind spot."),
      "", this);
  addItem(bsd_chime_toggle);

  // BEV Widget toggle
  auto bev_toggle = new ParamControl(
      "BEVWidgetEnabled",
      tr("Bird's Eye View (BEV)"),
      tr("Top-down view of vehicle and surrounding objects on the driving screen."),
      "", this);
  addItem(bev_toggle);

}

void ExoPilotPanel::add_voice_ai_toggles() {
  addItem(new LabelControl(
      QString::fromUtf8("🎤 ") + tr("Voice Input"),
      tr("On-board 2-mic pair, processed locally (beamformer + voice-activity detection). Offline.")));

  auto voice_toggle = new ParamControl(
      "VoiceEnabled",
      tr("Voice Input (Local)"),
      tr("On-device microphone beamforming and voice-activity detection. Offline; no wake word, speech-to-text or cloud assistant yet."),
      "", this);
  addItem(voice_toggle);
  toggles["VoiceEnabled"] = voice_toggle;
}

void ExoPilotPanel::add_driver_toggles() {
  addItem(new LabelControl(
      tr("Driver Attention"),
      tr("Attention monitoring via steering torque and rear camera.")));

  // Rear camera toggle (display preference only — driver monitor always runs)
  auto rear_cam_toggle = new ParamControl(
      "RearCameraEnabled",
      tr("Rear Camera"),
      tr("USB rear camera for reverse view. Shows when reverse gear engaged."),
      "", this);
  addItem(rear_cam_toggle);
  toggles["RearCameraEnabled"] = rear_cam_toggle;
}

void ExoPilotPanel::add_monod_toggles() {
  addItem(new LabelControl(
      QString::fromUtf8("📷 ") + tr("Hailo Long-Range Detection (MonoD)"),
      tr("Hailo-8 NPU-based long-range object detection using tele_road camera.")));

  // Master toggle
  auto monod_toggle = new ParamControl(
      "MonoDEnabled",
      tr("Enable Long-Range Detection"),
      tr("Activate Hailo-8 inference for distant object detection."
         "\nExtends detection range to 500m using 16mm tele_road camera."),
      "", this);
  addItem(monod_toggle);
  toggles["MonoDEnabled"] = monod_toggle;

  // Scene segmentation toggle
  auto sceneseg_toggle = new ParamControl(
      "MonoDSceneSegEnabled",
      tr("Enable Scene Segmentation"),
      tr("Run PP-LiteSeg on tele_road feed for semantic understanding."),
      "", this);
  addItem(sceneseg_toggle);
  toggles["MonoDSceneSegEnabled"] = sceneseg_toggle;

  // Camera toggles
  auto wide_toggle = new ParamControl(
      "MonoDWideEnabled",
      tr("Enable 1.7mm Wide Camera"),
      tr("Use ultra-wide camera for close-range blind spot coverage."),
      "", this);
  addItem(wide_toggle);
  toggles["MonoDWideEnabled"] = wide_toggle;

  auto tele_toggle = new ParamControl(
      "MonoDTeleEnabled",
      tr("Enable 16mm TeleRoad Camera"),
      tr("Use tele_road camera for long-range detection (primary MonoD input)."),
      "", this);
  addItem(tele_toggle);
  toggles["MonoDTeleEnabled"] = tele_toggle;

  // YOLO confidence threshold
  auto yolo_conf = new ParamDoubleSpinBoxControl(
      "MonoDYoloConf",
      tr("YOLO Confidence Threshold:"),
      tr("Minimum confidence for object detection. Lower = more detections but more false positives."),
      "", 0.1, 0.9, 0.05, "", "", 0.5);
  addItem(yolo_conf);

  // Max tracks
  auto max_tracks = new ParamSpinBoxControl(
      "MonoDMaxTracks",
      tr("Max Tracked Objects:"),
      tr("Maximum number of objects to track simultaneously."),
      "", 16, 128, 8, "", "", 64);
  addItem(max_tracks);
}

void ExoPilotPanel::add_pointcloud_toggles() {
  addItem(new LabelControl(
      QString::fromUtf8("☁️ ") + tr("3D Point Cloud Recording"),
      tr("Record 3D point clouds for fleet digital twin. Non-critical for driving.")));

  // Master toggle
  auto pc_toggle = new ParamControl(
      "PointcloudEnabled",
      tr("Enable Point Cloud Recording"),
      tr("Save 3D reconstructions from stereo depth to SD card."
         "\nUsed for fleet mapping and digital twin generation."
         "\nDoes not affect core ADAS functionality."),
      "", this);
  addItem(pc_toggle);
  toggles["PointcloudEnabled"] = pc_toggle;

  // Recording rate
  auto pc_rate = new ParamSpinBoxControl(
      "PointcloudRateHz",
      tr("Recording Rate (Hz):"),
      tr("Frame rate for point cloud capture. Higher = more data but more storage."),
      "", 1, 20, 1, " Hz", "", 5);
  addItem(pc_rate);

  // Max storage
  auto pc_storage = new ParamDoubleSpinBoxControl(
      "PointcloudMaxGB",
      tr("Max Storage (GB):"),
      tr("Maximum storage for point clouds. Oldest data auto-deleted when exceeded."),
      "", 1.0, 32.0, 0.5, " GB", "", 4.0);
  addItem(pc_storage);

  // GPU acceleration toggle
  auto pc_gpu = new ParamControl(
      "PointcloudUseGPU",
      tr("Use GPU Acceleration"),
      tr("Use Mali GPU for 3D reprojection. Faster but uses GPU resources."
         "\nFalls back to CPU if GPU unavailable."),
      "", this);
  addItem(pc_gpu);
  toggles["PointcloudUseGPU"] = pc_gpu;
}

void ExoPilotPanel::add_globald_toggles() {
  addItem(new LabelControl(
      QString::fromUtf8("🌍 ") + tr("Global Localization"),
      tr("Map-based position refinement using OSM and SGM point cloud matching.")));

  // Master toggle
  auto globald_toggle = new ParamControl(
      "GlobaldEnabled",
      tr("Enable Global Localization"),
      tr("Fuse GPS with OSM road data and SGM point cloud matching."
         "\nProvides accurate lane-level positioning without RTK."),
      "", this);
  addItem(globald_toggle);
  toggles["GlobaldEnabled"] = globald_toggle;

  // SGM Localizer toggle
  auto sgm_localizer_toggle = new ParamControl(
      "SGMLocalizerEnabled",
      tr("Enable SGM Point Cloud Matching"),
      tr("Match live stereo point clouds against SGM 3D map tiles."
         "\nRequires pre-built SGM map tiles in /data/maps/sgm/"),
      "", this);
  addItem(sgm_localizer_toggle);
  toggles["SGMLocalizerEnabled"] = sgm_localizer_toggle;

  // SGM Mode
  auto sgm_mode = new ButtonParamControl(
      "SGMMode",
      tr("SGM Matching Mode"),
      tr("Select localization mode:"
         "\nLive - Match against live point clouds only"
         "\nMap - Match against pre-built SGM tiles only"
         "\nFused - Combine both sources for best accuracy"),
      "", {tr("Live"), tr("Map"), tr("Fused")});
  addItem(sgm_mode);

  // Confidence threshold
  auto sgm_conf = new ParamDoubleSpinBoxControl(
      "SGMConfidenceThreshold",
      tr("Match Confidence Threshold:"),
      tr("Minimum confidence for SGM position match. Higher = more reliable but fewer matches."),
      "", 0.3, 0.95, 0.05, "", "", 0.7);
  addItem(sgm_conf);

  // Max range
  auto sgm_range = new ParamDoubleSpinBoxControl(
      "SGMMaxRange",
      tr("Max Matching Range (m):"),
      tr("Maximum search radius for point cloud matching."),
      "", 20.0, 200.0, 10.0, " m", "", 100.0);
  addItem(sgm_range);

  // Auto tile download toggle (for navigation)
  auto auto_tile_toggle = new ParamControl(
      "AutoTileEnabled",
      tr("Auto-Download Map Tiles"),
      tr("Automatically download OSM and SGM tiles based on GPS location."
         "\nRequires internet connection."),
      "", this);
  addItem(auto_tile_toggle);
  toggles["AutoTileEnabled"] = auto_tile_toggle;

  auto wifi_only_toggle = new ParamControl(
      "AutoTileWifiOnly",
      tr("WiFi-Only Downloads"),
      tr("Only auto-download tiles when connected to WiFi to save cellular data."),
      "", this);
  addItem(wifi_only_toggle);
  toggles["AutoTileWifiOnly"] = wifi_only_toggle;
}

void ExoPilotPanel::add_surface_toggles() {
  addItem(new LabelControl(
      QString::fromUtf8("🛣️ ") + tr("Surface Quality Mapping"),
      tr("Road surface condition detection and longitudinal control tuning.")));

  // Grid resolution
  auto grid_res = new ParamDoubleSpinBoxControl(
      "SurfaceGridResolution",
      tr("Grid Resolution (m):"),
      tr("Size of each grid cell for surface quality mapping."),
      "", 0.1, 1.0, 0.05, " m", "", 0.25);
  addItem(grid_res);

  // Grid range
  auto grid_range = new ParamDoubleSpinBoxControl(
      "SurfaceGridRange",
      tr("Grid Forward Range (m):"),
      tr("How far ahead to map surface conditions."),
      "", 30.0, 150.0, 10.0, " m", "", 60.0);
  addItem(grid_range);

  // Grid width
  auto grid_width = new ParamDoubleSpinBoxControl(
      "SurfaceGridWidth",
      tr("Grid Width (m):"),
      tr("Lateral coverage of surface quality grid."),
      "", 10.0, 60.0, 5.0, " m", "", 30.0);
  addItem(grid_width);

  // Long horizon toggle
  auto long_horizon = new ParamControl(
      "SurfaceLongHorizon",
      tr("Enable Long Horizon"),
      tr("Extend surface quality detection to 100m for highway comfort."
         "\nUses more GPU resources."),
      "", this);
  addItem(long_horizon);
  toggles["SurfaceLongHorizon"] = long_horizon;
}

void ExoPilotPanel::expandToggleDescription(const QString &param) {
  toggles[param.toStdString()]->showDescription();
}

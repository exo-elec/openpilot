"""One-time move of saved params to their unprefixed names (owner decision 2026-11-12: no product prefix).

Params are plain files under Params().get_param_path(); the old names are no longer registered, so they cannot be
read through the Params API. The stored files are renamed before the manager reads anything. A value already saved
under the new name wins and the stale old file is dropped. Several old names map to one key where two settings of
the same feature were merged (ngp_lon_mtsc and EOPMTSCEnabled -> MTSCEnabled); the newest file wins.

Two sources of old names: RENAMED (NGP10's ngp_<name> keys and its EOP<name> keys) and every key ExoPilot adds
(exopilot/common/param_names.py FORK_KEYS) saved as EOP<name>. This replaces the earlier migration that moved fork params
*to* EOP<Feature><Param> (e.g. QuietMode -> EOPQuietMode); those names are unprefixed again.
"""
import math
import os

from exopilot.common.param_names import FORK_KEYS, OLD_PREFIX

MAX_SLC_OFFSET_KPH = 30.0

RENAMED = {
  "EOPDDSCEnabled": "DDSCEnabled",
  "EOPMSLCEnabled": "MSLCEnabled",
  "EOPMTSCEnabled": "MTSCEnabled",
  "EOPPathdNudgesEnabled": "PathdNudgesEnabled",
  "EOPRCDEnabled": "RCSCEnabled",
  "RCDEnabled": "RCSCEnabled",
  "EOPTLSCEnabled": "TLSCEnabled",
  "ngp_dashboard_enabled": "DashboardEnabled",
  "ngp_device_audible_mode": "AlertSoundMode",
  "ngp_device_logger_delay_seconds": "LoggerStartDelay",
  "ngp_device_shutdown_minutes": "OffroadShutdownMinutes",
  "ngp_device_vehicle_list": "VehicleModelList",
  "ngp_device_vehicle_selected": "DeviceModelSelected",
  "ngp_dm_policy": "DriverActivityPolicy",
  "ngp_dpp_max_mode": "DPPMaxMode",
  "ngp_lat_alcc": "LatALCC",
  "ngp_lat_blinker_pause_mph": "BlinkerPauseLateralSpeed",
  "ngp_lat_cat": "CATEnabled",
  "ngp_lat_dlp_curves": "DLPCurvesEnabled",
  "ngp_lat_edge_guard": "RedControllerEnabled",
  "ngp_lat_lca_auto_sec": "AutoLaneChangeDelay",
  "ngp_lat_lca_gap_eval": "LCAGapEvalEnabled",
  "ngp_lat_lca_lane_width": "LCALaneWidthEnabled",
  "ngp_lat_lca_speed": "LatLCASpeed",
  "ngp_lat_pathd": "PathdLateral",
  "ngp_lat_road_edge_detection": "LatRoadEdgeDetection",
  "ngp_lat_soc": "SOCControllerEnabled",
  "ngp_lat_turn_desire_mph": "TurnDesireSpeed",
  "ngp_lon_accel_profile": "AccelerationProfile",
  "ngp_lon_adaptive_gap": "AdaptiveGapEnabled",
  "ngp_lon_brsc": "BRSCEnabled",
  "ngp_lon_cutin": "CutInSpeedEnabled",
  "ngp_lon_ddsc": "DDSCEnabled",
  "ngp_lon_dlon_curves": "DLONCurvesEnabled",
  "ngp_lon_dlon_force_stops": "DLONForceStopsEnabled",
  "ngp_lon_dlon_lane_confidence": "DLONLaneConfidenceEnabled",
  "ngp_lon_dlon_low_speed": "DLONLowSpeedEnabled",
  "ngp_lon_dlon_navigation": "DLONNavigationEnabled",
  "ngp_lon_dlon_signal": "DLONSignalEnabled",
  "ngp_lon_dlon_slow_lead": "DLONSlowLeadEnabled",
  "ngp_lon_dlon_speed_limit": "DLONSpeedLimitEnabled",
  "ngp_lon_dlon_stop_prediction": "DLONStopPredictionEnabled",
  "ngp_lon_drive_mode": "DriveMode",
  "ngp_lon_green_light": "GreenLightAlert",
  "ngp_lon_lc_lead_handoff": "LCAdjacentLeadHandoff",
  "ngp_lon_lead_departure": "LeadDepartAlert",
  "ngp_lon_mslc": "MSLCEnabled",
  "ngp_lon_mtsc": "MTSCEnabled",
  "ngp_lon_nslc": "NSLCEnabled",
  "ngp_lon_pathd": "PathdLongitudinal",
  "ngp_lon_rcd": "RCSCEnabled",
  "ngp_lon_speed_offset_kph": "SpeedLimitOffset",
  "ngp_lon_tlsc": "TLSCEnabled",
  "ngp_lon_vtsc": "VTSCEnabled",
  "ngp_map_enabled": "MapdEnabled",
  "ngp_monod_enabled": "MonoDEnabled",
  "ngp_monod_hz": "MonoDHz",
  "ngp_pathd_enabled": "PathdEnabled",
  "ngp_pathd_nudges": "PathdNudgesEnabled",
  "ngp_trip_a_start_distance": "TripAStartDistance",
  "ngp_trip_a_start_time": "TripAStartTime",
  "ngp_trip_b_start_distance": "TripBStartDistance",
  "ngp_trip_b_start_time": "TripBStartTime",
  "ngp_trip_daily_stats": "TripDailyStats",
  "ngp_trip_last_distance": "TripLastDistance",
  "ngp_trip_last_duration": "TripLastDuration",
  "ngp_trip_last_max_accel": "TripLastMaxAccel",
  "ngp_trip_last_override_free_distance": "TripLastOverrideFreeDistance",
  "ngp_trip_last_personality_time": "TripLastPersonalityTime",
  "ngp_trip_lifetime_engagement_ratio": "TripLifetimeEngagementRatio",
  "ngp_trip_total_distance": "TripTotalDistance",
  "ngp_trip_total_drives": "TripTotalDrives",
  "ngp_trip_uptime_engaged": "TripUptimeEngaged",
  "ngp_trip_uptime_onroad": "TripUptimeOnroad",
  "ngp_tripd_enabled": "TripdEnabled",
  "ngp_ui_brightness": "UIBrightness",
  "ngp_ui_hide_hud_speed_kph": "UIHideHudSpeedKph",
}


def _moves():
  yield from sorted(RENAMED.items())
  yield from ((OLD_PREFIX + name, name) for name in sorted(FORK_KEYS))


def _safe_mtime(path: str) -> float:
  try:
    return os.stat(path).st_mtime
  except OSError:
    return -1.0


def _atomic_write_text(dst: str, text: str) -> None:
  tmp = f"{dst}.tmp.{os.getpid()}"
  try:
    with open(tmp, 'w') as f:
      f.write(text)
      f.flush()
      os.fsync(f.fileno())
    os.replace(tmp, dst)
    try:
      dir_fd = os.open(os.path.dirname(dst) or '.', os.O_RDONLY)
      try:
        os.fsync(dir_fd)
      finally:
        os.close(dir_fd)
    except OSError:
      pass
  except OSError:
    try:
      if os.path.lexists(tmp):
        os.remove(tmp)
    except OSError:
      pass
    raise


def migrate_renamed_params(param_dir: str) -> list[str]:
  """Rename stored old-name params to their new names. Returns the old names that were moved."""
  migrated = []
  by_new: dict[str, list[str]] = {}
  for old, new in dict.fromkeys(_moves()):
    by_new.setdefault(new, []).append(old)
  for new, olds in sorted(by_new.items()):
    dst = os.path.join(param_dir, new)
    existing = [old for old in olds if os.path.lexists(os.path.join(param_dir, old))]
    if not existing:
      continue
    # Newest legacy file wins (ties prefer ngp_* over EOP* on NGP10)
    existing.sort(key=lambda k: (_safe_mtime(os.path.join(param_dir, k)), 1 if k.startswith('ngp_') else 0), reverse=True)
    for idx, old in enumerate(existing):
      src = os.path.join(param_dir, old)
      try:
        if idx == 0 and not os.path.lexists(dst):
          os.replace(src, dst)
          migrated.append(old)
        else:
          os.remove(src)
      except OSError:
        continue
  if _split_slc_offsets(param_dir):
    migrated.append(SLC_OFFSET_STRINGS[0])
  return migrated


# MSLC's offsets were one string, "5,5,5,5,5,5,5" km/h (saved under any of these names); now SLCOffset1..7, one FLOAT each.
SLC_OFFSET_STRINGS = ("SharedSLCOffsets", "EOPSharedSLCOffsets", "ngp_lon_slc_offsets")


def _split_slc_offsets(param_dir: str) -> bool:
  found = [os.path.join(param_dir, n) for n in SLC_OFFSET_STRINGS if os.path.lexists(os.path.join(param_dir, n))]
  if not found:
    return False
  parts: list[str] = []
  for src in found:
    try:
      with open(src) as f:
        raw_parts = f.read().strip().split(',')
      if any(p.strip() for p in raw_parts):
        parts = raw_parts
        break
    except (OSError, UnicodeDecodeError):
      continue
  for i, raw in enumerate(parts[:7]):
    dst = os.path.join(param_dir, f"SLCOffset{i + 1}")
    try:
      value = float(raw)
    except ValueError:
      continue
    if not math.isfinite(value):
      continue
    value = max(-MAX_SLC_OFFSET_KPH, min(MAX_SLC_OFFSET_KPH, value))
    if not os.path.lexists(dst):
      try:
        _atomic_write_text(dst, str(value))
      except OSError:
        continue
  for src in found:
    try:
      os.remove(src)
    except OSError:
      pass
  return True

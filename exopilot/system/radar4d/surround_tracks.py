"""BLE 3D tracks -> canonical surround objects and a planar BSD view."""
import math
from exopilot.selfdrive.controls.lib.radar2d import ground_range
from openpilot.selfdrive.controls.radar_corner_geometry import corner_local_to_vehicle_frame, encode_corner_track_id


def surround_tracks(objects, poses):
  result = []
  for obj in objects:
    horizontal = ground_range(float(obj.rangM), float(obj.elevationDeg))
    pose = (poses or {}).get(obj.corner)
    if pose is None or not math.isfinite(horizontal) or horizontal <= 0 or not math.isfinite(obj.azimuthDeg):
      continue
    x, y = corner_local_to_vehicle_frame(horizontal, obj.azimuthDeg, pose)
    # Current confirmed poses provide planar mounting geometry. Height remains
    # measured relative to the leveled sensor plane; do not invent mount height.
    z = float(obj.rangM) * math.sin(math.radians(obj.elevationDeg))
    planar_range = math.hypot(x, y)
    result.append(dict(trackId=encode_corner_track_id(obj.corner, obj.trackId),
                       rangM=math.hypot(planar_range, z), azimuth=math.degrees(math.atan2(y, x)),
                       elevation=math.degrees(math.atan2(z, planar_range)), vRel=float(obj.vRel),
                       aRel=math.nan, snrDb=float(obj.snrDb), existenceProb=0.0,
                       pointCount=0, corner=int(obj.corner), source=1,
                       sensorRangeM=float(obj.rangM), sensorElevationDeg=float(obj.elevationDeg)))
  return result


MAX_TRACK_RANGE_M = 65.0
SNR_REF_DB = 25.0
CONFIDENCE_BASE = 0.5
CONFIDENCE_BOOST = 0.35


def tracked_obstacles(objects):
  result = []
  for obj in objects:
    horizontal = ground_range(float(obj.rangM), float(getattr(obj, 'elevation', 0.0)))
    if not 0 < horizontal <= MAX_TRACK_RANGE_M:
      continue
    azimuth = math.radians(obj.azimuth)
    snr_db = float(getattr(obj, 'snrDb', math.nan))
    snr_frac = min(max(snr_db / SNR_REF_DB, 0.0), 1.0) if math.isfinite(snr_db) else 0.0
    conf = CONFIDENCE_BASE + snr_frac * CONFIDENCE_BOOST
    result.append(dict(dRel=horizontal * math.cos(azimuth), yRel=horizontal * math.sin(azimuth),
                       vRel=float(obj.vRel), aRel=float(obj.aRel), trackId=int(obj.trackId),
                       confidence=conf, prob=conf, obstacleType=0, dynProp=int(obj.dynProp),
                       length=float(obj.lengthM), width=float(obj.widthM), ttcS=math.nan, ttcValid=False))
  return result

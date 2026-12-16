import math
from types import SimpleNamespace as NS
from exopilot.system.radar4d.surround_tracks import surround_tracks, tracked_obstacles


def track(corner=0, elevation=60):
  return NS(corner=corner, trackId=7, rangM=10, azimuthDeg=0, elevationDeg=elevation, vRel=-2, snrDb=20)


def test_ble_3d_track_retains_elevation_and_projects_ground_geometry():
  result = surround_tracks([track()], {0: (1, 2, 0)})
  assert len(result) == 1
  obj = result[0]
  assert math.isclose(obj['rangM'], math.sqrt(6**2 + 2**2 + (10 * math.sin(math.radians(60)))**2))
  assert obj['sensorElevationDeg'] == 60 and obj['sensorRangeM'] == 10
  assert obj['source'] == 1 and obj['pointCount'] == 0
  assert 'lengthM' not in obj and 'heightM' not in obj
  obj.update(dynProp=1, lengthM=0, widthM=0)
  obstacles = tracked_obstacles([NS(**obj)])
  assert math.isclose(obstacles[0]['dRel'], 6)
  assert math.isclose(obstacles[0]['yRel'], 2)
  assert not obstacles[0]['ttcValid']


def test_unplaced_and_invalid_tracks_are_dropped_and_corner_ids_do_not_collide():
  assert not surround_tracks([track()], None)
  assert not surround_tracks([track(elevation=math.nan)], {0: (0, 0, 0)})
  result = surround_tracks([track(0), track(1)], {0: (0, 0, 0), 1: (0, 0, 0)})
  assert result[0]['trackId'] != result[1]['trackId']


def test_highway_range_and_snr_weighted_confidence():
  # 48 m highway overtaking vehicle passes through (60 m CornerPilot highway chirp), 70 m dropped
  near_48 = NS(rangM=48.0, azimuth=175.0, elevation=0.0, vRel=-12.0, aRel=math.nan,
               trackId=101, dynProp=1, lengthM=0.0, widthM=0.0, snrDb=25.0)
  coasting = NS(rangM=15.0, azimuth=160.0, elevation=0.0, vRel=-4.0, aRel=math.nan,
                trackId=102, dynProp=1, lengthM=0.0, widthM=0.0, snrDb=math.nan)
  too_far = NS(rangM=70.0, azimuth=175.0, elevation=0.0, vRel=-12.0, aRel=math.nan,
               trackId=103, dynProp=1, lengthM=0.0, widthM=0.0, snrDb=25.0)
  obs = tracked_obstacles([near_48, coasting, too_far])
  assert len(obs) == 2
  assert obs[0]['trackId'] == 101 and obs[0]['dRel'] < -45.0
  assert math.isclose(obs[0]['confidence'], 0.85, abs_tol=1e-6)
  assert obs[1]['trackId'] == 102 and math.isclose(obs[1]['confidence'], 0.5, abs_tol=1e-6)


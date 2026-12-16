import math

import cereal.messaging as messaging
from exopilot.system.radar4d.radar4d_points import (
  FUSE_COST_MOVING, FUSE_COST_STATIC, FUSE_MAX_POINTS, FUSE_RADIUS_M,
)
from exopilot.selfdrive.gridd.fusion_costmap import COST_OBSTACLE
from exopilot.selfdrive.gridd.occupancy import GridD


def _radar4d_msg(points: list[dict]):
  msg = messaging.new_message('radar4d')
  out = msg.radar4d.init('points', len(points))
  for i, p in enumerate(points):
    out[i].rangM = p['rangM']
    out[i].azimuth = p.get('azimuth', 0.0)
    out[i].snrDb = p.get('snrDb', 20.0)
    out[i].isStatic = p.get('isStatic', False)
  return msg.radar4d


class _Costmap:
  def __init__(self):
    self.calls = []

  def add_obstacle(self, forward, left, length, width, cost):
    self.calls.append((forward, left, length, width, cost))


class _FuseHost:
  """Only what _fuse_radar4d reads -- avoids GridD's heavy __init__."""
  _active_costmap = None
  _fuse_radar4d = GridD._fuse_radar4d


def test_points_are_stamped_at_their_vehicle_frame_position():
  host = _FuseHost()
  host._active_costmap = _Costmap()
  host._fuse_radar4d(_radar4d_msg([
    {'rangM': 4.0, 'azimuth': 90.0, 'snrDb': 10.0, 'isStatic': True},   # 4 m to the left
    {'rangM': 5.0, 'azimuth': 0.0, 'snrDb': 25.0},                      # 5 m ahead, moving
  ]))
  calls = host._active_costmap.calls
  assert len(calls) == 2
  d, y, length, width, cost = calls[0]         # strongest first
  assert (round(d, 6), round(y, 6), length, width) == (5.0, 0.0, 2 * FUSE_RADIUS_M, 2 * FUSE_RADIUS_M)
  assert cost == round(FUSE_COST_MOVING * COST_OBSTACLE)
  d, y, _, _, cost = calls[1]
  assert abs(d) < 1e-6 and abs(y - 4.0) < 1e-6 and cost == round(FUSE_COST_STATIC * COST_OBSTACLE)


def test_no_costmap_or_no_message_is_a_no_op():
  host = _FuseHost()
  host._fuse_radar4d(_radar4d_msg([{'rangM': 3.0}]))   # no costmap yet
  host._active_costmap = _Costmap()
  host._fuse_radar4d(None)
  assert host._active_costmap.calls == []


def test_out_of_range_dropped_and_count_capped():
  host = _FuseHost()
  host._active_costmap = _Costmap()
  pts = [{'rangM': 0.0}, {'rangM': 40.0}] + [{'rangM': 2.0, 'snrDb': float(i)} for i in range(FUSE_MAX_POINTS + 20)]
  host._fuse_radar4d(_radar4d_msg(pts))
  calls = host._active_costmap.calls
  assert len(calls) == FUSE_MAX_POINTS
  assert all(math.isclose(c[0], 2.0, abs_tol=1e-6) for c in calls)


def test_radar4d_tracks_associate_camera_objects_and_use_vehicle_footprint():
  from openpilot.selfdrive.controls.radar_corner_geometry import encode_corner_track_id, is_corner_track_id

  host = _FuseHost()
  host._active_costmap = _Costmap()
  msg = messaging.new_message('radar4d')
  objs = msg.radar4d.init('objects', 2)
  # Track 0 matches a side camera car near (10.0, 3.2); length/width 0 -> 2.0 m fallback stamp
  tid_front = encode_corner_track_id(0, 42)
  objs[0].trackId = tid_front
  objs[0].corner = 0
  objs[0].rangM = math.hypot(10.4, 3.0)
  objs[0].azimuth = math.degrees(math.atan2(3.0, 10.4))
  objs[0].elevation = 0.0
  objs[0].vRel = -5.5
  objs[0].aRel = 0.0
  objs[0].lengthM = 0.0
  objs[0].widthM = 0.0
  # Track 1 is an unmatched blind-spot vehicle behind ego with measured 4.5 m length
  tid_rear = encode_corner_track_id(2, 7)
  objs[1].trackId = tid_rear
  objs[1].corner = 2
  objs[1].rangM = math.hypot(-8.0, 3.5)
  objs[1].azimuth = math.degrees(math.atan2(3.5, -8.0))
  objs[1].elevation = 0.0
  objs[1].vRel = 4.2
  objs[1].aRel = 0.0
  objs[1].lengthM = 4.5
  objs[1].widthM = 1.9

  existing = [
    {'dRel': 10.1, 'yRel': 3.1, 'obstacleType': 'traffic light', 'confidence': 0.9, 'trackId': 99, 'source': 'road'},
    {'dRel': 10.0, 'yRel': 3.2, 'obstacleType': 'car', 'confidence': 0.6, 'trackId': 5, 'source': 'side_left'},
  ]
  out = host._fuse_radar4d(msg.radar4d, existing)
  # Traffic light untouched, camera car fused in-place (no duplicate!), unmatched rear radar appended
  assert len(out) == 3
  assert out[0]['obstacleType'] == 'traffic light' and out[0]['trackId'] == 99
  assert out[1]['obstacleType'] == 'car' and out[1]['source'] == 'side_left'
  assert math.isclose(out[1]['vRel'], -5.5, abs_tol=1e-5)
  assert out[1]['confidence'] >= 0.80
  assert out[1]['trackId'] == tid_front and is_corner_track_id(out[1]['trackId'])
  assert out[2]['trackId'] == tid_rear and math.isclose(out[2]['vRel'], 4.2, abs_tol=1e-5)

  # Costmap footprints: 2.0 m fallback for BLE track 0, 4.5 m measured size for track 1
  assert len(host._active_costmap.calls) == 2
  assert host._active_costmap.calls[0][2:5] == (2.0, 2.0, COST_OBSTACLE)
  assert host._active_costmap.calls[1][2:5] == (4.5, 4.5, COST_OBSTACLE)

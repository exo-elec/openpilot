"""pathd's SOC on the grid tracker's output: vRel is relative to the car (0 = same speed, negative = closing)."""
from exopilot.selfdrive.pathd.soc import SOC
from exopilot.selfdrive.pathd.track import TrackedCluster


def offset(v_rel, v_ego=20.0):
  return SOC().compute([TrackedCluster(track_id=1, x=1.0, z=20.0, vz=v_rel)], v_ego).offset_m


def test_a_lead_at_our_speed_is_not_closing():
  assert offset(0.0) == 0.0
  assert offset(3.0) == 0.0                 # pulling away


def test_a_closing_object_on_the_left_still_moves_the_path_right():
  assert offset(-10.0) > 0.0

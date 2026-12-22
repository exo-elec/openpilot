from exopilot.system.hardware.camera_capabilities import CameraRole, CameraCapabilities
from exopilot.selfdrive.ui.overlays import OverlaySide, select_overlay


def test_overlay_falls_back_to_the_wide_road_camera():
  overlay = select_overlay(CameraCapabilities.comma3(), OverlaySide.LEFT)
  assert overlay.camera is CameraRole.WIDE_ROAD
  assert not overlay.native_stream and overlay.diagnostic_only

# Real-image 360 / 3D view on NavPilot from ExoPilot cameras (2026-12-30)

**Owner decisions, same day:** the reality view uses the **front cameras only** (road, wide, stereo pair), because
the side camera mounting angles are not known; side and rear feed only the blinker and reverse popups. Cars
beside us are still tracked and shown, placed by CornerPilot radar, as low-poly models with the class and colour
the front camera saw (PLP_V5_SPEC section 13). The all-camera bowl below is kept as background only.

Owner request: use the stereo and surround cameras ExoPilot already has to show a Tesla-style 3D view
with real images on NavPilot. This note lists what the cameras can show, the pipeline, what is built
and what needs the board.

## Cameras on EOP10 (ExoPilot 01, RK3588) and up
Sources: `docs/eop/03_Software/Architecture/CAMERA_ISP_HDR_ARCHITECTURE.md`, `system/v4l2d/v4l2d.py`,
`system/uvcd/uvcd.py`, CLAUDE.md "Side/rear calibration".

| Camera | Sensor | Resolution | Rate | Lens / view | Position | Capture |
|---|---|---|---|---|---|---|
| road | OX03C10 | 1920x1280 | 20 Hz | forward | windshield, unit centre | v4l2d, RKISP HDR, NV12 |
| wide_road | OX03C10 | 1920x1280 | 20 Hz | forward, wide | windshield, +80 mm | v4l2d, RKISP HDR, NV12 |
| stereo_left / right | GC4653 | 2560x1440 | 20 Hz | forward pair, 80 mm baseline (02M 160 mm) | windshield | v4l2d, SDR, synchronised |
| side_left / right | 1 MP AHD | 1280x720 | 20 Hz | M12 fisheye 2.8 mm, 98 deg horizontal, looking back and slightly out | front fender, turn-lamp spot | uvcd via AHD-to-UVC, BGR |
| rear | 1 MP AHD | 1280x720 | 20 Hz | M12 fisheye 1.8 mm, 153 deg horizontal | behind the back glass, top centre | uvcd, only when the board reports it and `RearCameraEnabled` |
| tele_road (02M only) | OX03C10 | 1920x1280 | 20 Hz | forward, narrow | windshield | v4l2d |

That is 7 cameras on EOP10/01M and 8 on 02M. NGP10 (comma 3 clone) has road and wide road only.

## What the view can and cannot show
- Coverage: forward (road, wide, stereo), both sides looking back, and the rear. The areas right beside
  the front doors and under the front bumper are not seen by any camera, because the side cameras look
  backwards. A true top-down "bird's-eye" around the whole car needs four downward fisheyes; with these
  cameras the honest view is a 3D bowl around the car with those blind patches shown as plain ground.
- Depth: `stereod` already computes SGM depth from the stereo pair (`stereoDepth`, and the
  `VISION_STREAM_STEREO_DEPTH` buffer). It is still "awaiting factory stereo calibration", so the depth
  is not trustworthy until the pair is calibrated on the board.
- Geometry: road and wide come from openpilot's calibration; side and rear come from exopilot
  `hal.calibration` (`sensors_tf.yaml`, `camera_<name>_link`), which settles only after driving.

## Pipeline
1. Textures: every camera, downscaled to 640x360, MJPEG, one camera per frame in turn (`surround`
   request), so the Wi-Fi load stays that of one stream (about 2 to 4 Mbit/s at 15 fps in total).
2. Geometry: each camera's intrinsics (fisheye model for side and rear) and its pose on the car,
   sent once per session (next: `perception.camera_geometry`, proposal below).
3. Shape: a bowl (flat ground near the car, rising wall farther out). In front, the bowl wall follows
   the stereo depth (a coarse grid, about 32x18 points at 5 Hz, from the existing depth, no new
   NPU or GPU work) and the lane geometry from `perception.scene`.
4. Render on the phone: NavPilot projects each texture onto the bowl with the camera pose, draws the
   car model and the scene actors on top. The phone (SM6225, Adreno 610) can texture a bowl mesh at
   30 fps; the RK3588 GPU is already used by SGM stereo and has no room for a renderer
   (`docs/eop/01_Core/PLATFORM_CONSTRAINTS.md`).

Pre-rendered video from the RK3588 was ruled out: it needs the Mali GPU, which SGM stereo uses on the
critical path, and it fixes the viewing angle, which the phone view lets the driver turn.

## Built now (EOP10 and up, out of the control loop)
- `camstreamd`: road, wide and the stereo pair added beside side and rear; a `front` request sends the front
  cameras in turn. Same token and frame header as the single-camera view.
- Side tracks: `exopilot/system/plp/scene_tracks.py` (stable ids, radar positions, class and colour).
- `perception.scene` already carries lanes, path and actors for the 3D overlay.

## Needs the board or the owner
- Factory stereo calibration, before depth shapes the bowl.
- Side and rear calibration from driving (`calibrationState`).
- Measure CPU on the little cores with camstreamd running (NV12 to BGR plus JPEG at 15 fps), and that
  modeld and stereod keep their 20 Hz. If not, drop to 10 fps or 480x270.
- H.264 from the RK3588 hardware encoder (MPP) instead of MJPEG.

## Proposed next message (for the navpilot spec)
`perception.camera_geometry` (d2p, once per session and when calibration changes):
`{cameras: [{id, width, height, model: pinhole|fisheye, fx, fy, cx, cy, k: [k1..k4], pose: {x, y, z, roll, pitch, yaw}}]}`,
pose in the car frame (x forward, y right, z down, metres and radians), matching `perception.scene`.

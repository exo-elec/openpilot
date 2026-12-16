# EOP Model Manifest

All model binaries are downloaded at install time via `download_models.sh`.
They are NOT stored in git. Verify downloads with the sha256 checksums below.

## Driving model: openpilot 1.0 (stored in git, `selfdrive/modeld/models/`)

| File | SHA256 | Source | Notes |
|------|--------|--------|-------|
| `driving_supercombo.onnx` | `962396e7909556af6a9c7bfb7ad6db01a8d2c8da0760379eb71efda004cb3548` | `commaai/openpilot` tag `v1.0` | Scarab, 69,699,272 bytes; runs on a PC via ONNX Runtime, source of the RKNN builds |
| `driving_supercombo_rk3588.rknn` (git: `.rknn.xz`) | `67c6d64c618c014d8a8dddc4c2cb86b3d5a9fda799e37e29367a06a231191324` | `tools/supercombo_to_rknn.py`, rknn-toolkit2 2.5.0, 2026-12-17 | Scarab on the RK3588 NPU, float16; 114,645,425 bytes, stored xz-compressed (62,402,240) and unpacked by modeld on first use |
| `driving_supercombo_rk3576.rknn` (git: `.rknn.xz`) | `021e74fbe3337cbea5729c4b750082aac862f8dc505f46fc32446a7ffbd854d3` | same | Scarab on the RK3576 NPU; 115,572,849 bytes (xz 62,512,508). Never swap the two builds |
| `driving_supercombo_rk.json` | `ba5c6c1a6775c26f8a6f3a664b303424e7ee9d3ffd997bc7d3d407f0398a7575` | `supercombo_to_rknn.py prepare` | I/O order, shapes and dtypes the RKNN builds were compiled with (image tensors float16) |
| `big_driving_tinygrad.pkl` | `165e00a3…` | `selfdrive/modeld/fetch_big_model.py` (not in git: 765 MB, over GitHub's 100 MB file limit) | Springbok, runs only on a Chestnut eGPU |

## RKNN Models (Rockchip NPU — driving_vision + driving_policy, KA2, used only without a Scarab build)

| File | SHA256 | Source | Notes |
|------|--------|--------|-------|
| `rknn/driving_vision.rknn` | `34da99c3b818df565d36a9729a5e186acb64174d2486ae4f75873b1a3cc8e78f` | bukapilot KA2 (`byd_sng_ka2`, git-LFS `gitlab.com/iXcess/openpilot-lfs`) | Road + wide-road vision model, 79,425,946 bytes; output `(1,1576)` |
| `rknn/driving_policy.rknn` | `988db22cbed43fd9c50a91a937a091d810b160059c010f61d80a32fc2236d708` | bukapilot KA2 (`byd_sng_ka2`, git-LFS `gitlab.com/iXcess/openpilot-lfs`) | Policy model, 16,441,036 bytes; output `(1,1000)` |

These are bukapilot's proven KA2 (RK3588) driving pair. They are coupled to
bukapilot's input method, which EOP follows: all inputs cast to float16,
vision inputs fed NHWC by default (`RKNN_ENFORCE_VISION_NCHW=1` to override),
and the big_img affine (`RKNN_NHWC_BIGIMG_AFFINE_*`). Known caveat inherited
from bukapilot: their RKNN vision graph has an unresolved hidden-state
collapse on ~10% of frames; the `RKNN_BLIP_GUARD` lateral mitigation in modeld

## Hailo HEF Models (Hailo-8 NPU)

| File | SHA256 | Source | Notes |
|------|--------|--------|-------|
| `hef/twinlitenet_plus_large_384x640.hef` | *(set after first build)* | built by `tools/card_drivable_model.py` from TwinLiteNetPlus `large.pth` (chequanghuy/TwinLiteNetPlus @ 90f1b86, MIT) or a fine-tune | TwinLiteNet+ Large, drivable area + lane lines, 384x640, 1.94 M params, one context — camera-tier segmentation, every camera (`seg_*`); the same ONNX as the DX-M1M's |

`hef/yolov8n.hef` (`7103302b…`, 5,155,491 bytes) is no longer used: object
detection runs on RKNN (`rknn/yolo_640_<soc>.rknn`) for every camera (2026-09-27).

No face model (SCRFD): ExoPilot has no driver-facing camera, and there is no
camera DMS. The card runs segmentation only.

## ONNX Models

`onnx/` holds `yolo_640.onnx` for monod on a dev PC. The phone-run big driving model
(`big_driving_supercombo.onnx`) was retired with the phone link (2026-12-08); openpilot 1.0's
models above replace it.

There is no roadwork-segmentation or dmonitoring-via-ONNX consumer on this
branch; add an entry here first if one is built.

## Folder naming

Folders are named by file format, not backend brand, and this must stay
consistent — never mix the two axes:

| Folder | Format | Backend |
|---|---|---|
| `rknn/` | `.rknn` | `BackendType.NPU` (Rockchip) |
| `hef/` | `.hef` | `BackendType.HAILO_8` |
| `onnx/` | `.onnx` | the big driving model (run by the phone, not loaded on this board); `BackendType.ONNX` (dev-PC/CPU fallback) exists in code but has no driving-model file here today |
| `dxnn/` | `.dxnn` | `BackendType.DX_M1` (DeepX DX-M1M) — `twinlitenet_plus_large_384x640.dxnn`, TwinLiteNet+ Large drivable area + lane lines, built with DX-COM by `tools/card_drivable_model.py` from the same ONNX as the HEF (not in the repo). Camera tier alongside `hef/`, interchangeable with Hailo-8. Official source: [github.com/DEEPX-AI/dx-modelzoo](https://github.com/DEEPX-AI/dx-modelzoo) (354 pre-compiled models — detection, segmentation, classification, face recognition) |

Priority ordering across tiers: `rknn/` (`SAFETY_INFERENCE`, the driving model)
is always authoritative and always loaded. `hef/`/`dxnn/` (`CAMERA_INFERENCE` —
side, rear, 02M telephoto, and rule-based Autoware-style camera models) run
first/cheaper. `onnx/`'s big driving model is run by the phone, with one-way
hand-back to `rknn/`.

**No `axmodel/` tier on ExoPilot.** AX-M1/AXCL is HumRobot's (ExoRobot 01H)
hardware, not ExoPilot's — there is no AX-M1/AXCL card in the ExoPilot BOM and
no backend for it here. Voice on ExoPilot is local-only: `micd` -> `voiced`
(beamformer + VAD), no STT/wake-word/LLM planned. See `VOICE_PIPELINE.md`.

## Adding New Models

1. Download and place the file in the appropriate subdirectory.
2. Run `sha256sum <file>` and record the checksum here.
3. Add an entry to `download_models.sh` so CI and fresh installs can fetch it.

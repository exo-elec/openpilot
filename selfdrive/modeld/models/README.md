## Neural networks in openpilot
To view the architecture of the ONNX networks, you can use [netron](https://netron.app/)

## Driving model: openpilot 1.0 (commaai/openpilot tag `v1.0`, 2026-12-15)
One network with recurrent state replaces the 0.10 vision + policy pair. Two sizes:

| | Scarab (small) | Springbok (big) |
|---|---|---|
| Runs on | the device: tinygrad on the comma 3 (`driving_tinygrad.pkl`, built by SConscript from `driving_supercombo.onnx`), RKNN on the Rockchip boards | the Chestnut AMD eGPU only |
| Encoder | FastViT-T12, 7.1 M params | ConvNeXt-XL, 349 M params |
| Ships as | `driving_supercombo.onnx` (LFS, 69.7 MB, sha256 `962396e7…`) | `big_driving_tinygrad.pkl` (765 MB) and `big_driving_warp_*_tinygrad.pkl`, compiled by comma, no ONNX; `python3 selfdrive/modeld/fetch_big_model.py` installs them |

Both are built for the tinygrad that `tinygrad_repo` pins (upstream v1.0's, `9ae5c0bd3d`).

### Inputs
* **new_img** `[2, 6, 128, 256]` uint8: the newest warped frame of the road camera (`img`) then the wide camera (`big_img`).
  Each 256 x 512 frame is YUV420 in 6 channels: Y[0::2, 0::2], Y[1::2, 0::2], Y[0::2, 1::2], Y[1::2, 1::2], U, V
  modeld uploads the raw NV12 camera frames and warps them on the model's device with
  `driving_warp_{w}x{h}_tinygrad.pkl` (SConscript, tinygrad_repo's compile_warp.py), as upstream does.
* **desire** `[8]`: one-hot desire, sent only on its rising edge (the model decides when it is done)
* **traffic_convention** `[1, 2]`: one-hot, [left-hand drive, right-hand drive]
* **action_t** `[1, 2]`: lateral and longitudinal action lookahead in seconds (actuator delay + frame and action delay)
* **state_img_q** `[2, 5, 6, 128, 256]`, **state_desire_q** `[132, 1, 8]`, **state_feat_q** `[128, 1, 512]` (Springbok: `[128, 1, 16384]`):
  recurrent state. Start at zero, then feed back the `next_state_*` outputs of the previous frame.

### Outputs
* **outputs** `[1, 2580]` (Springbok `[1, 18452]`), sliced by the ONNX metadata `output_slices`:
  lane lines, road edges, meta (incl. hard-brake probabilities), desire prediction, pose, calibration,
  plan (33 points over 10 s), lead (probability and 2 s-step forecasts), desire state,
  **action** (lateral and longitudinal acceleration in m/s², end to end) and the hidden state.
* **next_state_img_q**, **next_state_desire_q**, **next_state_feat_q**: the state for the next frame.

`modeld.py` is upstream v1.0's: the state stays on the model's device and every host input goes up
in one copy (one USB transfer to the Chestnut). `exopilot/tests/test_modeld_v1.py` checks it against
ONNX Runtime with an independent numpy warp.

### On the Rockchip boards (EOP10 and below)
* **Scarab** runs on the NPU: `driving_supercombo_rk3588.rknn` / `driving_supercombo_rk3576.rknn`, built from
  `driving_supercombo.onnx` by `tools/supercombo_to_rknn.py`. The build flattens the image tensors at the model
  boundary to 2-D (`driving_supercombo_rk.json` gives the input order, shapes and output slices) and is float16.
* The recurrent state (`state_*` in, `next_state_*` out) is kept on the host by modeld.
* Frames are warped on the CPU (`selfdrive/modeld/warp.py`, the same warp as upstream's compiled one).
* Without a Scarab build, modeld runs KA2 (Bukapilot's split vision + policy pair, `models/rknn/`).
* All of these files are stored in git here, without LFS.

## Driver Monitoring Model
* .onnx model can be run with onnx runtimes
* .dlc file is a pre-quantized model and only runs on qualcomm DSPs

### input format
* single image W = 1440 H = 960 luminance channel (Y) from the planar YUV420 format:
  * full input size is 1440 * 960 = 1382400
  * normalized ranging from 0.0 to 1.0 in float32 (onnx runner) or ranging from 0 to 255 in uint8 (snpe runner)
* camera calibration angles (roll, pitch, yaw) from liveCalibration: 3 x float32 inputs

### output format
* 84 x float32 outputs = 2 + 41 * 2 ([parsing example](https://github.com/commaai/openpilot/blob/22ce4e17ba0d3bfcf37f8255a4dd1dc683fe0c38/selfdrive/modeld/models/dmonitoring.cc#L33))
  * for each person in the front seats (2 * 41)
    * face pose: 12 = 6 + 6
      * face orientation [pitch, yaw, roll] in camera frame: 3
      * face position [dx, dy] relative to image center: 2
      * normalized face size: 1
      * standard deviations for above outputs: 6
    * face visible probability: 1
    * eyes: 20 = (8 + 1) + (8 + 1) + 1 + 1
      * eye position and size, and their standard deviations: 8
      * eye visible probability: 1
      * eye closed probability: 1
    * wearing sunglasses probability: 1
    * face occluded probability: 1
    * touching wheel probability: 1
    * paying attention probability: 1
    * (deprecated) distracted probabilities: 2
    * using phone probability: 1
    * distracted probability: 1
  * common outputs 2
    * poor camera vision probability: 1
    * left hand drive probability: 1

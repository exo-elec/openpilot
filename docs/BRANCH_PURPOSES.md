# Branch purposes and limits

Owner decisions, 2026-12-13. Read this before changing anything. Each branch only
takes the kind of change listed for it; shared code is written on the earliest branch
that can hold it and rebased down (`NGP10 -> EOP10 -> 01M -> 02M`). Work happens on the
lineage branches themselves; there is no working branch. Push rewritten branches with
`--force-with-lease=<ref>:<old sha>`, never plain `--force`. There is no GitHub CI
(`.github/workflows/` removed across all Pilot repos).

| Branch | Hardware / display | Purpose | Allowed | Not allowed |
|---|---|---|---|---|
| `dev/EDP10` | comma 3, 2160x1080 | **Stable car-protocol verification baseline only (untouched DragonPilot 0.10.0 + `opendbc`/Panda car ports)** | `opendbc_repo/` car ports & DBCs, Panda safety modes (`byd.h`, `chery.h`, etc.), protocol/safety tests & capture logs, synced branch docs | Any `selfdrive/`/`system/`/`third_party/`/UI/theme/ADAS add-on, BLE, PLP, Chestnut, or anything outside car-protocol verification |
| `dev/NGP10` | comma 3, 2160x1080 | **Test firmware jig on the comma 3: no BLE, no PLP, no `monod`/Tinygrad YOLO, no `gridd`/`pathd`/rule-based pipeline, no stereo/side-camera ADAS; supports Chestnut eGPU (USB-C) + Comma-3 add-ons.** | Driving firmware, Comma-3 add-ons (`VTSC`, `MTSC`, `MSLC`, `NSLC`, `BRSC`, `DDSC`, `DLON`, `DLAT`, `ALCC`, `TJA`, `SOC`, `RED`, `CAT`, `DriveMode`, `SAM/driveractivityd`), panda, Chestnut eGPU, colour-only light palette (`palette.h`) | BLE, PLP/NavPilot link, Rockchip code, `monod`/Tinygrad YOLO, `gridd`, `pathd`/DPP, `AEB`, `TLSC`, `RCSC`, `SQSC`, `BSD`, `LHLC`, `AdaptD`, `SafetyManager`, layout changes |
| `dev/EOP10` | Rockchip RK3588, 1024x600 | **Where our hardware starts, where RKNN/stereo perception + rule-based ADAS start, and where BLE + PLP start.** Stock openpilot layout | RKNN `monod` (no Tinygrad YOLO), stereo/`gridd`/`surfaced`, `pathd` + parallel DPP rule-based pipeline (`AEB`, `TLSC`, `RCSC`, `SQSC`, `BSD`, `LHLC`, `CutInSpeed`, nudges), `AdaptD`, `SafetyManager`, BLE devices (`CornerPilot`, `OBD2`), BLE-only PLP (`NavPilot` + `CornerPilot` + `OBD2` + shared controls), HAL, protocol, light colours | Layout changes (`01M`/`02M` own those); Tinygrad YOLO |
| `dev/01M` | Same hardware as EOP10, 7 in 1024x600 | **UX/UI only**, redesigned completely | Ambidextrous LHD/RHD Android-style layout (zero sidebars/tabs), theme, interaction | Protocol, BLE, PLP, firmware, daemons |
| `dev/02M` | RK3576, 9.1 in 1600x600 bar | **UX/UI only**, wide layout | Wide 1600x600 layout (1080 road + 520 glance card), 2-col wide Settings, zero sidebars | Protocol, BLE, PLP, firmware, daemons |

## Rules that follow

- **Driving model: openpilot 1.0 on every branch (owner 2026-12-16).** Scarab (the 1.0 small
  model, `driving_supercombo.onnx`) runs on board: tinygrad on the comma 3 (`NGP10`), RKNN on
  the Rockchip boards (`EOP10+`). Springbok (the 1.0 big model, a compiled tinygrad artifact,
  no ONNX) runs only on the Chestnut AMD eGPU, which is allowed on **every** branch, `EOP10+`
  included; Chestnut code starts on `NGP10` and flows down. DLON/DLAT stay the always-on
  model-vs-rules arbiters; there is no Experimental toggle.

- **Untouched baseline for car protocol verification (`EDP10`).** Never touch
  `selfdrive/`, `system/`, `third_party/`, UI, or add ADAS features on `dev/EDP10`. Only
  `opendbc_repo/` + `panda/` car ports, safety modes, protocol tests, and protocol docs
  belong here so each newly ported car is verified against an unchanged DragonPilot
  0.10.0 baseline.
- **comma 3 limits (NGP10).** No BLE hardware, no PLP, limited CPU and memory; USB-C is
  reserved for the Chestnut eGPU. Anything added must be inert or cheap when Chestnut is
  absent. Check cost before adding a daemon, a thread or a per-frame allocation.
- **One BLE adapter carries every link (EOP10+)** (CornerPilot, OBD2 dongle, NavPilot)
  and there is no USB cable fallback, so that load is the main hardware risk: bench it
  before relying on it.
- **Functional work goes upstream.** Driving firmware, Comma-3 longitudinal/lateral add-ons
  (`VTSC`, `MTSC`, `MSLC`, `NSLC`, `BRSC`, `DDSC`, `DLON`, `DLAT`, `ALCC`, `TJA`, `SOC`,
  `RED`, `CAT`, `DriveMode`, `SAM`), panda, Chestnut eGPU, and the shared colour-only
  palette start on `dev/NGP10`; RKNN `monod` → stereo/`gridd`/`surfaced` → `pathd` + DPP
  rule-based pipeline (`AEB`, `TLSC`, `RCSC`, `SQSC`, `BSD`, `LHLC`, `CutInSpeed`),
  `AdaptD`, `SafetyManager`, BLE, PLP (`NavPilot`, `CornerPilot`, `OBD2`, shared controls),
  and Rockchip HAL start on `dev/EOP10`; never on `01M`/`02M`. UX branches only draw it.
- **One light theme**, shared with NavPilot (`selfdrive/ui/qt/palette.h`, same values as
  `CockpitColors.light`). No dark mode; night is backlight dimming.
- **openpilot is the product; NavPilot, CornerPilot, and OBD2 are accessories** (always
  use those exact customer-facing names — never `"Radar"` or `"Phone"`). NavPilot is not
  sold alone. The device works fully with none of them.
- **Centralised on openpilot (EOP10+):** CornerPilot (`IWR6843AOP` + `EFR32MG26`) and
  the OBD2 dongle connect to openpilot over BLE; NavPilot connects to openpilot only,
  over BLE PLP v5 (**BLE only, no USB cable link**, so `cable.py` / `plpd.py` / `bulk.py`
  and legacy NCP v4.1 transports are retired). Openpilot exposes CornerPilot
  (`perception.*`), OBD2 (`vehicle.obd_*`, `vehicle.data`), and device controls
  (`device.setting_*`, `controls.json`) over PLP v5. The device is the authority for
  state; NavPilot has full access to every control, subject to the same checks.
- **No product prefixes in code** (`test_boundaries.py`), `exopilot/tools/footprint.py --check`,
  and `exopilot/tools/lineage.py` must pass with zero violations: shared
  `exopilot/{selfdrive,system,common}` Python stays identical to the parent branch except
  for recorded `EXEMPT` files.
- Distinguish "compiles / host-tested / MetaDrive-simulated" from "ran on a board or
  phone".

See `docs/tasks/{EDP10,NGP10,EOP10,01M,02M}.md` for per-branch task tracking and
`docs/eop/ui_design/LAYOUT_01M_02M.md` (on `01M`/`02M`) for the layout design.

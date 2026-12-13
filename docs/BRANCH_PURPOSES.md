# Branch purposes and limits

Owner decisions, 2026-12-13. Read this before changing anything. Each branch only
takes the kind of change listed for it; shared code is written on the earliest branch
that can hold it and rebased down (`NGP10 -> EOP10 -> 01M -> 02M`). Work happens on the
lineage branches themselves; there is no working branch. Push rewritten branches with
`--force-with-lease=<ref>:<old sha>`, never plain `--force`.

| Branch | Hardware / display | Purpose | Allowed | Not allowed |
|---|---|---|---|---|
| `dev/EDP10` | comma 3, 2160x1080 | **BYD protocol testing only** | Protocol and safety test fixes | UI, theme, layout, anything not BYD protocol testing |
| `dev/NGP10` | comma 3, 2160x1080 | **Test firmware jig on the comma 3: no BLE and no PLP; supports the Chestnut eGPU (USB-C) driving-model accelerator.** New firmware: longitudinal and lateral control, panda, theme | Firmware, Chestnut eGPU support, colour-only theme | BLE, PLP/NavPilot link or Rockchip code; layout changes; anything the comma 3's CPU and memory cannot carry |
| `dev/EOP10` | Rockchip RK3588, 1024x600 | **Where our hardware starts, and where BLE starts.** Stock openpilot layout | BLE devices (corner radar, OBD2 dongle), HAL, protocol, light colours | Layout changes (01M/02M own those) |
| `dev/01M` | Same hardware as EOP10, 7 in 1024x600 | **UX/UI only**, redesigned completely | Layout, theme, interaction, driver side left/right | Protocol, BLE, firmware, daemons |
| `dev/02M` | RK3576, 9.1 in 1600x600 bar | **UX/UI only**, wide layout | Wide layout, dock, driver side | Protocol, BLE, firmware, daemons |

## Rules that follow

- **comma 3 limits (NGP10).** No BLE hardware, limited CPU and memory. Anything added
  must be inert or cheap there: data files, planned (unsent) protocol messages, colour
  values. Check cost before adding a daemon, a thread or a per-frame allocation.
- **One BLE adapter carries every link** (radars, OBD2 dongle, phone) and there is no cable fallback, so that load is the main hardware risk: bench it before relying on it.
- **Functional work goes upstream.** Protocol, BLE and settings logic start on NGP10 (if
  transport-neutral) or EOP10 (if BLE), never on 01M/02M. UX branches only draw it.
- **One light theme**, shared with NavPilot (`selfdrive/ui/qt/palette.h`, same values as
  `CockpitColors.light`). No dark mode; night is backlight dimming.
- **openpilot is the product; NavPilot, corner radars and the OBD2 dongle are
  accessories.** NavPilot is not sold alone. The device works fully with none of them.
- **Centralised on openpilot:** radars and the OBD2 dongle connect to openpilot over BLE;
  NavPilot connects to openpilot only, over BLE: **the link is BLE only, there is no USB cable link any more** (owner, 2026-12-13), so `cable.py` / `plpd.py` are not used. The device is the
  authority for state; NavPilot has full access to every control, subject to the same
  checks, and may operate them from the phone.
- **No product prefixes in code** (`test_boundaries.py`) and `exopilot/tools/lineage.py`
  must still pass: shared `exopilot/{selfdrive,system,common}` Python stays identical to
  the parent branch except for recorded decisions.
- Distinguish "compiles / host-tested" from "ran on a board or phone".

See `docs/eop/ui_design/LAYOUT_01M_02M.md` (on 01M/02M) for the layout design and
`docs/integration/EOP10_LINEAGE_JETLINK_TASKS.md` for the task log.

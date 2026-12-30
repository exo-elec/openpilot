# Lane-level advice from NavPilot: display now, automatic lane change only with the owner's approval

Status: **plan, waiting for Tee's approval of part B** (2026-12-30). Part A is display only and does not move the car.
Part B moves the car, so per `AGENTS.md` ("How to work", rule 2) no code for it is written until Tee approves this plan.

## What NavPilot already sends

`locate.map_horizon` carries `lanes` (arc length `s`, lane count, recommended lanes) and each maneuver's `lane_hint`
(every lane that can take the maneuver). Lanes count from the **leftmost lane, 0**; empty means "no lane data here",
never "any lane" (`exopilot/selfdrive/locationd/map_horizon.py`, `lane_at`). openpilot parses them today and no
controller acts on them.

## Part A: advice on the screen (display only)

- What the driver sees: under the next-turn arrow, a small row of lane marks for the road ahead, the recommended
  lanes filled, with the distance to the maneuver ("Keep in the right 2 lanes, 600 m"). Shown only when NavPilot sent
  lane data for the next maneuver within 2 km; hidden otherwise, never guessed.
- Where it comes from: the map-horizon tracker already resolves `lane_count` and `recommended_lanes` at the car's
  position. A display-only field is added to an existing UI message from the planner side, or bluetoothd writes it
  to a UI-only param watched by `ParamWatcher` (never read in the 20 Hz paint path). Nothing a controller reads.
- Which lane we are in is **not** known (no lane-level localisation yet: NavPilot
  `docs/architecture/LANE_LEVEL_LOCALIZATION_PLAN.md`), so the display never says "change lanes now"; it only shows
  which lanes fit.
- Look: the same lane glyphs and colours as NavPilot's guidance banner (light palette on EOP10, theme tokens on
  01M/02M), readable in under 2 s, never over an alert or the driver-monitoring state.
- Tests: host tests for the resolver (lanes, no data, stale horizon hides it) and a UI snapshot on 01M/02M.

## Part B: automatic lane change toward the recommended lane (moves the car: needs approval)

Proposal, for Tee to accept, change or refuse:
1. Off by default, its own toggle (`NavLaneChange`), in the Lane Change section next to Auto Lane Change.
2. The driver still starts every lane change with the blinker, as today. Part B only **suggests** with a chime and a
   blinker prompt; no lane change without the driver's blinker in the first version.
3. A later version (separate approval) may start the change itself, and only when all hold: our lane is known with
   confidence (lane-level localisation), the target side is clear by CornerPilot radar and the side camera (an
   unknown side blocks, as today: `RadarZoneMonitor`), the existing lane-change limits (`LatLCASpeed`,
   `MinimumLaneWidth`, `OneLaneChange`, road edge) all pass, the driver is attentive, and the maneuver is at least
   500 m away. Any doubt: no change, advice only.
4. Never on NGP10 (no side radar or side cameras). EOP10 first, then 01M/02M.
5. Before merge: `safety-gate`, MetaDrive closed-loop scenarios (lane change with a car in the target lane, unknown
   side, wrong recommended lane), then a road test card for Tee.

Decision needed from Tee: approve part B step 2 (suggest only), and whether step 3 should be planned at all.

# NavPilot link: feature x state matrix (openpilot side, 2026-12-30)

Owner request (2026-12-30): every feature that talks to NavPilot must behave in every state of the car, the T-Box
and the link, and **driving stays fully normal in every row**. NavPilot keeps the shared matrix in its contract
(`docs/architecture/WIFI_SHARE_AND_LAN_LINK.md`, being added on navpilot master); this page is openpilot's side of
it, with the test that covers each row. Tests: `exopilot/tests/test_navpilot_state_matrix.py` (rows marked M) and
`exopilot/tests/test_link_share.py` (rows marked L).

Facts the rows rest on:
- EOP10 and the T-Box both lose power at car-off and boot together at car-on, in either order (owner,
  2026-12-30). Parked guard mode is shelved for that reason (`docs/DECISIONS.md`).
- No driving process reads anything the link writes, except two inputs that already expire on their own: the map
  horizon (30 s life, then "no guidance") and NavPilot's vehicle data for adaptd (timeout, then the default profile).
  Speed limits from NavPilot are display only; the planner hold stays until the first box test.
- The link runs in bluetoothd threads and in camstreamd (nice 19, little cores). Neither publishes a cereal service
  a driving process subscribes to (test M-iso).

## States

| State | What it means here |
|---|---|
| Car off | Both devices are off. Nothing runs; nothing to do. |
| Boot, openpilot first | bluetoothd advertises, no phone yet: no key, no token, LAN closed. |
| Boot, T-Box first | NavPilot connects as soon as bluetoothd advertises; the same path as a reconnect. |
| NavPilot absent | No BLE phone for the whole drive. |
| BLE only | Connected over BLE, no shared Wi-Fi (or Wi-Fi share off on either side). |
| LAN down | The LAN drops mid-drive (hotspot gone, Wi-Fi lost). BLE stays. |
| NavPilot restarts | A new `net.key` on the same BLE link, or a BLE reconnect. |
| Toggle off, openpilot | One of the six `NavPilot*` toggles off. |
| Toggle off, NavPilot | NavPilot's own switch off (it says so in `wifi_state` or simply stops asking). |
| Hard power cut | Power goes while anything is being written. |
| T-Box SIM hotspot | The T-Box shares its SIM's internet through its hotspot; openpilot may have no modem at all. |

## Matrix

| Feature | Boot (either order) | NavPilot absent | BLE only | LAN down | NavPilot restarts | Toggle off (openpilot) | Toggle off (NavPilot) | Hard power cut | Test |
|---|---|---|---|---|---|---|---|---|---|
| Driving (controls, planner, monitoring) | unchanged | unchanged | unchanged | unchanged | unchanged | unchanged | unchanged | unchanged (upstream params are atomic) | M-iso, M-absent |
| Map horizon (`locate.map_horizon`) | waits for a window | no guidance, planner as without nav | full (it is a BLE message) | unchanged | new window replaces the old | n/a | n/a | in memory only | `test_map_horizon.py` (stale reads as no guidance) |
| Vehicle data for adaptd (SOC, temperatures) | waits | default profile ("waiting") | full | unchanged | resumes | n/a | n/a | in memory only | M-adaptd |
| Wi-Fi share (`net`) | key per connection | nothing offered or joined | the main path | n/a | new key, offers again | offers declined, none sent | we do not offer when `canJoin` is `none` | NM keeps its own store | L, M-toggles |
| LAN link (TLS 5601) | port opens once Wi-Fi is up and the cert loads | no token, no `lan_offer` (port has no valid token) | closed | closed; BLE carries everything but video | new sealed `lan_offer`, same token | no port, no offer | NavPilot stays on BLE | cert written fsync + rename, remade if broken | L, M-ble-only, M-lan-down |
| Camera view (camstreamd, TLS 5602) | listens with the same cert | no client | no video (BLE never carries video) | closes; NavPilot shows text only | reconnects with the token | `videoPort` 0, no port | NavPilot ignores frames | files in tmpfs only | L, M-toggles |
| Reality view scene | starts when a session exists | not built at all | 2 Hz compact over BLE | falls back to 2 Hz BLE | resumes | not sent | NavPilot ignores it | nothing written | M-scene |
| Traffic lights in the scene | as scene | as scene | as scene | as scene | as scene | empty list | n/a | nothing written | `test_link_share.py` scene tests |
| Trip log | starts at the first onroad frame | still recorded (own toggle) | recorded | recorded | recorded | not recorded, `trip_list` empty | NavPilot does not ask | gzip sync-flush + fsync every 5 s | L (`test_trip_log_survives_a_cut`), M-toggles |
| Internet uplink (T-Box SIM hotspot) | joins the hotspot NavPilot offers once Wi-Fi share runs | own Wi-Fi or modem, if any | joins the hotspot over the BLE offer | no internet; nothing waits on it | unchanged | no join, no uplink from the box | the driver can still join it in Wi-Fi settings | NM keeps the network | M-uplink |
| Device settings (`setting_set`) | after hello | none | full | unchanged | resumes | n/a | n/a | upstream params atomic | `system/bluetoothd/tests/test_device_controls.py` |

## Internet through the T-Box (owner, 2026-12-30)

The T-Box with a SIM can be openpilot's internet instead of a SIM in openpilot. A normal Android app cannot turn on a
hotspot that carries the SIM's data (only a local-only one without internet), so the driver turns on the box's
hotspot once in Android settings and types its password in NavPilot; NavPilot offers it to openpilot over BLE
(`net.wifi_offer`, `source: typed`, `metered: true`). If the box maker installs NavPilot as a system app, it could
turn the hotspot on itself (open question for the owner).

openpilot's side (`system/hardware/uplink.py`):
- Wi-Fi wins over our own modem: NetworkManager's default route metrics are 600 for Wi-Fi and 700 for the modem.
  `scripts/cell.sh` (a manual upstream dev script) changes this and is not run on a car.
- Metered: our own modem always; a phone or box hotspot (Android marks it, NetworkManager reports `yes (guessed)`);
  a network NavPilot offered as metered (saved with `connection.metered yes`); unknown. There is no cloud uploader
  on ExoPilot; `updated` downloads nothing on a timer over a metered uplink and fetches only when the driver presses
  "Check for update".
- No modem at all is a normal setup: the modem helpers answer "unknown" and nothing waits on them.

Owner checks on hardware (road-test-card): both boot orders at car-on; pull the T-Box power mid-drive; turn the
hotspot off mid-drive; pull EOP10 power while a trip log is open and read the file afterwards.

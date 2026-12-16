"""PLP, the Pilot Link Protocol (v5): BLE-only link between openpilot (ExoPilot) and NavPilot.

PLP replaces legacy NCP (v3/v4.x) and retired USB cable transports. `registry.json` is the
single list of messages; `registry.v4_to_v5` retains the historical type-number mapping table.
Spec: exopilot/docs/PLP_V5_SPEC.md. Standard library only.
"""

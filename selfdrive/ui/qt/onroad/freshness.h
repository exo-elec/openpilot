#pragma once

#include <cstdint>

// When the onroad screen may draw a value from a cereal source.
//
// A value is drawn only while its source is still arriving: received since this
// onroad session started, and alive (SubMaster's rate check: a message within
// ten of the service's expected periods, e.g. 0.1 s for 100 Hz carState, 0.5 s
// for 20 Hz modelV2). When a source stops, its values are cleared and shown as
// unavailable instead of being redrawn from the last message.
//
// Templated on the SubMaster type so the rule is testable without msgq
// (selfdrive/ui/tests/test_onroad_freshness.cc).

template <typename SM>
bool sourceFresh(const SM &sm, const char *name, uint64_t started_frame) {
  return sm.rcv_frame(name) >= started_frame && sm.alive(name);
}

// For values that are wrong, not just old, when the source flags itself invalid
// (carState.valid is false when socketd's CAN parse is not valid).
template <typename SM>
bool sourceFreshAndValid(const SM &sm, const char *name, uint64_t started_frame) {
  return sourceFresh(sm, name, started_frame) && sm.valid(name);
}

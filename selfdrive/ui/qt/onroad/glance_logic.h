#pragma once

// Pure logic behind the glance overlays (glance.h), kept free of Qt and cereal so it can be unit tested.

#include <cmath>
#include <cstdint>

// Reports a change of a shown value (set speed, speed limit) in whole display units. The first valid value
// after start only primes it, so starting a drive shows no popup. While the value is invalid (cruise off, no
// limit) the last one is kept, so turning cruise back on at the same speed shows nothing.
class ValueChangeWatch {
public:
  bool update(float value, bool valid) {
    if (!valid || !std::isfinite(value)) return false;
    const int v = static_cast<int>(std::lround(value));
    if (!primed_) {
      primed_ = true;
      last_ = v;
      return false;
    }
    if (v == last_) return false;
    last_ = v;
    return true;
  }
  void reset() { primed_ = false; last_ = 0; }
  int last() const { return last_; }

private:
  bool primed_ = false;
  int last_ = 0;
};

// Flash phase shared by every flashing overlay, from one clock so they stay in step.
inline bool flashOn(uint64_t ms, int period_ms) { return period_ms <= 0 || (ms % period_ms) < (uint64_t)(period_ms / 2); }

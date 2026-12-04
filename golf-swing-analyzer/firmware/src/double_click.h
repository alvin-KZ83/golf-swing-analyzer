// One key, single press or double press (StickS3 KEY2, docs/03 §6). Pure C++ (host test:
// test_host/keys_test.cpp). feed() is called on every key poll with whether a click (a short
// press, released) happened since the last poll. A single press is reported window_ms after it,
// once no second press followed; a double press as soon as its second press is released.
#pragma once

#include <cstdint>

namespace keys {

struct DoubleClick {
  enum : int { None = 0, Single = 1, Double = 2 };
  uint32_t window_ms = 500;  // a second click within this time after the first: double press

  int feed(uint32_t now_ms, bool clicked) {
    if (clicked) {
      if (pending_ && now_ms - first_ms_ <= window_ms) {
        pending_ = false;
        return Double;
      }
      const bool earlier = pending_;  // an earlier click whose window has passed (late poll)
      pending_ = true;
      first_ms_ = now_ms;
      return earlier ? Single : None;
    }
    if (pending_ && now_ms - first_ms_ > window_ms) {
      pending_ = false;
      return Single;
    }
    return None;
  }
  bool pending() const { return pending_; }
  void reset() { pending_ = false; }

 private:
  bool pending_ = false;
  uint32_t first_ms_ = 0;
};

}  // namespace keys

// When the onroad screen may draw a source's values (selfdrive/ui/qt/onroad/freshness.h).
//
// The review of 2026-12-19 (docs/tasks/EOP10.md) stopped carState and modelV2 for two
// seconds: speed, set speed, the speed limit, lane lines and the path stayed on screen.
// These checks hold the rule the onroad renderers now use, first against a fake
// SubMaster, then against the real one over msgq with real timing.

#define CATCH_CONFIG_MAIN
#include "catch2/catch.hpp"

#include <chrono>
#include <map>
#include <string>
#include <thread>

#include "selfdrive/ui/qt/onroad/freshness.h"

namespace {

struct FakeSource {
  uint64_t rcv_frame = 0;
  bool alive = false;
  bool valid = false;
};

struct FakeSubMaster {
  std::map<std::string, FakeSource> sources;
  uint64_t rcv_frame(const char *name) const { return sources.at(name).rcv_frame; }
  bool alive(const char *name) const { return sources.at(name).alive; }
  bool valid(const char *name) const { return sources.at(name).valid; }
};

}  // namespace

TEST_CASE("a source is fresh only while it is still arriving") {
  FakeSubMaster sm;
  const uint64_t started = 100;

  SECTION("never received this onroad session") {
    sm.sources["carState"] = {.rcv_frame = 0, .alive = false, .valid = false};
    REQUIRE_FALSE(sourceFresh(sm, "carState", started));
  }
  SECTION("received before this onroad session started, still alive") {
    sm.sources["carState"] = {.rcv_frame = 99, .alive = true, .valid = true};
    REQUIRE_FALSE(sourceFresh(sm, "carState", started));
  }
  SECTION("received this session and alive") {
    sm.sources["carState"] = {.rcv_frame = 150, .alive = true, .valid = true};
    REQUIRE(sourceFresh(sm, "carState", started));
    REQUIRE(sourceFreshAndValid(sm, "carState", started));
  }
  SECTION("received this session but stopped arriving") {
    sm.sources["carState"] = {.rcv_frame = 150, .alive = false, .valid = true};
    REQUIRE_FALSE(sourceFresh(sm, "carState", started));
    REQUIRE_FALSE(sourceFreshAndValid(sm, "carState", started));
  }
  SECTION("arriving but flagged invalid") {
    sm.sources["carState"] = {.rcv_frame = 150, .alive = true, .valid = false};
    REQUIRE(sourceFresh(sm, "carState", started));
    REQUIRE_FALSE(sourceFreshAndValid(sm, "carState", started));
  }
}

#ifdef FRESHNESS_TEST_REAL_SUBMASTER
#include "cereal/messaging/messaging.h"

TEST_CASE("the real SubMaster stops calling carState fresh once it stops arriving") {
  // carState is a 100 Hz service, so SubMaster calls it alive for 10 periods (0.1 s).
  SubMaster sm({"carState"});
  PubMaster pm({"carState"});
  std::this_thread::sleep_for(std::chrono::milliseconds(50));
  sm.update(0);
  const uint64_t started = sm.frame;
  REQUIRE_FALSE(sourceFresh(sm, "carState", started));

  for (int i = 0; i < 20; ++i) {
    MessageBuilder msg;
    auto evt = msg.initEvent(true);
    evt.initCarState().setVEgo(20.0f);
    pm.send("carState", msg);
    std::this_thread::sleep_for(std::chrono::milliseconds(10));
    sm.update(0);
  }
  REQUIRE(sourceFreshAndValid(sm, "carState", started));
  REQUIRE(sm["carState"].getCarState().getVEgo() == Approx(20.0f));

  // The sender stops: the last message is still readable, but no longer fresh.
  std::this_thread::sleep_for(std::chrono::milliseconds(200));
  sm.update(0);
  REQUIRE(sm["carState"].getCarState().getVEgo() == Approx(20.0f));
  REQUIRE_FALSE(sourceFresh(sm, "carState", started));

  // It recovers as soon as messages arrive again.
  MessageBuilder msg;
  msg.initEvent(true).initCarState().setVEgo(5.0f);
  pm.send("carState", msg);
  std::this_thread::sleep_for(std::chrono::milliseconds(10));
  sm.update(0);
  REQUIRE(sourceFreshAndValid(sm, "carState", started));

  // An invalid message (socketd's CAN parse not valid) is fresh but not drawn as speed.
  MessageBuilder bad;
  bad.initEvent(false).initCarState().setVEgo(5.0f);
  pm.send("carState", bad);
  std::this_thread::sleep_for(std::chrono::milliseconds(10));
  sm.update(0);
  REQUIRE(sourceFresh(sm, "carState", started));
  REQUIRE_FALSE(sourceFreshAndValid(sm, "carState", started));
}
#endif

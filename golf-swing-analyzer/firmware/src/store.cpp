#include "store.h"

#include <ArduinoJson.h>
#include <LittleFS.h>

namespace store {
namespace {
constexpr const char* kSettings = "/settings.json";
constexpr const char* kLog = "/swings.jsonl";
constexpr const char* kLogOld = "/swings.1.jsonl";
constexpr size_t kMaxLog = 512 * 1024;
}  // namespace

Settings::Settings() {
  for (int c = 0; c < app::kNumClubs; ++c) swing::zonesInit(zone[c], app::kClubs[c].putter);
}

namespace {
// zone state <-> JSON: widths, counters and the two error rings as stored
void zoneToJson(const swing::ZoneState& z, JsonObject o) {
  o["tw"] = z.tempo_w;
  o["fw"] = z.face_w;
  o["c"] = z.count;
  JsonArray t = o["t"].to<JsonArray>(), f = o["f"].to<JsonArray>();
  for (int i = 0; i < z.n_t; ++i) t.add(z.err_t[(z.head_t + swing::kZoneWindow - z.n_t + i) % swing::kZoneWindow]);
  for (int i = 0; i < z.n_f; ++i) f.add(z.err_f[(z.head_f + swing::kZoneWindow - z.n_f + i) % swing::kZoneWindow]);
}
void zoneFromJson(JsonObjectConst o, bool putt, swing::ZoneState& z) {
  swing::zonesInit(z, putt);
  if (o.isNull()) return;
  z.tempo_w = o["tw"] | z.tempo_w;
  z.face_w = o["fw"] | z.face_w;
  z.count = o["c"] | 0u;
  for (JsonVariantConst v : o["t"].as<JsonArrayConst>())  // oldest first, as written
    if (z.n_t < swing::kZoneWindow) z.err_t[z.n_t++] = v.as<double>();
  for (JsonVariantConst v : o["f"].as<JsonArrayConst>())
    if (z.n_f < swing::kZoneWindow) z.err_f[z.n_f++] = v.as<double>();
  z.head_t = z.n_t % swing::kZoneWindow;
  z.head_f = z.n_f % swing::kZoneWindow;
}
}  // namespace

bool begin() { return LittleFS.begin(true); }  // format on first use

bool load(Settings& s) {
  File f = LittleFS.open(kSettings, FILE_READ);
  if (!f) return false;
  JsonDocument d;
  const bool ok = !deserializeJson(d, f);
  f.close();
  if (!ok) return false;
  s.club = d["club"] | 0;
  if (s.club < 0 || s.club >= app::kNumClubs) s.club = 0;
  const char* h = d["hand"] | "R";
  s.hand = h[0] == 'L' ? 'L' : 'R';
  s.putt_mode = d["putt"] | false;
  s.next_id = d["next_id"] | 1u;
  for (int c = 0; c < app::kNumClubs; ++c) {
    JsonArrayConst cal = d["cal"][c].as<JsonArrayConst>();
    s.mount_cal[c] = cal.size() == 9;
    if (s.mount_cal[c])
      for (int i = 0; i < 9; ++i) s.R_cs[c][i / 3][i % 3] = cal[i].as<double>();
    s.lever[c] = d["lever"][c] | 0.0;
    zoneFromJson(d["zone"][c].as<JsonObjectConst>(), app::kClubs[c].putter, s.zone[c]);
  }
  const int fb = d["fb"] | 0;
  s.fb = fb >= 0 && fb <= 2 ? static_cast<uint8_t>(fb) : 0;
  s.zone_auto = d["zone_auto"] | true;
  return true;
}

bool save(const Settings& s) {
  JsonDocument d;
  d["club"] = s.club;
  d["hand"] = String(s.hand);
  d["putt"] = s.putt_mode;
  d["next_id"] = s.next_id;
  d["fb"] = s.fb;
  d["zone_auto"] = s.zone_auto;
  JsonArray cal = d["cal"].to<JsonArray>();
  JsonArray lev = d["lever"].to<JsonArray>();
  JsonArray zones = d["zone"].to<JsonArray>();
  for (int c = 0; c < app::kNumClubs; ++c) {
    JsonArray m = cal.add<JsonArray>();
    if (s.mount_cal[c])
      for (int i = 0; i < 9; ++i) m.add(s.R_cs[c][i / 3][i % 3]);
    lev.add(s.lever[c]);
    zoneToJson(s.zone[c], zones.add<JsonObject>());
  }
  File f = LittleFS.open(kSettings, FILE_WRITE);
  if (!f) return false;
  serializeJson(d, f);
  f.close();
  return true;
}

bool appendSwing(const char* json) {
  File f = LittleFS.open(kLog, FILE_APPEND);
  if (!f) return false;
  const bool rotate = f.size() > kMaxLog;
  f.println(json);
  f.close();
  if (rotate) {
    LittleFS.remove(kLogOld);
    LittleFS.rename(kLog, kLogOld);
  }
  return true;
}

size_t forEachSwingAfter(uint32_t after_id, void (*fn)(const char*, void*), void* ctx) {
  size_t n = 0;
  for (const char* path : {kLogOld, kLog}) {
    File f = LittleFS.open(path, FILE_READ);
    if (!f) continue;
    while (f.available()) {
      String line = f.readStringUntil('\n');
      // cheap id parse: records start with {"t":"swing","schema":1,"id":<n>,
      const int p = line.indexOf("\"id\":");
      if (p < 0) continue;
      const uint32_t id = static_cast<uint32_t>(line.substring(p + 5).toInt());
      if (id > after_id) {
        fn(line.c_str(), ctx);
        ++n;
      }
    }
    f.close();
  }
  return n;
}

}  // namespace store

// Host runner for lib/swing_core/feedback (UX-11).
// Input CSV lines:  club,kind,ratio,face,impact   (kind = full|putt, impact = 0|1)
// Output CSV lines: in_zone,cue,tempo_w,face_w    (one per input swing, in order)
#include <cstdio>
#include <cstring>
#include <map>
#include <string>

#include "feedback.h"

using namespace swing;

int main(int argc, char** argv) {
  if (argc < 2) {
    std::fprintf(stderr, "usage: %s feedback_in.csv\n", argv[0]);
    return 2;
  }
  FILE* fh = std::fopen(argv[1], "r");
  if (!fh) return 2;
  std::map<std::string, ZoneState> zones;  // one zone state per club
  char line[256];
  std::printf("in_zone,cue,tempo_w,face_w\n");
  while (std::fgets(line, sizeof line, fh)) {
    char club[32], kind[8];
    double ratio, face;
    int impact;
    if (std::sscanf(line, "%31[^,],%7[^,],%lf,%lf,%d", club, kind, &ratio, &face, &impact) != 5) continue;
    auto it = zones.find(club);
    if (it == zones.end()) {
      ZoneState z;
      zonesInit(z, std::strcmp(kind, "putt") == 0);
      it = zones.emplace(club, z).first;
    }
    const Verdict v = judge(it->second, ratio, face, impact != 0);
    zonesUpdate(it->second, v);
    std::printf("%d,%s,%.17g,%.17g\n", v.in_zone ? 1 : 0, cueCode(v.cue), it->second.tempo_w,
                it->second.face_w);
  }
  std::fclose(fh);
  return 0;
}

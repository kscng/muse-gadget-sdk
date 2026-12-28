# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The M5Stack Tab5's power readings (board_m5stack_tab5.c, from its INA226's bus voltage and current) through
Display > Sleep when charged (muse_charged.c): on USB the Tab5 stays on USB when its pack finishes charging, so a
lit screen set to Never stays lit and no battery run starts; unplugged, the pack discharging, it is on battery; with
the bay empty it runs on USB."""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from host_sanitizers import sanitizer_flags  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MUSE = ROOT / "components/muse"

HARNESS = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "muse_charged.h"
#include "muse_state.h"
#include "tab5_power.inc"

/* One reading of the gauge: the bus in mV and its current register (positive while the pack discharges). */
static muse_power_t reading(int bus_mv, int16_t raw_current) {
    muse_power_t p = { .battery_pct = -1 };
    tab5_power_from(bus_mv, raw_current, &p);
    return p;
}
static muse_charged_t st;
/* Whether a lit screen set to Never is held on after this reading (muse_input.c's note_power and charged_hold). */
static bool holds_after(muse_power_t p) {
    muse_charged_reading_t r = { .usb = p.usb, .battery_pct = p.battery_pct, .charge_done = p.charge_done };
    (void)muse_charged_read(&st, MUSE_CHARGED_PERCENT, &r);
    return muse_charged_holds(MUSE_CHARGED_PERCENT, true, !p.usb, &st);
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    if (!strcmp(argv[1], "charged")) {
        /* Plugged in, charging past 90 %, then the charger stops: the pack rests at full. */
        muse_power_t p = reading(8300, -5000);
        assert(p.usb && p.charging && p.battery_pct >= 90 && holds_after(p));
        p = reading(8380, 0);
        assert(p.usb && !p.charging && holds_after(p));
        p = reading(8380, 90);   /* the gauge's offset, under 10 mA */
        assert(p.usb && holds_after(p));
    } else if (!strcmp(argv[1], "unplugged")) {
        muse_power_t p = reading(8300, -5000);
        assert(holds_after(p));
        p = reading(8200, 3000);   /* unplugged: the board runs from the pack */
        assert(!p.usb && !p.charging && p.current_100ua == -3000 && !holds_after(p));
    } else if (!strcmp(argv[1], "empty_bay")) {
        muse_power_t p = reading(0, 0);
        assert(p.usb && !p.charging && p.battery_pct == -1 && p.battery_mv == 0);
    } else {
        return 2;
    }
    puts("ok");
    return 0;
}
'''


def board_code(source):
    """The board's pack thresholds, its percent curve and its reading."""
    defines = "\n".join(re.findall(r"^#define TAB5_(?:PACK_MV|IDLE_100UA)\b.*", source, re.M))
    i = source.index("/* 2S LiPo (NP-F550)")
    return defines + "\n" + source[i:source.index("/* Both registers or no reading", i)]


class Tab5Power(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shlex.split(os.environ.get("CC", "cc"))
        if not cc or not shutil.which(cc[0]):
            raise unittest.SkipTest("C compiler unavailable")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        out = Path(cls.tmp.name)
        (out / "tab5_power.inc").write_text(board_code((MUSE / "boards/board_m5stack_tab5.c").read_text()))
        (out / "harness.c").write_text(HARNESS)
        cls.exe = out / "tab5_power"
        subprocess.run([*cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-g", "-UNDEBUG", "-I", str(out),
                        "-I", str(MUSE), *sanitizer_flags(), str(out / "harness.c"), str(MUSE / "muse_charged.c"),
                        "-o", str(cls.exe)], check=True)

    def run_case(self, case):
        result = subprocess.run([str(self.exe), case], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_lit_screen_stays_lit_on_usb_when_the_pack_finishes_charging(self):
        self.run_case("charged")

    def test_unplugged_the_pack_discharging_is_on_battery(self):
        self.run_case("unplugged")

    def test_with_the_bay_empty_it_runs_on_usb(self):
        self.run_case("empty_bay")


if __name__ == "__main__":
    unittest.main()

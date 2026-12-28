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

"""The SenseCAP Watcher's software echo cancellation overlay and how tools/muse/board.sh builds it.

board.sh runs as it is: `dir` for what it refuses (it needs no ESP-IDF and builds nothing), and a copy of it with a
stand-in idf.py that records the overlays it was given, for what it builds.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDF = """#!/bin/sh
for a in "$@"; do
  case $a in -DSDKCONFIG_DEFAULTS=*) printf '%s\\n' "${a#-DSDKCONFIG_DEFAULTS=}" > "$IDF_DEFAULTS" ;; esac
done
"""


def read(*parts):
    return ROOT.joinpath(*parts).read_text()


def value(text, key):
    match = re.search(rf"(?m)^CONFIG_{key}=(.*)$", text)
    return match.group(1) if match else None


def options_env(**options):
    """The environment without any of board.sh's build options, then `options`."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("MUSE_")}
    env.update(options, MUSE_SDK_TOKEN_FRAGMENT="")
    return env


class WatcherSoftwareAecTest(unittest.TestCase):
    def test_the_overlay_turns_on_calls_and_the_canceller_with_the_measured_delay(self):
        overlay = read("devices", "sdkconfig.muse-sensecap-watcher-aec")
        self.assertEqual(value(overlay, "MUSE_REALTIME_VOICE"), "y")   # the canceller is part of live calls
        self.assertEqual(value(overlay, "MUSE_VOICE_SOFTWARE_AEC"), "y")
        self.assertEqual(value(overlay, "MUSE_VOICE_AEC_REF_DELAY_CHUNKS"), "2")   # 40 ms, measured on the Watcher
        # A board overlay sets a target; this one is stacked on the Watcher's, so it sets none.
        self.assertNotIn("CONFIG_IDF_TARGET", overlay)

    def test_it_is_opt_in_and_only_this_overlay_enables_it(self):
        kconfig = read("components", "muse", "Kconfig")
        block = kconfig[kconfig.index("config MUSE_VOICE_SOFTWARE_AEC") :]
        block = block[: block.index("help")]
        self.assertIn("default n", block)
        enabling = sorted(p.name for p in (ROOT / "devices").glob("sdkconfig.*")
                          if value(p.read_text(), "MUSE_VOICE_SOFTWARE_AEC") == "y")
        self.assertEqual(enabling, ["sdkconfig.muse-sensecap-watcher-aec"])
        for defaults in ROOT.glob("sdkconfig.defaults*"):
            self.assertNotIn("CONFIG_MUSE_VOICE_SOFTWARE_AEC", defaults.read_text())

    def test_board_sh_builds_it_after_the_boards_own_overlay_in_its_own_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            proj = tmp / "esp32"
            (proj / "tools" / "muse").mkdir(parents=True)
            shutil.copy2(ROOT / "tools" / "muse" / "board.sh", proj / "tools" / "muse" / "board.sh")
            (proj / "devices").mkdir()
            for overlay in (ROOT / "devices").glob("sdkconfig.*"):
                shutil.copy2(overlay, proj / "devices" / overlay.name)
            (tmp / "bin").mkdir()
            (tmp / "bin" / "idf.py").write_text(IDF)
            (tmp / "bin" / "idf.py").chmod(0o755)
            env = options_env(MUSE_AEC="1")
            env.update(PATH=f"{tmp / 'bin'}:{os.environ['PATH']}", IDF_EXPORT="", IDF_DEFAULTS=str(tmp / "defaults"))
            r = subprocess.run(["bash", str(proj / "tools" / "muse" / "board.sh"), "build", "watcher"], cwd=tmp,
                               env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual((tmp / "defaults").read_text().split(), [
                "sdkconfig.defaults;devices/sdkconfig.muse;devices/sdkconfig.muse-sensecap-watcher;"
                "devices/sdkconfig.muse-sensecap-watcher-aec"])
            self.assertTrue((proj / "build-muse-sensecap-watcher-aec").is_dir())

    def test_board_sh_refuses_what_the_canceller_is_not_for(self):
        def board_dir(board, **options):
            return subprocess.run(["bash", str(ROOT / "tools" / "muse" / "board.sh"), "dir", board],
                                  env=options_env(**options), capture_output=True, text=True, timeout=60)

        r = board_dir("watcher", MUSE_AEC="1")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, str(ROOT / "build-muse-sensecap-watcher-aec")))
        r = board_dir("s3", MUSE_AEC="1")   # no measured overlay
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no software AEC overlay for s3", r.stderr)
        for board in ("watcher-gadget", "watcher-video"):   # the BLE profiles have their own calls
            with self.subTest(board=board):
                r = board_dir(board, MUSE_AEC="1")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("Wi-Fi profile", r.stderr)
        # With the wake word's runner too, a call leaves Link under the 16 KB of DMA-capable RAM it waits for before
        # it sends (noise_tunnel_internal.h); queued tunnel traffic held 30 s ends Link's session. No build.
        floor_kb = int(re.search(r"NOISE_TX_DMA_RESERVE_BYTES \((\d+) \* 1024\)",
                                 read("main", "noise_tunnel_internal.h")).group(1))
        self.assertEqual(floor_kb, 16)
        r = board_dir("watcher", MUSE_AEC="1", MUSE_WAKEWORD="1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("MUSE_WAKEWORD", r.stderr)
        self.assertIn("docs/software-aec.md", r.stderr)
        self.assertEqual(sorted((ROOT / "devices").glob("sdkconfig.*-wakeword-aec")), [])


if __name__ == "__main__":
    unittest.main()

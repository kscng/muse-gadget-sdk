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

"""The M5Stack Atom VoiceS3R: the full UI with no screen anyone sees (CONFIG_MUSE_HEADLESS). Its overlays as
tools/muse/board.sh stacks them, through ESP-IDF's Kconfig parser on the real stanzas: no wake word, since nothing on
it shows that it's listening, and no display.* commands, while a board with a screen keeps both. Its tools and CI.
(Its screen never sleeps: test_muse_ptt_ui, 360; its calls say "screen": false: test_muse_voice_call.)"""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

try:
    import kconfiglib
except ImportError:
    kconfiglib = None

ROOT = Path(__file__).resolve().parents[1]
# The real stanzas: the board trait, the wake word's gate and the display commands'.
STANZAS = (("components/muse/Kconfig", "MUSE_HEADLESS"),
           ("components/muse_wakeword/Kconfig", "MUSE_WAKEWORD_ENABLE"),
           ("main/Kconfig.projbuild", "HOMEHUB_DISPLAY_COMMANDS"))
# What ESP-IDF itself sets for an ESP32-S3 (its ROM's JPEG decoder), and what components/muse sets for a board.
TARGET = ("IDF_TARGET_ESP32S3", "ESP_ROM_HAS_JPEG_DECODE", "MUSE_ENABLED")


def board_sh(alias, **env):
    """tools/muse/board.sh's target and overlays for `alias` with `env` (MUSE_WAKEWORD=1 and the rest)."""
    script = (ROOT / "tools/muse/board.sh").read_text()
    start = script.index("case $board in")
    cases = script[start: script.index("\nesac\n", start) + 6]
    start = script.index('defaults="sdkconfig.defaults;')
    overlays = script[start: re.compile(r"^log=", re.M).search(script, start).start()]
    run = subprocess.run(["bash", "-c", f"set -u\nboard={alias}; B=build\n" + cases + overlays + 'echo "$target $defaults"\n'],
                         cwd=ROOT, env={"PATH": os.environ["PATH"], **env}, capture_output=True, text=True)
    if run.returncode:
        raise AssertionError(run.stderr)
    target, defaults = run.stdout.split()
    return target, defaults.split(";")


@unittest.skipIf(kconfiglib is None, "ESP-IDF's esp-idf-kconfig package is required")
class HeadlessGates(unittest.TestCase):
    def compose(self, stack):
        """The gated symbols' values for an ESP32-S3 build of `stack` (sdkconfig files, in order)."""
        blocks = []
        for path, name in STANZAS:
            text = (ROOT / path).read_text()
            match = re.search(r"(?ms)^    config " + name + r"\n.*?(?=^    (?:config|choice|menu|endmenu|endchoice)\b|\Z)",
                              text)
            self.assertIsNotNone(match, f"{path}: config {name}")
            blocks.append(match.group())
        board_syms = set()
        for overlay in stack:
            board_syms |= set(re.findall(r"(?m)^CONFIG_(MUSE_BOARD_\w+)=y$", (ROOT / overlay).read_text()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Kconfig"
            # Everything the stanzas name besides themselves is a plain symbol the overlays (or TARGET) set.
            path.write_text('mainmenu "probe"\n' + "\n".join(blocks))
            probe = kconfiglib.Kconfig(str(path), warn=False)
            named = {n for _, n in STANZAS}
            external = sorted((set(probe.syms) - named) | board_syms | set(TARGET))
            path.write_text('mainmenu "VoiceS3R gates"\n'
                            + "".join('config %s\n    bool "%s"\n' % (s, s) for s in external) + "\n".join(blocks))
            config = kconfiglib.Kconfig(str(path), warn=False)
            for name in TARGET:
                config.syms[name].set_value(2)
            for overlay in stack:
                config.load_config(str(ROOT / overlay), replace=False)
            for name in board_syms:
                self.assertEqual(config.syms[name].str_value, "y", name)
            return {name: config.syms[name].str_value for _, name in STANZAS}

    def test_the_voices3r_has_no_wake_word_and_no_display_commands(self):
        # As MUSE_WAKEWORD=1 tools/muse/board.sh build voices3r stacks it: the wake word's overlay asks for it, and a
        # headless board doesn't take it. With live calls too.
        for env in ({}, {"MUSE_WAKEWORD": "1"}, {"MUSE_WAKEWORD": "1", "MUSE_CALLS": "1"}):
            with self.subTest(**env):
                target, stack = board_sh("voices3r", **env)
                self.assertEqual(target, "esp32s3")
                self.assertEqual(self.compose(stack), {"MUSE_HEADLESS": "y", "MUSE_WAKEWORD_ENABLE": "n",
                                                       "HOMEHUB_DISPLAY_COMMANDS": "n"})

    def test_boards_with_a_screen_keep_both(self):
        # The StickS3 (the same N8R8 module, a 135x240 LCD) and the Watcher (its own wake word overlay).
        for alias in ("sticks3", "watcher"):
            with self.subTest(alias=alias):
                target, stack = board_sh(alias, MUSE_WAKEWORD="1")
                self.assertEqual(target, "esp32s3")
                self.assertEqual(self.compose(stack), {"MUSE_HEADLESS": "n", "MUSE_WAKEWORD_ENABLE": "y",
                                                       "HOMEHUB_DISPLAY_COMMANDS": "y"})


class VoiceS3RWiring(unittest.TestCase):
    def test_the_helpers_run_as_the_docs_and_tools_run_them(self):
        # `tools/muse/board.sh build voices3r` and `$(tools/muse/ports.py voices3r)`; avatar.py and
        # wg1200_dualboot.sh run board.sh directly too.
        for name in ("board.sh", "ports.py"):
            with self.subTest(name=name):
                self.assertTrue(os.access(ROOT / "tools/muse" / name, os.X_OK))

    def test_ci_builds_it_as_board_sh_does(self):
        target, stack = board_sh("voices3r")
        workflow = (ROOT.parent / ".github/workflows/esp32.yml").read_text()
        row = re.search(r"- board: muse-m5stack-voices3r\n\s+target: (\S+)\n\s+overlays: \"([^\"]*)\"", workflow)
        self.assertIsNotNone(row, "CI builds the Atom VoiceS3R")
        self.assertEqual([row.group(1), ("sdkconfig.defaults" + row.group(2)).split(";")], [target, stack])

    def test_no_wake_word_overlay(self):
        # board.sh would add it with MUSE_WAKEWORD=1; the board takes no wake word.
        self.assertFalse((ROOT / "devices/sdkconfig.muse-m5stack-voices3r-wakeword").exists())


if __name__ == "__main__":
    unittest.main()

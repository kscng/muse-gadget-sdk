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

"""tools/muse/gen_cjk_noto_font.sh and gen_cjk_noto_tc_font.sh build
muse_font_cjk_noto_16.c and muse_font_cjk_noto_tc_16.c only from the Noto Sans
SC and TC files they pin: a download with other contents stops it and leaves
the font as it was. Runs each script in a scratch tree with fake curl and npx on
PATH. The checked-in Traditional Chinese font has every frequently used hanzi of
Big5."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "components" / "muse" / "fonts"
SCRIPTS = {"gen_cjk_noto_font.sh": "muse_font_cjk_noto_16.c",
           "gen_cjk_noto_tc_font.sh": "muse_font_cjk_noto_tc_16.c"}

# Each writes its -o file: curl a "font" that isn't the pinned one, npx a font.c.
TAKE_OUT = '#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && out=$2; shift; done\n'
FAKE_CURL = TAKE_OUT + 'printf "not the pinned font" > "$out"\n'
FAKE_NPX = TAKE_OUT + 'printf "/* font */\\n" > "$out"\n'


TOOLS = ("sh", "python3", "shasum")


@unittest.skipUnless(all(shutil.which(tool) for tool in TOOLS), "needs sh, python3 and shasum")
class NotoFontSourceTest(unittest.TestCase):
    def test_a_different_download_leaves_the_font_as_it_was(self) -> None:
        for script, output in SCRIPTS.items():
            with self.subTest(script=script), tempfile.TemporaryDirectory() as tmp:
                tree = Path(tmp)
                (tree / "tools" / "muse").mkdir(parents=True)
                shutil.copy(ROOT / "tools" / "muse" / script, tree / "tools" / "muse" / script)
                font = tree / "components" / "muse" / "fonts" / output
                font.parent.mkdir(parents=True)
                font.write_bytes(b"/* the checked-in font */\n")
                bin_dir = tree / "bin"
                bin_dir.mkdir()
                for name, body in (("curl", FAKE_CURL), ("npx", FAKE_NPX)):
                    (bin_dir / name).write_text(body)
                    (bin_dir / name).chmod(0o755)
                p = subprocess.run(["sh", str(tree / "tools" / "muse" / script)], capture_output=True,
                                   text=True, env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": tmp},
                                   timeout=60)
                self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn("SHA-256", p.stderr)
                self.assertEqual(font.read_bytes(), b"/* the checked-in font */\n")


class NotoTraditionalChineseTest(unittest.TestCase):
    def test_every_frequently_used_big5_hanzi_and_bopomofo_letter_is_in_the_font(self) -> None:
        text = (FONTS / "muse_font_cjk_noto_tc_16.c").read_text(encoding="utf-8")
        have = {int(cp, 16) for cp in re.findall(r"/\* U\+([0-9A-F]+) ", text)}
        # Big5's level 1: 0xA440 to 0xC67E.
        hanzi = set()
        for hi in range(0xA4, 0xC7):
            for lo in [*range(0x40, 0x7F), *(range(0xA1, 0xFF) if hi < 0xC6 else ())]:
                hanzi.add(ord(bytes([hi, lo]).decode("big5")))
        self.assertEqual(len(hanzi), 5401)
        self.assertEqual(hanzi - have, set())
        self.assertEqual(set(range(0x3105, 0x312A)) - have, set())


if __name__ == "__main__":
    unittest.main()

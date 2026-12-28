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

"""The CJK caption fonts as tools/muse/board.sh stacks a board's overlays,
through ESP-IDF's Kconfig parser on the real CJK stanzas: off in every board's
own overlays (opt-in), Unifont with sdkconfig.muse-cjk (MUSE_CJK=1) on every
board, Noto Sans SC in its place with sdkconfig.muse-cjk-noto or Noto Sans TC
with sdkconfig.muse-cjk-noto-tc, and the 24 px Noto Sans KR font only where a
builder asks for it on the ESP-Mosaico, the one layout sized for it."""

from pathlib import Path
import re
import tempfile
import unittest

try:
    import kconfiglib
except ImportError:
    kconfiglib = None

ROOT = Path(__file__).resolve().parents[1]
FONTS = ("MUSE_CJK_FONT", "MUSE_CJK_FONT_NOTO", "MUSE_CJK_FONT_NOTO_TC", "MUSE_CJK_FONT_24")
MOSAICO = "esp-mosaico"
# Full-UI boards whose layouts aren't sized for 24 px captions: a 360 px round
# panel, a 320x240 compact band and a 480 px square.
OTHERS = ("waveshare-s3-185b", "espressif-box-3", "waveshare-s3-216")


def board_symbol(profile):
    text = (ROOT / "devices" / f"sdkconfig.muse-{profile}").read_text()
    return re.search(r"(?m)^CONFIG_(MUSE_BOARD_\w+)=y$", text).group(1)


@unittest.skipIf(kconfiglib is None, "ESP-IDF's esp-idf-kconfig package is required")
class CjkFontOverlays(unittest.TestCase):
    def compose(self, profile, *extra, ask=""):
        """The fonts' values for board.sh's stack for `profile` plus `extra`
        overlays, then `ask` (sdkconfig lines a builder adds last)."""
        production = (ROOT / "components/muse/Kconfig").read_text()
        blocks = []
        for name in FONTS:
            match = re.search(r"(?ms)^    config " + name + r"\n.*?(?=^    (?:config|choice|menu|endmenu)|\Z)",
                              production)
            self.assertIsNotNone(match, name)
            blocks.append(match.group())
        # The real stanzas; only what they depend on or select is stubbed.
        boards = sorted({board_symbol(p) for p in (MOSAICO,) + OTHERS})
        external = ("MUSE_ENABLED", "MUSE_UI_FREEINK", "LV_FONT_FMT_TXT_LARGE") + tuple(boards)
        text = 'mainmenu "CJK font overlays test"\n'
        text += "\n".join('config %s\n    bool "%s"\n' % (name, name) for name in external)
        text += "\n".join(blocks)
        stack = ["sdkconfig.defaults", "devices/sdkconfig.muse", f"devices/sdkconfig.muse-{profile}"]
        stack += [f"devices/sdkconfig.{name}" for name in extra]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Kconfig"
            path.write_text(text)
            config = kconfiglib.Kconfig(str(path), warn=False)
            config.syms["MUSE_ENABLED"].set_value(2)
            for overlay in stack:
                config.load_config(str(ROOT / overlay), replace=False)
            if ask:
                asked = Path(tmp) / "sdkconfig.ask"
                asked.write_text(ask)
                config.load_config(str(asked), replace=False)
            self.assertEqual(config.syms[board_symbol(profile)].str_value, "y")
            return {name: config.syms[name].str_value for name in FONTS}

    def test_every_boards_own_overlays_leave_the_fonts_off(self):
        for profile in (MOSAICO,) + OTHERS:
            with self.subTest(profile=profile):
                self.assertEqual(self.compose(profile), dict.fromkeys(FONTS, "n"))

    def built(self, *fonts):
        """FONTS' values with only `fonts` on."""
        return {name: "y" if name in fonts else "n" for name in FONTS}

    def test_muse_cjk_is_unifont_on_every_board(self):
        for profile in (MOSAICO,) + OTHERS:
            with self.subTest(profile=profile):
                self.assertEqual(self.compose(profile, "muse-cjk"), self.built("MUSE_CJK_FONT"))

    def test_a_noto_overlay_takes_unifonts_place_alone(self):
        for overlay, font in (("muse-cjk-noto", "MUSE_CJK_FONT_NOTO"), ("muse-cjk-noto-tc", "MUSE_CJK_FONT_NOTO_TC")):
            for profile in (MOSAICO,) + OTHERS:
                with self.subTest(overlay=overlay, profile=profile):
                    self.assertEqual(self.compose(profile, overlay), self.built("MUSE_CJK_FONT", font))

    def test_only_one_font_replaces_unifont(self):
        """Noto Sans TC gives way to the other two."""
        self.assertEqual(self.compose(OTHERS[0], "muse-cjk-noto-tc", ask="CONFIG_MUSE_CJK_FONT_NOTO=y\n"),
                         self.built("MUSE_CJK_FONT", "MUSE_CJK_FONT_NOTO"))
        self.assertEqual(self.compose(MOSAICO, "muse-cjk-noto-tc", ask="CONFIG_MUSE_CJK_FONT_24=y\n"),
                         self.built("MUSE_CJK_FONT", "MUSE_CJK_FONT_24"))

    def test_the_24_px_font_is_the_mosaicos_alone(self):
        for profile in (MOSAICO,) + OTHERS:
            with self.subTest(profile=profile):
                fonts = ("MUSE_CJK_FONT", "MUSE_CJK_FONT_24") if profile == MOSAICO else ("MUSE_CJK_FONT",)
                self.assertEqual(self.compose(profile, "muse-cjk", ask="CONFIG_MUSE_CJK_FONT_24=y\n"),
                                 self.built(*fonts))


if __name__ == "__main__":
    unittest.main()

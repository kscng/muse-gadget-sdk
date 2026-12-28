# SPDX-License-Identifier: Apache-2.0
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))   # its helpers, also when run from esp32/ as tests.<module>
from host_sanitizers import sanitizer_flags  # noqa: E402

CC = shlex.split(os.environ.get("CC", "cc"))


class ScreenRotation(unittest.TestCase):
    @unittest.skipUnless(shutil.which(CC[0]), "requires a C compiler")
    def test_rotated_bands_and_touches_match(self):
        tests = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "rotate"
            subprocess.run([*CC, "-std=c11", "-Wall", "-Wextra", "-Werror", *sanitizer_flags(),
                            "-I", tests.parent / "components/muse",
                            tests / "rotation_harness.c", "-o", exe], check=True)
            subprocess.run([exe], check=True)

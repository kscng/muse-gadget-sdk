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

"""Settings > Chat's side chats, under ASan/UBSan. The voice session's half (muse_chat_session.cpp, sliced: the stream
table, open_stream(), disconnect(), the side-chat subscription, turn_start(), turn_begin(), open_note(), send_chat(),
text_begin(), the ack, the inbound dispatch, on_http_error(), emit() and a live call's thread) against a fake Noise
session and a fake Muse (tests/muse_side_chat_harness.cpp); and the settings store's (muse_settings.c, whole) against
fake NVS and tasks (tests/muse_chat_settings_harness.c)."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))   # its helpers, also when run from esp32/ as tests.<module>
from host_child import run_child  # noqa: E402
from host_cjson import cjson_dir, require_cjson  # noqa: E402
from host_sanitizers import sanitizer_flags  # noqa: E402
from test_muse_ptt_ui import FAKE_HEADERS, LINK_GC  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MUSE = ROOT / 'components/muse'
ENV = {**os.environ,
       'ASAN_OPTIONS': 'abort_on_error=1',
       'UBSAN_OPTIONS': 'halt_on_error=1:print_stacktrace=1'}


def between(source, start, end, keep_end=False):
    """The source from `start` up to (not including) `end`, which must both be there."""
    i = source.index(start)
    j = source.index(end, i + len(start))
    return source[i:j + (len(end) if keep_end else 0)]


def slices(source):
    head = between(source, '#define MIC_RATE', '/* ---- Voice task')
    kinds = source.index('enum kind_t')
    head += source[kinds:source.index('\n', kinds) + 1]
    head += between(source, 'struct stream_t {', 'static stream_t s_streams[MAX_STREAMS];\n', keep_end=True)
    body = [   # in the source's order
        between(source, 'static void emit(muse_chat_ev_t type, const char *text)', '/* ---- TLS / WebSocket'),
        between(source, 'static stream_t *find_stream(int64_t id)', '/* ---- Connect / disconnect ---- */'),
        between(source, '/* ---- Connect / disconnect ---- */', 'static void forget_vm(void)'),
        between(source, "/* Settings > Chat's side chat.", '#if CONFIG_ESP_TLS_CLIENT_SESSION_TICKETS'),
        between(source, 'static void turn_reset_streams(void)', '/* Ends the turn once its reply is in'),
        between(source, '/* Ends any turn in progress and starts a fresh one.', 'static void turn_begin(uint32_t gen)'),
        between(source, 'static void turn_begin(uint32_t gen)', '/* Moves mic audio to the dictation'),
        between(source, 'static bool open_note(void)\n{', '\n}\n', keep_end=True),
        between(source, 'static void option_unsent(const char *why)', '#if CONFIG_MUSE_DICTATION_FIELD\n/* A dictation'),
        between(source, 'static void on_chat_ack(stream_t *s)', '/* ---- Turn: speech ---- */'),
        between(source, '/* Splits NDJSON; calls fn for each complete line. */', '/* A device-auth close'),
        between(source, 'extern "C" bool muse_chat_new_side_chat(', '\n}\n', keep_end=True),
        between(source, 'extern "C" void muse_session_call_thread_live(', '\n}\n', keep_end=True),
    ]
    return head, '\n'.join(body)


class SideChatSession(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        out = Path(cls.tmp.name)
        head, body = slices((MUSE / 'muse_chat_session.cpp').read_text())
        (out / 'side_chat_head.inc').write_text(head)
        (out / 'side_chat.inc').write_text(body)
        json = require_cjson(cjson_dir())
        san = sanitizer_flags()
        cc = [*shlex.split(os.environ.get('CC', 'cc')), '-std=c11', '-g', '-O1', *san, '-I', str(out), '-I', str(json),
              '-I', str(MUSE)]
        objects = []
        for src, extra in ((json / 'cJSON.c', ['-Wno-deprecated-declarations']), (MUSE / 'muse_resend.c', [])):
            obj = out / (src.stem + '.o')
            result = subprocess.run([*cc, *extra, '-c', str(src), '-o', str(obj)], capture_output=True, text=True)
            if result.returncode:
                raise AssertionError(result.stdout + result.stderr)
            objects.append(str(obj))
        cls.binary = out / 'side_chat'
        result = subprocess.run(
            [*shlex.split(os.environ.get('CXX', 'c++')), '-std=gnu++17', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
             '-Wno-unused-function', *san, '-I', str(out), '-I', str(json), '-I', str(MUSE), '-I', str(ROOT / 'tests'),
             str(ROOT / 'tests/muse_side_chat_harness.cpp'), *objects, '-o', str(cls.binary)],
            capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)

    def run_mode(self, mode):
        result = run_child([str(self.binary), str(mode)], capture_output=True, text=True, timeout=120, env=ENV)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), 'ok')

    def test_a_deleted_side_chats_note_goes_again_to_a_new_one_stored_off_the_sessions_task(self):
        self.run_mode(0)

    def test_a_chat_chosen_during_a_turn_is_followed_from_the_next_turn(self):
        self.run_mode(1)

    def test_a_chat_chosen_between_turns_is_followed_at_once_but_not_during_a_call(self):
        self.run_mode(2)

    def test_an_acknowledged_note_is_reported_sent_when_its_new_subscription_cant_open(self):
        self.run_mode(3)

    def test_a_side_chat_muse_hasnt_made_is_followed_from_its_first_notes_ack(self):
        self.run_mode(4)

    def test_a_chat_chosen_during_a_typed_turn_is_the_next_ones(self):
        self.run_mode(5)

    def test_a_side_chat_muse_hasnt_made_is_followed_once_a_call_to_it_is_over(self):
        self.run_mode(6)


class SideChatSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        stage = Path(cls.tmp.name)
        for source in MUSE.glob('*.h'):
            shutil.copyfile(source, stage / source.name)
        shutil.copyfile(MUSE / 'muse_settings.c', stage / 'muse_settings.c')
        shutil.copyfile(ROOT / 'tests/muse_ptt_ui_fakes.h', stage / 'muse_ptt_ui_fakes.h')
        for name in FAKE_HEADERS:
            p = stage / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('#include "muse_ptt_ui_fakes.h"\n')
        (stage / 'sdkconfig.h').write_text('#define CONFIG_MUSE_DEFAULT_VOLUME 20\n')
        cls.binary = stage / 'chat_settings'
        result = subprocess.run(
            [*shlex.split(os.environ.get('CC', 'cc')), '-std=gnu11', '-Wall', '-Wextra', '-Werror',
             '-Wno-unused-parameter', '-Wno-unused-function', '-ffunction-sections', '-fdata-sections', *LINK_GC,
             *sanitizer_flags(), '-include', str(ROOT / 'tests/host_compat.h'), '-I', str(stage),
             str(ROOT / 'tests/muse_chat_settings_harness.c'), '-o', str(cls.binary)],
            capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stdout + result.stderr)

    def run_mode(self, mode):
        result = run_child([str(self.binary), str(mode)], capture_output=True, text=True, timeout=120,
                           env={**os.environ, 'ASAN_OPTIONS': 'detect_leaks=0:halt_on_error=1'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), 'ok')

    def test_ids_read_from_flash_are_checked_before_they_reach_a_request(self):
        self.run_mode(0)

    def test_a_choice_in_settings_is_stored_before_it_returns(self):
        self.run_mode(1)

    def test_the_sessions_replacement_takes_effect_at_once_and_is_stored_off_its_task(self):
        self.run_mode(2)

    def test_a_chat_chosen_meanwhile_is_not_replaced(self):
        self.run_mode(3)

    def test_the_last_choice_is_the_one_stored(self):
        self.run_mode(4)

    def test_without_a_task_the_replacement_holds_for_this_boot_and_the_next_tries_again(self):
        self.run_mode(5)

    def test_an_owner_change_drops_the_side_chats(self):
        self.run_mode(6)


if __name__ == '__main__':
    unittest.main()

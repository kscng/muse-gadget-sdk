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

"""The AXP2101 power key: muse_pmu.c against a fake register file, and the
boards that talk on PWR, whose talk can outlast the PMU's 10 s hold-off."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))   # its helpers, also when run from esp32/ as tests.<module>
from host_sanitizers import sanitizer_flags  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MUSE = ROOT / "components/muse"
TESTS = ROOT / "tests"


def cc():
    return shlex.split(os.environ.get("CC", "cc"))


def functions(source, name):
    """Every definition of a static function, in order (a board can have one
    per #if branch)."""
    found = []
    for match in re.finditer(r"^static (?:unsigned|int|void) " + name + r"\([^)]*\)\n\{", source, re.M):
        depth, end = 1, source.index("{", match.start()) + 1
        while depth:
            depth += (source[end] == "{") - (source[end] == "}")
            end += 1
        found.append(source[match.start():end])
    return found


def defines(source, pattern):
    return "\n".join(re.findall(r"^#define (?:" + pattern + r")\b.*", source, re.M))


class MusePmu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.tmp.name) / "muse_pmu"
        built = subprocess.run([*cc(), "-std=gnu11", "-Wall", "-Wextra", "-Werror", *sanitizer_flags(),
                                "-I", str(TESTS / "pmu_fakes"), "-I", str(MUSE), str(TESTS / "muse_pmu_harness.c"),
                                "-o", str(cls.binary)], capture_output=True, text=True)
        if built.returncode:
            raise AssertionError(built.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_case(self, case):
        result = subprocess.run([str(self.binary), str(case)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_init_sets_10s_hold_off_and_leaves_key_shutdowns(self):
        self.run_case(0)

    def test_key_shutdown_changes_only_its_bit(self):
        self.run_case(1)

    def test_i2c_errors_are_returned(self):
        self.run_case(2)

    def test_no_pmu_is_invalid_state_and_quiet(self):
        self.run_case(3)

    def test_16s_shutdown_is_off_only_while_held(self):
        self.run_case(4)

    def test_16s_shutdown_errors(self):
        self.run_case(5)

    def test_low_battery_cut_only_on_battery_below_the_gauge_threshold(self):
        self.run_case(6)

    def test_gauge_percentage_counts_only_while_the_gauge_reads_back_on(self):
        self.run_case(7)

    def test_checked_key_read_is_complete_only_after_a_good_read_and_clear(self):
        self.run_case(8)

    def test_a_latched_press_was_seen_up_at_the_read_before(self):
        self.run_case(9)


# Fakes for the boards' poll_buttons(): GPIO buttons and the PMU's latched key
# edges, one queued per poll, and every muse_pmu_set_key_shutdown() call.
FAKES = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdlib.h>
#define ESP_OK 0
#define ESP_FAIL -1
typedef int esp_err_t;
#define FAKE static __attribute__((unused))   /* not every board calls every fake */
#include <stdint.h>
typedef struct { unsigned next; uint32_t up_seq; } muse_gpio_button_t;
FAKE unsigned muse_gpio_button_poll(muse_gpio_button_t *b) { unsigned e = b->next; b->next = 0; return e; }
static unsigned s_pmu_key;
FAKE unsigned muse_pmu_poll_key(void) { unsigned e = s_pmu_key; s_pmu_key = 0; return e; }
FAKE unsigned muse_input_press_seen_for(unsigned events) { return events; }   /* each key's evidence: test_pairing_fresh_press */
FAKE void muse_input_press_seen_up(uint32_t seq) { (void)seq; }
/* A new prompt showing: the next poll reads the key, whatever the count (muse_pmu.c). */
static bool new_showing;
FAKE bool muse_pmu_key_due(unsigned *tick, unsigned every) {
    bool due = (*tick)++ % every == 0 || new_showing;
    new_showing = false;
    return due;
}
static int calls;
static bool shutdown_on = true;
static esp_err_t set_err;
static void (*set_hook)(void);   /* runs inside the call (a case's: the time it takes) */
FAKE esp_err_t muse_pmu_set_key_shutdown(bool on) {
    ++calls;
    if (set_hook) set_hook();
    if (set_err) return set_err;
    shutdown_on = on;
    return ESP_OK;
}
'''


class PowerKeyTalkBoards(unittest.TestCase):
    """Held, a PWR that talks keeps the PMU from powering off; released, the
    hold-to-off works again. Other keys, and boards that don't talk on PWR,
    leave it alone."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        header = (MUSE / "muse_board.h").read_text()
        pmu = (MUSE / "muse_pmu.h").read_text()
        cls.flags = defines(header, r"MUSE_BTN_\w+") + "\n" + defines(pmu, r"MUSE_PMU_KEY_\w+") + "\n"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def build_and_run(self, name, code, *args):
        path = Path(self.tmp.name) / (name + ".c")
        path.write_text(FAKES + self.flags + code)
        built = subprocess.run([*cc(), "-std=gnu11", "-Wall", "-Wextra", "-Werror", *sanitizer_flags(), str(path),
                                "-o", str(path.with_suffix(""))], capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        result = subprocess.run([str(path.with_suffix("")), *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def board(self, name):
        return (MUSE / "boards" / name).read_text()

    def test_waveshare_18_standby(self):
        source = self.board("board_waveshare_s3_18.c")
        self.assertIn(".wait_buttons = wait_buttons,", source)
        self.build_and_run("s3_18", defines(source, r"PMU_KEY_EVERY|PMU_REST_MS") + r'''
static muse_gpio_button_t s_boot;
static unsigned pmu_tick;
static int waited;
static void muse_gpio_buttons_wait(muse_gpio_button_t *const *buttons, int n, int ms) {
    assert(n == 1 && buttons[0] == &s_boot);
    waited = ms;
}
''' + functions(source, "poll_buttons")[0] + "\n" + functions(source, "wait_buttons")[0] + r'''
int main(void) {
    /* Awake, still poll the PMU every other tick. */
    assert(!poll_buttons());
    s_pmu_key = MUSE_PMU_KEY_PRESS;
    assert(!poll_buttons());
    assert(poll_buttons() == MUSE_BTN_AUX_PRESS);

    /* A newly shown pairing prompt must not wait for the next PMU tick. */
    new_showing = true;
    s_pmu_key = MUSE_PMU_KEY_RELEASE;
    assert(poll_buttons() == MUSE_BTN_AUX_RELEASE);
    s_pmu_key = MUSE_PMU_KEY_PRESS;
    assert(poll_buttons() == MUSE_BTN_AUX_PRESS);

    /* A wait ends the skip. Even an early BOOT wake must drain PWR. */
    wait_buttons(10000);
    assert(waited == 200);
    s_boot.next = MUSE_BTN_TALK_PRESS;
    s_pmu_key = MUSE_PMU_KEY_RELEASE;
    assert(poll_buttons() == (MUSE_BTN_TALK_PRESS | MUSE_BTN_AUX_RELEASE));

    /* Keep shorter deadlines and both edges of a short press. */
    wait_buttons(15);
    assert(waited == 15);
    s_pmu_key = MUSE_PMU_KEY_PRESS | MUSE_PMU_KEY_RELEASE;
    assert(poll_buttons() == (MUSE_BTN_AUX_PRESS | MUSE_BTN_AUX_RELEASE));
    wait_buttons(1000);
    assert(waited == 200 && !poll_buttons());
}
''')

    def test_waveshare_175c_pwr(self):
        source = self.board("board_waveshare_s3_175c.c")
        polls = functions(source, "poll_buttons")
        pwr = next(f for f in polls if "s_pwr" in f)
        self.build_and_run("s3_175c", r'''
static muse_gpio_button_t s_pwr, s_boot;
''' + pwr + r'''
int main(void) {
    s_pwr.next = MUSE_BTN_TALK_PRESS;
    assert(poll_buttons() == MUSE_BTN_TALK_PRESS);
    assert(calls == 1 && !shutdown_on);
    for (int i = 0; i < 1500; i++) assert(poll_buttons() == 0);   /* held 15 s, past MAX_SECS */
    assert(calls == 1 && !shutdown_on);
    s_pwr.next = MUSE_BTN_TALK_RELEASE;
    assert(poll_buttons() == MUSE_BTN_TALK_RELEASE);
    assert(calls == 2 && shutdown_on);
    s_boot.next = MUSE_BTN_TALK_PRESS;   /* BOOT is aux */
    assert(poll_buttons() == MUSE_BTN_AUX_PRESS);
    s_boot.next = MUSE_BTN_TALK_RELEASE;
    assert(poll_buttons() == MUSE_BTN_AUX_RELEASE && calls == 2);
    /* Held through boot, PWR's first edge is a release: on, as it was. */
    s_pwr.next = MUSE_BTN_TALK_RELEASE;
    assert(poll_buttons() == MUSE_BTN_TALK_RELEASE && calls == 3 && shutdown_on);
    /* The PMU not answering doesn't stop the talk. */
    set_err = ESP_FAIL;
    s_pwr.next = MUSE_BTN_TALK_PRESS;
    assert(poll_buttons() == MUSE_BTN_TALK_PRESS && calls == 4);
    return 0;
}
''')

    def test_waveshare_175_boot_talks_and_pwr_is_left_to_the_pmu(self):
        source = self.board("board_waveshare_s3_175c.c")
        polls = functions(source, "poll_buttons")
        pmu = next(f for f in polls if "muse_pmu_poll_key" in f)
        self.build_and_run("s3_175", defines(source, r"PMU_KEY_EVERY") + r'''
static muse_gpio_button_t s_boot;
''' + pmu + r'''
int main(void) {
    s_boot.next = MUSE_BTN_TALK_PRESS;
    assert(poll_buttons() == MUSE_BTN_TALK_PRESS);
    s_pmu_key = MUSE_PMU_KEY_PRESS;   /* PWR is aux; a long hold still powers off */
    unsigned ev = 0;
    for (int i = 0; i < 4; i++) ev |= poll_buttons();
    assert(ev == MUSE_BTN_AUX_PRESS);
    s_pmu_key = MUSE_PMU_KEY_RELEASE;
    ev = 0;
    for (int i = 0; i < 4; i++) ev |= poll_buttons();
    assert(ev == MUSE_BTN_AUX_RELEASE);
    assert(calls == 0);
    return 0;
}
''')

    def test_m5stack_cores3_pwr(self):
        # The Stack-Chan's PWR, the same turns from checked reads only: stackchan_pwr below.
        self.check_m5stack_pwr("board_m5stack_cores3.c")

    def check_m5stack_pwr(self, name):
        source = self.board(name)
        (poll,) = functions(source, "poll_buttons")
        self.build_and_run(name[:-2], defines(source, r"PMU_KEY_EVERY") + r'''
static bool s_pmu = true;
''' + poll + r'''
/* The PMU is read every PMU_KEY_EVERY polls. */
static unsigned poll_pmu(unsigned key) {
    s_pmu_key = key;
    unsigned ev = 0;
    for (int i = 0; i < PMU_KEY_EVERY; i++) ev |= poll_buttons();
    assert(s_pmu_key == 0);
    return ev;
}
int main(void) {
    assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS);
    assert(calls == 1 && !shutdown_on);
    for (int i = 0; i < 750; i++) assert(poll_pmu(0) == 0);   /* held 15 s */
    assert(calls == 1);
    assert(poll_pmu(MUSE_PMU_KEY_RELEASE | MUSE_PMU_KEY_LONG) == MUSE_BTN_TALK_RELEASE);
    assert(calls == 2 && shutdown_on);
    /* A tap inside one read: press then release, so still released. */
    assert(poll_pmu(MUSE_PMU_KEY_PRESS | MUSE_PMU_KEY_RELEASE | MUSE_PMU_KEY_CLICK) ==
           (MUSE_BTN_TALK_PRESS | MUSE_BTN_TALK_RELEASE));
    assert(calls == 2 && shutdown_on);
    /* Held, then both edges inside one read (let go and pressed, or let go, pressed and let go: the latch can't
     * tell): up after them. The new press takes the turn (released first, talk_button's order) and lets it go at
     * the next poll, so no turn stays open with PWR up, and the hold-off's shutdown is back on. */
    poll_pmu(MUSE_PMU_KEY_PRESS);
    assert(calls == 3 && !shutdown_on);
    s_pmu_key = MUSE_PMU_KEY_RELEASE | MUSE_PMU_KEY_PRESS;
    unsigned both = 0;
    while (s_pmu_key) both = poll_buttons();       /* up to the poll that reads the PMU */
    assert(both == (MUSE_BTN_TALK_RELEASE | MUSE_BTN_TALK_PRESS) && calls == 4 && shutdown_on);
    assert(poll_buttons() == MUSE_BTN_TALK_RELEASE);
    assert(poll_pmu(0) == 0);
    /* The PMU not answering doesn't stop the talk. */
    set_err = ESP_FAIL;
    assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS && calls == 5);
    poll_pmu(MUSE_PMU_KEY_RELEASE);
    /* A prompt shows between reads: its first poll (its arming's) reads the key. */
    poll_buttons();
    s_pmu_key = MUSE_PMU_KEY_PRESS;
    new_showing = true;
    assert(poll_buttons() == MUSE_BTN_TALK_PRESS);
    return 0;
}
''')

    def test_m5stack_stackchan_pwr_after_a_called_off_shutdown(self):
        """Once a called-off low-battery power-off held the input task up (keys_stale), the PMU's latched
        edges are of unknown age: no press among them counts, only a complete read followed by a complete
        read that finds the latch empty ends that, and a release a read saw among them still counts, once."""
        self.stackchan_pwr(0)

    def test_m5stack_stackchan_pwr_counts_only_fresh_complete_reads(self):
        """A press counts only from a complete read (read and cleared) done within KEY_FRESH_MS of when the
        last complete one began: a failed read or clear, the first read after boot or one too long after the
        last drains the latch first, and a release a read saw still counts once even when its clear failed,
        whether that clear took effect or not. A hold-off update that fails is tried again at each read, an
        empty latch's too, until the PMU takes it, and makes up no edge."""
        self.stackchan_pwr(1)

    def test_m5stack_stackchan_pwr_freshness_covers_its_own_i2c_work(self):
        """The age check is the last step before a press goes out: time the read, the clear and the hold-off
        update take counts. A hold-off update that succeeds within the budget lets the press out; one that
        fails after 50 ms (a timeout, the hold-off left as it was, a prompt drawn meanwhile) or a slow read
        and clear leaves it past KEY_FRESH_MS, so it counts for nothing; its release still does. No press
        ever goes out more than KEY_FRESH_MS after it began."""
        self.stackchan_pwr(2)

    def test_m5stack_stackchan_pwr_release_after_a_failed_clear_restores_the_hold_off(self):
        """A press whose clear fails without taking effect, released before the drain: the drain's read sees
        the press and the release together, and the key is up, so the hold-to-off comes back on, also when the
        hold-off update failed at the press."""
        self.stackchan_pwr(3)

    def stackchan_pwr(self, case):
        source = self.board("board_m5stack_stackchan.c")
        (poll,) = functions(source, "poll_buttons")
        (stale,) = functions(source, "keys_stale")
        (hold,) = functions(source, "key_hold_follows")
        (sync,) = functions(source, "key_hold_sync")
        (edges,) = functions(source, "stale_edges")
        (drain,) = functions(source, "stale_keys_drain")
        self.build_and_run("stackchan%d" % case, defines(source, r"PMU_KEY_EVERY|KEY_FRESH_MS") + r"""
#include <stdint.h>
#define TAG "stackchan"
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_TIMEOUT 0x107
#define ESP_LOGW(tag, ...) ((void)(tag))
FAKE const char *esp_err_to_name(esp_err_t e) { (void)e; return "error"; }
static bool s_pmu = true;
static int64_t now_us = 100000;   /* the clock, from 0.1 s after boot: 10 ms a poll (poll_pmu), and what a case adds */
static int64_t esp_timer_get_time(void) { return now_us; }
/* The PMU's latch and its checked read (muse_pmu_poll_key_witnessed): what a good read saw, then cleared,
 * unless the read fails (nothing seen) or the clear fails, without taking effect or after it. arrive: an
 * edge latched just after the next read. */
static unsigned s_latch, arrive;
static int read_faults, clear_faults, applied_clear_faults, reads;
static int64_t read_us, clear_us, hold_us;   /* what the read, the clear and the hold-off update take */
static int64_t prompt_at = -1;   /* a prompt drawn while the hold-off update runs */
static void hold_takes_time(void) { now_us += hold_us / 2; prompt_at = now_us; now_us += hold_us - hold_us / 2; }
static esp_err_t muse_pmu_poll_key_witnessed(unsigned *seen) {
    *seen = 0;
    reads++;
    now_us += read_us;
    if (read_faults) { read_faults--; return ESP_FAIL; }
    *seen = s_latch;
    if (s_latch) now_us += clear_us;
    if (s_latch && clear_faults) { clear_faults--; s_latch |= arrive; arrive = 0; return ESP_FAIL; }
    bool applied_fault = s_latch && applied_clear_faults;
    if (applied_fault) applied_clear_faults--;
    s_latch = arrive;
    arrive = 0;
    return applied_fault ? ESP_FAIL : ESP_OK;
}
FAKE bool muse_pmu_key_press_due(void) { return false; }   /* this latch reports each edge at the read that saw it */
""" + self.key_statics(source) + stale + hold + sync + edges + drain + poll + r"""
/* One PMU read's worth of polls, the latch holding key first; a press that goes out is never older than
 * KEY_FRESH_MS (from when it was latched). */
static int64_t pressed_at;
static unsigned poll_pmu(unsigned key) {
    s_latch |= key;
    if (key & MUSE_PMU_KEY_PRESS) pressed_at = now_us;
    unsigned ev = 0;
    for (int i = 0; i < PMU_KEY_EVERY; i++) { now_us += 10000; ev |= poll_buttons(); }
    assert(!(ev & MUSE_BTN_TALK_PRESS) || now_us - pressed_at <= KEY_FRESH_MS * 1000);
    return ev;
}
int main(int argc, char **argv) {
    (void)argc;
    /* After boot: the first read's edges are of unknown age; the latch is drained, then presses count. */
    assert(poll_pmu(MUSE_PMU_KEY_PRESS) == 0 && s_keys_stale && !shutdown_on);
    assert(poll_pmu(0) == 0 && !s_keys_stale);
    assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && shutdown_on);
    assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS && !shutdown_on);
    assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && shutdown_on);
    /* Held, then both edges inside one fresh read: the PMU reports a release and a new press still down apart, at
     * two reads (muse_pmu_poll_key_witnessed), so this is the latch's short press: PWR counts as up after it. The
     * turn goes as on the CoreS3: the new press takes it and lets it go at the next poll, and the hold-to-off is
     * back on. */
    assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS && !shutdown_on);
    s_latch = MUSE_PMU_KEY_RELEASE | MUSE_PMU_KEY_PRESS | MUSE_PMU_KEY_CLICK;
    unsigned both = 0;
    while (s_latch) { now_us += 10000; both = poll_buttons(); }   /* up to the poll that reads the PMU */
    assert(both == (MUSE_BTN_TALK_RELEASE | MUSE_BTN_TALK_PRESS) && shutdown_on);
    now_us += 10000;
    assert(poll_buttons() == MUSE_BTN_TALK_RELEASE && shutdown_on);
    assert(poll_pmu(0) == 0 && shutdown_on);
    /* A prompt shows between reads: its first poll (its arming's) reads the key. */
    now_us += 10000;
    assert(poll_buttons() == 0);
    s_latch = MUSE_PMU_KEY_PRESS;
    pressed_at = now_us;
    new_showing = true;
    now_us += 10000;
    assert(poll_buttons() == MUSE_BTN_TALK_PRESS && !shutdown_on);
    assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && shutdown_on);
    if (argv[1][0] == '2') {
        /* The last complete read began at t0; a press latched right after it; the next read begins about
         * 210 ms on, its read and clear take 10 ms each, and the hold-off update 10 ms, done: out at 240 ms. */
        set_hook = hold_takes_time;
        poll_pmu(0);
        int64_t t0 = now_us - 10000;   /* poll_pmu's PMU read began one poll (10 ms) before its end */
        read_us = clear_us = hold_us = 10000;
        s_latch = MUSE_PMU_KEY_PRESS;
        pressed_at = t0 + 1000;
        now_us = t0 + 200000;
        int at = calls;
        assert(poll_pmu(0) == MUSE_BTN_TALK_PRESS && calls == at + 1 && !shutdown_on);
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && shutdown_on);
        /* The same, and the hold-off update fails, timing out after 50 ms (the hold-off left as it was), a
         * prompt drawn meanwhile: past 250 ms by the time the press would go out, so it doesn't; the latch
         * is drained, and once the fault is gone the drain's empty read takes the hold-off, and the release
         * and a new press count. */
        poll_pmu(0);
        t0 = now_us - 10000 - read_us;   /* that read began before its own read time */
        hold_us = 50000;
        set_err = ESP_ERR_TIMEOUT;
        prompt_at = -1;
        s_latch = MUSE_PMU_KEY_PRESS;
        pressed_at = t0 + 1000;
        now_us = t0 + 200000;
        at = calls;
        assert(poll_pmu(0) == 0 && calls == at + 1 && shutdown_on && s_keys_stale && prompt_at > pressed_at);
        set_err = ESP_OK;
        hold_us = 0;
        assert(poll_pmu(0) == 0 && !s_keys_stale && !shutdown_on);
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && shutdown_on);
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS && !shutdown_on);
        /* A slow read and clear alone (25 ms each from 220 ms): late, no press; its release counts. */
        hold_us = 0;
        poll_pmu(MUSE_PMU_KEY_RELEASE);
        poll_pmu(0);
        t0 = now_us - 10000 - read_us;
        read_us = clear_us = 25000;
        now_us = t0 + 210000;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS | MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && s_keys_stale);
        read_us = clear_us = 0;
        assert(poll_pmu(0) == 0 && !s_keys_stale);
        return 0;
    }
    if (argv[1][0] == '3') {
        /* The press read, its clear failing without effect, the hold-off taken off; released before the drain. */
        clear_faults = 1;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == 0 && s_keys_stale && !shutdown_on && s_latch == MUSE_PMU_KEY_PRESS);
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && !s_keys_stale && shutdown_on);
        assert(poll_pmu(0) == 0 && shutdown_on);
        /* The same with the hold-off update failing at the press too, then working again. */
        clear_faults = 1; set_err = ESP_FAIL;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == 0 && s_keys_stale && shutdown_on);
        set_err = ESP_OK;
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && !s_keys_stale && shutdown_on);
        assert(poll_pmu(0) == 0 && shutdown_on && s_hold_wanted);
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS && !shutdown_on);   /* a new press counts */
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && shutdown_on);
        return 0;
    }
    if (argv[1][0] == '0') {
        /* Pressed and let go during the hold-up, latched together: the press goes, the release counts. */
        keys_stale(); s_latch = MUSE_PMU_KEY_PRESS | MUSE_PMU_KEY_RELEASE; reads = 0;
        assert(poll_pmu(0) == MUSE_BTN_TALK_RELEASE && reads == 2 && !s_keys_stale);
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS);   /* a press after the drain counts */
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE);
        /* Still held: no press now, the hold-off follows the key; its release, then a new press, count. */
        keys_stale(); s_latch = MUSE_PMU_KEY_PRESS;
        assert(poll_pmu(0) == 0 && !s_keys_stale && !shutdown_on);
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && shutdown_on);
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS);
        poll_pmu(MUSE_PMU_KEY_RELEASE);
        /* A read or a clear that fails, however many times and however long the polls take: no press counts
         * and the latch stays to drain. */
        keys_stale(); s_latch = MUSE_PMU_KEY_PRESS; read_faults = 100; reads = 0;
        for (int i = 0; i < 100; i++) assert(poll_pmu(0) == 0 && s_keys_stale);
        clear_faults = 3;
        for (int i = 0; i < 3; i++) assert(poll_pmu(0) == 0 && s_keys_stale);
        assert(s_latch == MUSE_PMU_KEY_PRESS && reads == 103);
        assert(poll_pmu(0) == 0 && !s_keys_stale && !s_latch);
        /* An edge latched between the read and the one that should find the latch empty: not empty yet; a
         * release in it counts, no press does, until a read finds it empty. */
        keys_stale(); s_latch = MUSE_PMU_KEY_RELEASE; arrive = MUSE_PMU_KEY_PRESS;
        assert(poll_pmu(0) == MUSE_BTN_TALK_RELEASE && s_keys_stale);
        assert(poll_pmu(0) == 0 && !s_keys_stale);
        /* Nothing latched: the first good pair of reads ends it. */
        keys_stale();
        assert(poll_pmu(0) == 0 && !s_keys_stale);
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS);
        poll_pmu(MUSE_PMU_KEY_RELEASE);
    } else {
        /* A hold-off update that fails doesn't hold the press up; it's tried again at each read, an empty
         * latch's too, with no edge made up, until the PMU takes it, then nothing more is written. The same for
         * the release. */
        int at = calls;
        set_err = ESP_FAIL;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS && calls == at + 1 && shutdown_on);
        assert(poll_pmu(0) == 0 && calls == at + 2 && shutdown_on);
        set_err = ESP_OK;
        assert(poll_pmu(0) == 0 && calls == at + 3 && !shutdown_on);
        assert(poll_pmu(0) == 0 && calls == at + 3);
        set_err = ESP_FAIL;
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && calls == at + 4 && !shutdown_on);
        set_err = ESP_OK;
        assert(poll_pmu(0) == 0 && calls == at + 5 && shutdown_on);
        assert(poll_pmu(0) == 0 && calls == at + 5);
        /* A read begun up to KEY_FRESH_MS after the last complete one counts; one later than that doesn't:
         * the latch is drained and a new press counts. */
        now_us += (KEY_FRESH_MS - 30) * 1000;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS);
        poll_pmu(MUSE_PMU_KEY_RELEASE);
        now_us += KEY_FRESH_MS * 1000;   /* the input task held up */
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == 0 && s_keys_stale && !shutdown_on);
        assert(poll_pmu(0) == 0 && !s_keys_stale);
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && shutdown_on);
        /* A failed read: nothing seen, nothing made up; the press it missed is drained. */
        read_faults = 1;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == 0 && s_keys_stale);
        assert(poll_pmu(0) == 0 && !s_keys_stale && !s_latch && !shutdown_on);
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE);
        /* A press whose clear fails, applied or not: no press; once drained, a new press counts. */
        applied_clear_faults = 1;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == 0 && s_keys_stale && !s_latch);
        assert(poll_pmu(0) == 0 && !s_keys_stale);
        poll_pmu(MUSE_PMU_KEY_RELEASE);
        clear_faults = 1;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == 0 && s_keys_stale && s_latch == MUSE_PMU_KEY_PRESS);
        assert(poll_pmu(0) == 0 && !s_keys_stale && !s_latch);
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE);
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS);   /* held: a gesture under way */
        /* Its release, read, then a clear that fails after taking effect: the release still ends it, once;
         * the drain finds the latch empty. */
        applied_clear_faults = 1;
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && s_keys_stale && shutdown_on);
        assert(poll_pmu(0) == 0 && !s_keys_stale);
        /* The same with a clear that didn't take effect: the next read sees the release again, not reported
         * twice. */
        assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS);
        clear_faults = 1;
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && s_keys_stale);
        assert(s_latch == MUSE_PMU_KEY_RELEASE);
        assert(poll_pmu(0) == 0 && !s_keys_stale && !s_latch);
        /* While stale, a press and a release a read saw with a failed clear: the release only, never a
         * press, and the latch stays stale. */
        keys_stale(); applied_clear_faults = 1;
        assert(poll_pmu(MUSE_PMU_KEY_PRESS | MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && s_keys_stale);
        assert(poll_pmu(0) == 0 && !s_keys_stale);
        /* A read that fails with a release latched: no release made up. */
        keys_stale(); read_faults = 1;
        assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == 0 && s_keys_stale);
        assert(poll_pmu(0) == MUSE_BTN_TALK_RELEASE && !s_keys_stale);   /* the next read sees it */
    }
    return 0;
}
""", str(case))

    def test_m5stack_stackchan_pwr_hold_off_after_a_long_hold_and_a_click(self):
        """On the AXP2101's own latch (muse_pmu.c's read and clear of INTSTS2): held past the long press, then
        let go and clicked (pressed and let go) between two reads, INTSTS2 0x0B. PWR is up after it and no
        release is left to come, so the hardware hold-to-off is back on at that read, as on the CoreS3."""
        self.stackchan_latch(0)

    def test_m5stack_stackchan_pwr_a_held_back_press_ages_from_its_own_read(self):
        """On the AXP2101's own latch: held, then let go and pressed again between two reads. The PMU reports
        the release at that read and holds the press back for the next; the press was latched by the first of
        those reads, so its age runs from the read before it, not from the read that reports it: with complete
        reads at 0, 200 and 360 ms and the new press at 80 ms, it is 280 ms old and counts for nothing (the latch
        is drained); with reads at 0, 100 and 200 ms it goes out, 120 ms old."""
        self.stackchan_latch(1)

    @staticmethod
    def key_statics(source):
        """The board's own statics for its power key's reads, as declared there."""
        start, end = "static bool s_keys_stale, s_stale_release_sent;", "static int s_hold_applied = -1;\n"
        return source[source.index(start):source.index(end) + len(end)]

    def stackchan_latch(self, case):
        source = self.board("board_m5stack_stackchan.c")
        pmu = (MUSE / "muse_pmu.c").read_text()
        board_fns = "".join(functions(source, name)[0] for name in
                            ("keys_stale", "key_hold_follows", "key_hold_sync", "stale_edges", "stale_keys_drain",
                             "poll_buttons"))
        statics = self.key_statics(source)
        # muse_pmu.c's key read as it is, but muse_pmu_poll_key() (FAKES has a fake of it): poll_key() and what
        # follows muse_pmu_poll_key_witnessed() up to the power reading.
        read = pmu[pmu.index("/* PWR down after the edges reported so far"):pmu.index("\nunsigned muse_pmu_poll_key(void)")]
        read += pmu[pmu.index("esp_err_t muse_pmu_poll_key_witnessed("):
                    pmu.index("/* The reading, and in *has_battery")]
        self.build_and_run("stackchan_latch%d" % case, defines(source, r"PMU_KEY_EVERY|KEY_FRESH_MS")
                           + "\n" + defines(pmu, r"REG_INTSTS2|PKEY_\w+") + r"""
#include <stdint.h>
#define TAG "stackchan"
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_LOGW(tag, ...) ((void)(tag))
#define ESP_LOGE(tag, ...) ((void)(tag))
FAKE const char *esp_err_to_name(esp_err_t e) { (void)e; return "error"; }
static bool s_pmu = true;
static int64_t now_us;
static int64_t esp_timer_get_time(void) { return now_us; }
/* The AXP2101's INTSTS2 on a bus that never fails: write 1 to clear. */
static const void *s_dev = &s_dev;
static uint8_t s_intsts2;
static int reads;
static esp_err_t rd(uint8_t reg, uint8_t *val) { assert(reg == REG_INTSTS2); reads++; *val = s_intsts2; return ESP_OK; }
static esp_err_t wr(uint8_t reg, uint8_t val) { assert(reg == REG_INTSTS2); s_intsts2 &= (uint8_t)~val; return ESP_OK; }
static uint32_t muse_link_prompt_seq(void) { return 0; }
static uint32_t s_key_read_seq;
""" + read + statics + board_fns + r"""
/* The press a report may carry was made at pressed_at: none goes out more than KEY_FRESH_MS after it. */
static int64_t pressed_at;
static unsigned poll(void) {
    unsigned ev = poll_buttons();
    assert(!(ev & MUSE_BTN_TALK_PRESS) || now_us - pressed_at <= KEY_FRESH_MS * 1000);
    return ev;
}
/* Polls 10 ms apart up to ms (the input task as it runs): what they reported. */
static unsigned run_to(int64_t ms) {
    unsigned ev = 0;
    while (now_us < ms * 1000) { now_us += 10000; ev |= poll(); }
    return ev;
}
/* The input task back at ms after a hold-up: its polls there up to the one that reads the PMU. */
static unsigned read_at(int64_t ms) {
    unsigned ev = 0;
    now_us = ms * 1000;
    for (int before = reads; reads == before;) ev |= poll();
    return ev;
}
int main(int argc, char **argv) {
    (void)argc;
    /* Boot: the first read's edges are of unknown age, drained. */
    assert(run_to(1000) == 0 && !s_keys_stale && shutdown_on);
    /* PWR pressed and held past the PMU's long press: the hold-to-off goes off. */
    s_intsts2 = PKEY_NEG_EDGE; pressed_at = now_us;
    assert(run_to(1100) == MUSE_BTN_TALK_PRESS && !shutdown_on);
    run_to(3500);
    s_intsts2 = PKEY_LONG;
    assert(run_to(4000) == 0 && !shutdown_on);
    if (argv[1][0] == '0') {
        /* Let go, then a click, between two reads: INTSTS2 0x0B. The click's press and release, the held turn let
         * go at the next poll; PWR is up and nothing more comes: the hold-to-off is on, and stays on. */
        s_intsts2 = PKEY_POS_EDGE | PKEY_NEG_EDGE | PKEY_SHORT; pressed_at = now_us;
        assert(s_intsts2 == 0x0B);
        assert(run_to(4100) == (MUSE_BTN_TALK_PRESS | MUSE_BTN_TALK_RELEASE) && shutdown_on);
        assert(run_to(6000) == 0 && shutdown_on);
        /* A tap from up, the same bits: the hold-to-off stays on. */
        s_intsts2 = PKEY_NEG_EDGE | PKEY_POS_EDGE | PKEY_SHORT; pressed_at = now_us;
        assert(run_to(6100) == (MUSE_BTN_TALK_PRESS | MUSE_BTN_TALK_RELEASE) && shutdown_on);
        /* Held, then let go and pressed again with no short press (a new press still down): its release at one
         * read, the new press at the next, off again until its own release. */
        s_intsts2 = PKEY_NEG_EDGE; pressed_at = now_us;
        assert(run_to(6200) == MUSE_BTN_TALK_PRESS && !shutdown_on);
        run_to(8700);
        s_intsts2 = PKEY_LONG;
        run_to(9000);
        s_intsts2 = PKEY_POS_EDGE | PKEY_NEG_EDGE; pressed_at = now_us;
        assert(read_at(9010) == MUSE_BTN_TALK_RELEASE);
        assert(read_at(9030) == MUSE_BTN_TALK_PRESS && !shutdown_on);
        s_intsts2 = PKEY_POS_EDGE;
        assert(run_to(9100) == MUSE_BTN_TALK_RELEASE && shutdown_on);
        return 0;
    }
    /* The last complete read began at t0 (nothing latched); let go and pressed again at t0 + 80 ms, the input
     * task held up until t0 + 200 ms: that read reports the release, the press is held back for the next. */
    int64_t t0 = s_key_read_us / 1000;
    s_intsts2 = PKEY_POS_EDGE | PKEY_NEG_EDGE; pressed_at = (t0 + 80) * 1000;
    assert(read_at(t0 + 200) == MUSE_BTN_TALK_RELEASE);
    /* Held up again until t0 + 360 ms: the press, 280 ms old, counts for nothing, the latch is drained. PWR is
     * still down: the hold-to-off is off. */
    assert(read_at(t0 + 360) == 0 && s_keys_stale && !shutdown_on);
    assert(read_at(t0 + 380) == 0 && !s_keys_stale);
    s_intsts2 = PKEY_POS_EDGE;
    assert(run_to(t0 + 450) == MUSE_BTN_TALK_RELEASE && shutdown_on);
    /* The same with reads at t1, t1 + 100 and t1 + 200 ms: the press goes out at the last, 120 ms old. */
    s_intsts2 = PKEY_NEG_EDGE; pressed_at = now_us;
    assert(run_to(t0 + 550) == MUSE_BTN_TALK_PRESS);
    run_to(t0 + 3500);
    s_intsts2 = PKEY_LONG;
    run_to(t0 + 4000);
    int64_t t1 = s_key_read_us / 1000;
    s_intsts2 = PKEY_POS_EDGE | PKEY_NEG_EDGE; pressed_at = (t1 + 80) * 1000;
    assert(read_at(t1 + 100) == MUSE_BTN_TALK_RELEASE);
    assert(read_at(t1 + 200) == MUSE_BTN_TALK_PRESS && !s_keys_stale && !shutdown_on);
    return 0;
}
""", str(case))

    def test_waveshare_216_pwr_but_not_key3(self):
        source = self.board("board_waveshare_s3_216.c")
        (poll,) = functions(source, "poll_buttons")
        self.build_and_run("s3_216", defines(source, r"PMU_KEY_EVERY") + r'''
static muse_gpio_button_t s_key, s_boot;
''' + poll + r'''
static unsigned poll_pmu(unsigned key) {
    s_pmu_key = key;
    unsigned ev = 0;
    for (int i = 0; i < PMU_KEY_EVERY; i++) ev |= poll_buttons();
    assert(s_pmu_key == 0);
    return ev;
}
int main(void) {
    /* KEY3 talks without the PMU. */
    s_key.next = MUSE_BTN_TALK_PRESS;
    assert(poll_pmu(0) == MUSE_BTN_TALK_PRESS);
    s_key.next = MUSE_BTN_TALK_RELEASE;
    assert(poll_pmu(0) == MUSE_BTN_TALK_RELEASE);
    assert(calls == 0);
    /* PWR does. */
    assert(poll_pmu(MUSE_PMU_KEY_PRESS) == MUSE_BTN_TALK_PRESS);
    assert(calls == 1 && !shutdown_on);
    for (int i = 0; i < 750; i++) assert(poll_pmu(0) == 0);
    assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE);
    assert(calls == 2 && shutdown_on);
    /* A whole press inside one read (a click between reads) is a tap: its press and its release, PWR up after it. */
    assert(poll_pmu(MUSE_PMU_KEY_PRESS | MUSE_PMU_KEY_RELEASE) == (MUSE_BTN_TALK_PRESS | MUSE_BTN_TALK_RELEASE));
    assert(calls == 3 && shutdown_on);
    assert(poll_pmu(0) == 0);
    /* KEY3 held through a PWR press: PWR's press hands talk to it (KEY3's let go first, PWR's press its own), and
     * PWR's release ends it; KEY3's, after, ends nothing. */
    s_key.next = MUSE_BTN_TALK_PRESS;
    assert(poll_pmu(0) == MUSE_BTN_TALK_PRESS);
    assert(poll_pmu(MUSE_PMU_KEY_PRESS) == (MUSE_BTN_TALK_RELEASE | MUSE_BTN_TALK_PRESS) && calls == 4 && !shutdown_on);
    assert(poll_pmu(MUSE_PMU_KEY_RELEASE) == MUSE_BTN_TALK_RELEASE && calls == 5 && shutdown_on);
    s_key.next = MUSE_BTN_TALK_RELEASE;
    assert(poll_pmu(0) == 0 && calls == 5);
    /* BOOT is aux. */
    s_boot.next = MUSE_BTN_TALK_PRESS;
    assert(poll_pmu(0) == MUSE_BTN_AUX_PRESS && calls == 5);
    return 0;
}
''')

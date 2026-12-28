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

"""A GPIO key held at power-on never starts a turn: button_init reads the real pin, and the
held key's release is swallowed (no orphan release for a gesture to read). A key let go while
the board starts loses no later release, and the StopWatch's PM1 interrupt line, only ever
waited on, still lets the paused wait sleep when it was low at boot."""
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from host_sanitizers import sanitizer_flags  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
MUSE = ROOT / 'components/muse'

PRELUDE = r'''
#include <stdio.h>
#include <stdbool.h>
#include <stdint.h>

typedef int gpio_num_t;
typedef int esp_err_t;
#define ESP_OK 0
typedef struct { uint64_t pin_bit_mask; int mode; int pull_up_en; int pull_down_en; int intr_type; } gpio_config_t;
#define GPIO_MODE_INPUT 1
#define GPIO_PULLUP_ENABLE 1
#define GPIO_PULLUP_DISABLE 0
#define GPIO_IS_VALID_OUTPUT_GPIO(g) ((g) < 32)
#define GPIO_INTR_LOW_LEVEL 4
#define GPIO_INTR_HIGH_LEVEL 5
#define GPIO_NUM_0 0
#define GPIO_NUM_1 1
#define GPIO_NUM_2 2
#define GPIO_NUM_3 3
#define GPIO_NUM_12 12
#define BIT(n) (1u << (n))
static int levels[40] = { [0 ... 39] = 1 };   /* high = released on the active-low keys */
static int let_go_after[40];                  /* reads of the pin before its key is let go (0: not scheduled) */
static int let_go_level[40];
static int gpio_get_level(gpio_num_t g)
{
    int level = levels[g];
    if (let_go_after[g] && --let_go_after[g] == 0) levels[g] = let_go_level[g];
    return level;
}
static esp_err_t gpio_config(const gpio_config_t *io) { (void)io; return ESP_OK; }
static esp_err_t gpio_isr_handler_add(gpio_num_t g, void (*h)(void *), void *arg) { (void)g; (void)h; (void)arg; return ESP_OK; }
static esp_err_t gpio_intr_disable(gpio_num_t g) { (void)g; return ESP_OK; }
static esp_err_t gpio_intr_enable(gpio_num_t g) { (void)g; return ESP_OK; }
static int armed[40];                          /* the level each line's last wait woke on */
static esp_err_t gpio_wakeup_enable(gpio_num_t g, int type) { armed[g] = type; return ESP_OK; }
static esp_err_t gpio_wakeup_disable(gpio_num_t g) { (void)g; return ESP_OK; }
static esp_err_t esp_sleep_enable_gpio_wakeup(void) { return ESP_OK; }
static esp_err_t muse_gpio_isr_service(void) { return ESP_OK; }
static void on_button_line(void *arg) { (void)arg; }
typedef void *TaskHandle_t;
static TaskHandle_t s_waiter;
static TaskHandle_t xTaskGetCurrentTaskHandle(void) { return (TaskHandle_t)&s_waiter; }
#define pdMS_TO_TICKS(n) (n)
#define pdTRUE 1
static int delayed = -1, slept = -1;
static void vTaskDelay(int ms) { delayed = ms; }
static uint32_t ulTaskNotifyTake(int clear, int ms) { (void)clear; slept = ms; return 0; }
#define ESP_RETURN_ON_ERROR(x, tag, ...) do { esp_err_t e_ = (x); if (e_ != ESP_OK) return e_; } while (0)
#define TAG "board"
#define ESP_LOGW(...) do {} while (0)
#define ESP_LOGI(...) do {} while (0)

typedef struct {
    gpio_num_t gpio;
    bool active_high;
    bool pressed;
    bool held_at_init;
    uint8_t stable;
    uint32_t up_seq;
} muse_gpio_button_t;
#define DEBOUNCE_SAMPLES 3
#define DEBOUNCE_POLL_MS 10
static uint32_t seq;
static uint32_t muse_link_prompt_seq(void) { return seq++; }
static bool asleep;
static bool muse_state_asleep(void) { return asleep; }
static int press_up_seen;
static void muse_input_press_seen_up(uint32_t s) { (void)s; press_up_seen++; }

static int fails;
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); fails++; } } while (0)
'''

CORE = r'''
int main(void)
{
    /* A: the key held at power-on (active low): no press at boot, no release event on letting go,
     * and a normal press after that works. */
    muse_gpio_button_t a;
    levels[5] = 0;
    CHECK(muse_gpio_button_init(&a, 5) == ESP_OK);
    CHECK(a.pressed && a.held_at_init);
    unsigned ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&a);
    CHECK(ev == 0);
    levels[5] = 1;   /* released */
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&a);
    CHECK(ev == 0);   /* swallowed: no orphan release */
    CHECK(!a.pressed && !a.held_at_init);
    levels[5] = 0;   /* a real press */
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&a);
    CHECK(ev == MUSE_BTN_TALK_PRESS);
    levels[5] = 1;
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&a);
    CHECK(ev == MUSE_BTN_TALK_RELEASE);

    /* B: low at init but released before the first poll: the first legitimate press isn't lost. */
    muse_gpio_button_t b;
    levels[6] = 0;
    CHECK(muse_gpio_button_init(&b, 6) == ESP_OK);
    levels[6] = 1;
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&b);
    CHECK(ev == 0);
    levels[6] = 0;
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&b);
    CHECK(ev == MUSE_BTN_TALK_PRESS);

    /* C: released at init: nothing stale, a press works at once. */
    muse_gpio_button_t c;
    levels[7] = 1;
    CHECK(muse_gpio_button_init(&c, 7) == ESP_OK);
    CHECK(!c.pressed && !c.held_at_init);
    levels[7] = 0;
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&c);
    CHECK(ev == MUSE_BTN_TALK_PRESS);

    /* D: an active-high key held at power-on: same rule. */
    muse_gpio_button_t d;
    levels[8] = 1;
    CHECK(muse_gpio_button_init_high(&d, 8) == ESP_OK);
    CHECK(d.pressed && d.held_at_init);
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&d);
    CHECK(ev == 0);
    levels[8] = 0;   /* released */
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&d);
    CHECK(ev == 0);
    levels[8] = 1;   /* a real press */
    ev = 0;
    for (int i = 0; i < 6; i++) ev |= muse_gpio_button_poll(&d);
    CHECK(ev == MUSE_BTN_TALK_PRESS);

    printf("fails %d\n", fails);
    return fails != 0;
}
'''

# The Waveshare S3-Touch-AMOLED-1.75C's init and poll (PWR on GPIO3, active high, talks; the PMU's
# key shutdown off while it's held).
S175C = r'''
#define CONFIG_MUSE_BOARD_WAVESHARE_S3_175 0
static esp_err_t bsp_i2c_init(void) { return ESP_OK; }
static void *bsp_i2c_get_handle(void) { return NULL; }
static esp_err_t muse_pmu_init(void *bus, bool latch_key) { (void)bus; (void)latch_key; return ESP_OK; }
static bool shutdown_on;
static esp_err_t muse_pmu_set_key_shutdown(bool on) { shutdown_on = on; return ESP_OK; }
static esp_err_t muse_pmu_keep_rails(uint32_t mask, uint32_t on) { (void)mask; (void)on; return ESP_OK; }
static const char *esp_err_to_name(esp_err_t err) { (void)err; return "error"; }
static unsigned muse_input_press_seen_for(unsigned ev) { return ev; }
static muse_gpio_button_t s_boot, s_pwr;
@BOARD@
static unsigned polls(int n) { unsigned ev = 0; for (int i = 0; i < n; i++) ev |= poll_buttons(); return ev; }
int main(void)
{
    /* PWR switched the board on and is let go right after its first read, while the board starts. */
    levels[PWR_GPIO] = 1;
    let_go_after[PWR_GPIO] = 1;
    let_go_level[PWR_GPIO] = 0;
    CHECK(init() == ESP_OK);
    CHECK(levels[PWR_GPIO] == 0);
    CHECK(shutdown_on);
    CHECK(polls(6) == 0);              /* the boot's hold: no press, no release */
    levels[PWR_GPIO] = 1;              /* a real press talks, and PWR can't power off while held */
    CHECK(polls(6) == MUSE_BTN_TALK_PRESS);
    CHECK(!shutdown_on);
    levels[PWR_GPIO] = 0;              /* its release ends the talk and puts the key shutdown back */
    CHECK(polls(6) == MUSE_BTN_TALK_RELEASE);
    CHECK(shutdown_on);
    printf("fails %d\n", fails);
    return fails != 0;
}
'''

# The StopWatch's PM1 interrupt line (GPIO12, open drain, idle high), only ever waited on: the PM1
# keeps an event's latch across an ESP32 reset, so the line can be low until pmic_irq_setup clears it.
STOPWATCH = r'''
@DEFINES@
static muse_gpio_button_t s_talk, s_speaker, s_irq_line;
static bool s_power_pressed, s_power_candidate, s_pmic_irq, s_irq_stuck;
static unsigned s_click_pending;
static esp_err_t pmic_irq_setup(void) { levels[PMIC_IRQ_GPIO] = 1; return ESP_OK; }   /* the latch cleared */
@BOARD@
int main(void)
{
    CHECK(muse_gpio_button_init(&s_talk, GPIO_NUM_2) == ESP_OK);
    CHECK(muse_gpio_button_init(&s_speaker, GPIO_NUM_1) == ESP_OK);
    levels[PMIC_IRQ_GPIO] = 0;         /* a click's event latched before the reset */
    @IRQ_SETUP@
    CHECK(s_pmic_irq);
    CHECK(levels[PMIC_IRQ_GPIO] == 1);
    /* Display paused, nothing down: the wait sleeps the whole timeout, woken by the line falling. */
    wait_buttons(1000);
    CHECK(delayed == -1);
    CHECK(slept == 1000);
    CHECK(armed[PMIC_IRQ_GPIO] == GPIO_INTR_LOW_LEVEL);
    printf("fails %d\n", fails);
    return fails != 0;
}
'''


def functions(source, name):
    """Every definition of NAME in SOURCE (a board may define one per variant)."""
    found = []
    for match in re.finditer(r'^(?:static )?[a-z_]+ \**' + name + r'\([^)]*\)\n\{', source, re.M):
        depth, end = 1, match.end()
        while depth:
            depth += (source[end] == '{') - (source[end] == '}')
            end += 1
        found.append(source[match.start():end] + '\n')
    return found


def defines(source, pattern):
    return '\n'.join(re.findall(r'^#define (?:' + pattern + r')\b.*', source, re.M)) + '\n'


def board_code():
    """muse_board.c's GPIO button code, every function the boards' keys and lines go through."""
    source = (MUSE / 'muse_board.c').read_text()
    names = ('line_init', 'button_init', 'muse_gpio_button_init', 'muse_gpio_button_init_high',
             'muse_gpio_irq_line_init', 'raw_pressed', 'muse_gpio_button_poll', 'muse_gpio_buttons_wait')
    return (defines((MUSE / 'muse_board.h').read_text(), r'MUSE_BTN_\w+') +
            ''.join(f for n in names for f in functions(source, n)))


class GpioButtonBootPress(unittest.TestCase):
    def run_harness(self, code):
        cc = shlex.split(os.environ.get('CC', 'cc'))
        if not shutil.which(cc[0]):
            self.skipTest(f'no C compiler ({cc[0]})')
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            (d / 'harness.c').write_text(PRELUDE + board_code() + code)
            build = subprocess.run([*cc, '-std=gnu11', '-Wall', '-Wno-unused-function', *sanitizer_flags(),
                                    str(d / 'harness.c'), '-o', str(d / 'harness')],
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(d / 'harness')], capture_output=True, text=True)
            self.assertEqual(run.stdout.strip().split('\n')[-1], 'fails 0', run.stdout + run.stderr)
            self.assertEqual(run.returncode, 0, run.stdout)

    def test_a_key_held_at_boot_is_ignored_until_release(self):
        self.run_harness(CORE)

    def test_a_key_let_go_while_the_board_starts_loses_no_later_release(self):
        source = (MUSE / 'boards/board_waveshare_s3_175c.c').read_text()
        poll = next(f for f in functions(source, 'poll_buttons') if 's_pwr' in f)
        self.run_harness(S175C.replace('@BOARD@', defines(source, r'PWR_GPIO') + functions(source, 'init')[0] + poll))

    def test_the_stopwatch_irq_line_low_at_boot_still_lets_the_paused_wait_sleep(self):
        source = (MUSE / 'boards/board_m5stack_stopwatch.c').read_text()
        setup = re.search(r'^\s*(s_pmic_irq = [^;]*;)', source, re.M).group(1)
        self.run_harness(STOPWATCH.replace('@DEFINES@', defines(source, r'PMIC_IRQ_GPIO|REST_\w+|IRQ_SETTLE_MS'))
                         .replace('@BOARD@', functions(source, 'wait_buttons')[0]).replace('@IRQ_SETUP@', setup))


if __name__ == '__main__':
    unittest.main()

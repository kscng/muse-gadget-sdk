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

"""Elecrow CrowPanel Advance 4.3 V1.3: build/tool wiring, internal-RAM
settings for unpaired BLE startup, Elecrow V1.3 RGB/touch timing, and clean
boot/display defaults."""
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

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "components/muse/boards/board_crowpanel_advance_43.c"
OVERLAY = "devices/sdkconfig.muse-crowpanel-advance-43"


def function(source, signature):
    start = source.index(signature)
    pos, depth = source.index("{", start) + 1, 1
    while depth:
        depth += (source[pos] == "{") - (source[pos] == "}")
        pos += 1
    return source[start:pos]


class CrowPanelAdvance43Wiring(unittest.TestCase):
    def test_ci_builds_it(self):
        ci = (ROOT.parent / ".github/workflows/esp32.yml").read_text()
        self.assertIn("board: muse-crowpanel-advance-43\n", ci)
        self.assertIn('"' + ";devices/sdkconfig.muse;" + OVERLAY + '"', ci)

    def test_overlay_memory_and_display_settings(self):
        overlay = (ROOT / OVERLAY).read_text()
        self.assertIn('CONFIG_IDF_TARGET="esp32s3"', overlay)
        self.assertIn("CONFIG_MUSE_BOARD_CROWPANEL_ADVANCE_43=y", overlay)
        self.assertIn("CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL=y", overlay)
        self.assertIn("CONFIG_ESP_WIFI_STATIC_TX_BUFFER_NUM=8", overlay)
        self.assertIn("CONFIG_LCD_RGB_RESTART_IN_VSYNC=y", overlay)
        self.assertIn("CONFIG_ESP32S3_DATA_CACHE_LINE_64B=y", overlay)

    def test_tools_know_it(self):
        board_sh = (ROOT / "tools/muse/board.sh").read_text()
        self.assertRegex(
            board_sh,
            r"\n\s+crowpanel-43\)\s+profile=crowpanel-advance-43;\s+target=esp32s3 ;;",
        )
        ports = (ROOT / "tools/muse/ports.py").read_text()
        self.assertIn('"crowpanel-43": CH340,', ports)
        self.assertRegex(ports, r'COMMANDS = \([^)]*"crowpanel-43"')
        avatar = (ROOT / "tools/muse/avatar.py").read_text()
        self.assertIn('"Elecrow CrowPanel Advance 4.3 V1.3": "crowpanel-43",', avatar)
        self.assertIn('.name = "Elecrow CrowPanel Advance 4.3 V1.3",', BOARD.read_text())


class CrowPanelAdvance43Driver(unittest.TestCase):
    def test_rgb_pclk_sampling_edge(self):
        source = BOARD.read_text()
        self.assertIn(".pclk_active_neg = 1,", source)
        self.assertNotIn(".pclk_idle_high = 1,", source)

    def test_touch_recovery_matches_elecrow_v13_timing(self):
        recover = function(BOARD.read_text(), "static esp_err_t recover_touch(void)")
        self.assertIn("pdMS_TO_TICKS(120)", recover)
        self.assertNotIn("pdMS_TO_TICKS(20)", recover)
        self.assertNotIn('ESP_RETURN_ON_ERROR(stc8_command(250)', recover)

    def test_backlight_off_until_first_frame(self):
        init_fn = function(BOARD.read_text(), "static esp_err_t init(void)")
        self.assertIn("pdMS_TO_TICKS(50)", init_fn)
        self.assertIn("s_backlight = 245;", init_fn)
        self.assertIn("stc8_command(s_backlight)", init_fn)
        self.assertNotIn("stc8_command(0)", init_fn)

    def test_board_flags_and_safe_display_off(self):
        source = BOARD.read_text()
        self.assertIn(".no_ring = true,", source)
        self.assertIn(".safe_display_off = safe_display_off,", source)
        self.assertIn("static volatile uint8_t s_backlight = 245;", source)


# The board's globals, init(), set_brightness() and restore_backlight() against a fake STC8 on a fake I2C bus: each
# command it acknowledges in 0-245 sets the panel's backlight. Each case starts from init (backlight off, 245).
BACKLIGHT_FAKES = r"""
#include <assert.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_TIMEOUT 0x107
static const char *esp_err_to_name(esp_err_t err) { return err == ESP_OK ? "ESP_OK" : "ESP_ERR_TIMEOUT"; }
#define ESP_LOGE(tag, ...) ((void)(tag), fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
#define ESP_LOGW ESP_LOGE
#define ESP_RETURN_ON_ERROR(x, tag, msg) do { esp_err_t err_ = (x); if (err_ != ESP_OK) return err_; } while (0)

enum { GPIO_NUM_0 = 0, GPIO_NUM_1 = 1, GPIO_NUM_15 = 15, GPIO_NUM_16 = 16 };
enum { I2C_NUM_0, I2C_CLK_SRC_DEFAULT, I2C_ADDR_BIT_LEN_7 };
typedef struct { int i2c_port, sda_io_num, scl_io_num, clk_source, glitch_ignore_cnt; } i2c_master_bus_config_t;
typedef struct { int dev_addr_length, device_address, scl_speed_hz; } i2c_device_config_t;
typedef struct { int unused; } *i2c_master_bus_handle_t, *i2c_master_dev_handle_t;
typedef void *esp_lcd_panel_handle_t, *esp_lcd_panel_io_handle_t, *esp_lcd_touch_handle_t, *i2s_chan_handle_t;
typedef struct { bool pressed; } muse_gpio_button_t;
static esp_err_t i2c_new_master_bus(const i2c_master_bus_config_t *c, i2c_master_bus_handle_t *b)
{ (void)c; static char bus; *b = (i2c_master_bus_handle_t)&bus; return ESP_OK; }
static esp_err_t i2c_master_bus_add_device(i2c_master_bus_handle_t b, const i2c_device_config_t *c, i2c_master_dev_handle_t *d)
{ (void)b; assert(c->device_address == 0x30); static char dev; *d = (i2c_master_dev_handle_t)&dev; return ESP_OK; }
static esp_err_t muse_gpio_button_init(muse_gpio_button_t *b, int gpio) { (void)gpio; b->pressed = false; return ESP_OK; }
static int gpio_get_level(int gpio) { (void)gpio; return 1; }

typedef pthread_mutex_t StaticSemaphore_t;
typedef pthread_mutex_t *SemaphoreHandle_t;
#define portMAX_DELAY 0xffffffffu
#define pdTRUE 1
#define pdMS_TO_TICKS(ms) (ms)
static SemaphoreHandle_t xSemaphoreCreateMutexStatic(StaticSemaphore_t *m) { pthread_mutex_init(m, NULL); return m; }
static int xSemaphoreTake(SemaphoreHandle_t m, unsigned t) { (void)t; pthread_mutex_lock(m); return pdTRUE; }
static int xSemaphoreGive(SemaphoreHandle_t m) { pthread_mutex_unlock(m); return pdTRUE; }
static void vTaskDelay(int ticks) { (void)ticks; }

/* The fake STC8: the next fail_next commands time out; an acknowledged 0-245 is the panel's backlight. */
static pthread_mutex_t bus = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t bus_changed = PTHREAD_COND_INITIALIZER;
static int panel = -1, attempts, fail_next;
static bool ui_sent, restore_sending;   /* another thread's command landed since the restore's went out */
static __thread bool restore_thread;   /* this thread is the audio path's restore */
static esp_err_t i2c_master_transmit(i2c_master_dev_handle_t d, const uint8_t *buf, size_t len, int timeout_ms)
{
    (void)d; (void)timeout_ms; assert(len == 1);
    pthread_mutex_lock(&bus);
    ++attempts;
    if (restore_thread) {
        /* The restore's command is on its way: a newer level sent meanwhile lands first (300 ms at most). */
        restore_sending = true;
        ui_sent = false;
        pthread_cond_broadcast(&bus_changed);
        struct timespec until; clock_gettime(CLOCK_REALTIME, &until); until.tv_nsec += 300000000;
        if (until.tv_nsec >= 1000000000) { until.tv_sec++; until.tv_nsec -= 1000000000; }
        while (!ui_sent && pthread_cond_timedwait(&bus_changed, &bus, &until) == 0) {}
    }
    esp_err_t err = fail_next > 0 ? (fail_next--, ESP_ERR_TIMEOUT) : ESP_OK;
    if (err == ESP_OK && buf[0] <= 245) panel = buf[0];
    if (err == ESP_OK && !restore_thread) ui_sent = true;
    pthread_cond_broadcast(&bus_changed);
    pthread_mutex_unlock(&bus);
    return err;
}
"""

BACKLIGHT_MAIN = r"""
static void *restore(void *arg) { (void)arg; restore_thread = true; assert(restore_backlight() == ESP_OK); return NULL; }

int main(int argc, char **argv)
{
    assert(argc == 2);
    assert(init() == ESP_OK && panel == 245);
    if (!strcmp(argv[1], "first_level_survives_a_missed_command")) {
        /* The UI's first level after boot (the panel is off until then): one command lost, the panel still lights. */
        fail_next = 1;
        set_brightness(100);
        assert(panel == 0);
    } else if (!strcmp(argv[1], "an_unanswering_stc8_holds_the_ui_briefly")) {
        fail_next = 1000;
        set_brightness(100);
        assert(attempts <= 1 + 5 && panel == 245);
    } else if (!strcmp(argv[1], "restore_sends_the_level_asked_for")) {
        /* The UI's level never reached the STC8: the audio path's restore sends it, not the old off. */
        fail_next = 1000;
        set_brightness(100);
        fail_next = 0;
        assert(restore_backlight() == ESP_OK && panel == 0);
    } else if (!strcmp(argv[1], "restore_never_overwrites_a_newer_level")) {
        /* The audio path restores the backlight (still off) as the UI's first frame asks for full brightness. */
        pthread_t t;
        assert(pthread_create(&t, NULL, restore, NULL) == 0);
        pthread_mutex_lock(&bus);
        while (!restore_sending) pthread_cond_wait(&bus_changed, &bus);
        pthread_mutex_unlock(&bus);
        set_brightness(100);
        assert(pthread_join(t, NULL) == 0);
        assert(panel == 0);
    } else {
        assert(!"unknown case");
    }
    return 0;
}
"""

BACKLIGHT_CASES = ("first_level_survives_a_missed_command", "an_unanswering_stc8_holds_the_ui_briefly",
                   "restore_sends_the_level_asked_for", "restore_never_overwrites_a_newer_level")


class CrowPanelAdvance43Backlight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shlex.split(os.environ.get("CC", "cc"))
        if not cc or not shutil.which(cc[0]):
            raise unittest.SkipTest("C compiler unavailable")
        source = BOARD.read_text()
        # From the board's TAG (its defines and globals) to recover_touch: init and the backlight's functions.
        top = source[source.index("static const char *TAG"):source.index("static esp_err_t recover_touch(void)")]
        code = BACKLIGHT_FAKES + top + BACKLIGHT_MAIN
        cls.tmp = tempfile.TemporaryDirectory()
        out = Path(cls.tmp.name)
        (out / "backlight.c").write_text(code)
        cls.exe = out / "backlight"
        built = subprocess.run([*cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                                "-Wno-unused-variable", "-g", "-pthread", *sanitizer_flags(), str(out / "backlight.c"),
                                "-o", str(cls.exe)], capture_output=True, text=True)
        if built.returncode:
            raise AssertionError(built.stdout + built.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_case(self):
        for case in BACKLIGHT_CASES:
            with self.subTest(case=case):
                result = subprocess.run([str(self.exe), case], capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

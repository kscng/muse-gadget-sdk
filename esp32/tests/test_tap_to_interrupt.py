# SPDX-License-Identifier: Apache-2.0
"""Run the canvas callbacks against synthetic touch and voice events."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from host_sanitizers import sanitizer_flags  # noqa: E402

UI = Path(__file__).resolve().parents[1] / "components/muse/muse_ui.c"

FAKES = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdlib.h>
#define CONFIG_MUSE_TAP_TO_INTERRUPT 1
#define LV_ABS abs
typedef enum { LV_EVENT_PRESSED, LV_EVENT_PRESSING, LV_EVENT_RELEASED,
               LV_EVENT_PRESS_LOST, LV_EVENT_LONG_PRESSED, LV_EVENT_SCROLL_BEGIN } lv_event_code_t;
typedef lv_event_code_t lv_event_t;
typedef struct { int x, y; } lv_point_t;
static lv_point_t point;
static int panel, *s_indev = &panel, *active = &panel;
static bool s_dark, asleep, ptt, covered, injected;
static struct { bool touch; } board = {true}, *muse_board = &board;
static struct { bool claimed; } s_volume_swipe;
enum { IDLE, MUSE_VOICE_VIEW_SPEAKING };
static int view, interrupts, reactions;
static int muse_voice_call_view(void) { return view; }
static bool muse_voice_ptt_call(void) { return ptt; }
static bool muse_state_asleep(void) { return asleep; }
static bool touch_shareable(void) { return !covered; }
static bool touch_real(void) { return !injected; }
static void muse_state_make_happy(void) { reactions++; }
static void muse_voice_call_barge_in(void) { interrupts++; }
static int *lv_indev_active(void) { return active; }
static lv_event_code_t lv_event_get_code(lv_event_t *e) { return *e; }
static void lv_indev_get_point(int *dev, lv_point_t *p) { assert(dev == &panel); *p = point; }
'''

CASES = r'''
static void touch(lv_event_t e) { on_interrupt_touch(&e); }
static void click(void) { touch(LV_EVENT_RELEASED); on_canvas_clicked(NULL); }
static void tap(void) { touch(LV_EVENT_PRESSED); click(); }

int main(void) {
    tap();
    assert(reactions == 1);
    touch(LV_EVENT_PRESSED);
    view = MUSE_VOICE_VIEW_SPEAKING;
    click();  /* already down when the reply began */
    ptt = true; tap(); ptt = false;
    assert(reactions == 2);
    asleep = true; touch(LV_EVENT_PRESSED); asleep = false; click();
    s_dark = true; tap(); s_dark = false;
    covered = true; tap(); covered = false;
    injected = true; tap(); injected = false;
    active = NULL; tap(); active = &panel;
    s_volume_swipe.claimed = true; tap(); s_volume_swipe.claimed = false;
    touch(LV_EVENT_PRESSED); touch(LV_EVENT_LONG_PRESSED); click();
    touch(LV_EVENT_PRESSED); touch(LV_EVENT_PRESS_LOST); click();
    touch(LV_EVENT_PRESSED); touch(LV_EVENT_SCROLL_BEGIN); click();
    touch(LV_EVENT_PRESSED); point.x = 30; touch(LV_EVENT_PRESSING); point.x = 0; click();
    touch(LV_EVENT_PRESSED); point.y = 30; click();
    touch(LV_EVENT_PRESSED); covered = true; click(); covered = false;
    assert(interrupts == 0);
    touch(LV_EVENT_PRESSED); point.y += 3; touch(LV_EVENT_PRESSING); click();
    tap();  /* session has not processed the first request yet */
    assert(interrupts == 1 && reactions == 2);
    view = IDLE;
    frame_tick_body();
    view = MUSE_VOICE_VIEW_SPEAKING;
    tap();
    assert(interrupts == 2);
}
'''


class TapToInterrupt(unittest.TestCase):
    def test_canvas_gesture_and_reply_boundary(self):
        ui = UI.read_text()
        callbacks = ui[ui.index("#if CONFIG_MUSE_TAP_TO_INTERRUPT\nstatic bool s_interrupt_armed"):
                       ui.index("static const lv_font_t *font_pick(")]
        tick = ui.index("static void frame_tick_body(void)\n{")
        reset = ui[tick:ui.index("#endif", tick)] + "#endif\n}\n"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "tap.c"
            binary = Path(tmp) / "tap"
            source.write_text(FAKES + callbacks + reset + CASES)
            subprocess.run([*shlex.split(os.environ.get("CC", "cc")), "-std=c11",
                            "-Wall", "-Wextra", "-Werror", *sanitizer_flags(),
                            str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

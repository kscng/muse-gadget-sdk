/* Copyright (c) Meta Platforms, Inc. and affiliates.
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at http://www.apache.org/licenses/LICENSE-2.0
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

/* The AI Passport's still Muse: the default avatar draws one frame and keeps it, and the UI draws its canvas once
 * (CONFIG_MUSE_BOARD_AI_PASSPORT, still_avatar_pixel.c). What the panel shows is Muse's frame. With "retry" the
 * renderer gets no RAM for its first frame and draws it on the next: the panel ends up showing Muse all the same. */
#undef NDEBUG
#include <assert.h>
#define CONFIG_MUSE_BOARD_AI_PASSPORT 1
#include "sim_board.h"
#include "sim_platform.h"
#include "sim_services.h"
#include "../../components/muse/muse_ui.c"

static int refuse;   /* the renderer's next mallocs to refuse */

void *still_malloc(size_t size)
{
    if (refuse > 0) {
        refuse--;
        return NULL;
    }
    return malloc(size);
}

#define PANEL_W 240   /* the AI Passport's panel (board_ai_passport.c) */
#define PANEL_H 320
static uint16_t s_panel[PANEL_W * PANEL_H];   /* what the panel shows: every flushed area */
static uint8_t s_draw[PANEL_W * 8 * 2];       /* its one 8-line draw buffer */
static muse_board_t test_board;

static void flush(lv_display_t *disp, const lv_area_t *area, uint8_t *px)
{
    int32_t w = lv_area_get_width(area);
    for (int32_t y = area->y1; y <= area->y2; y++) {
        memcpy(&s_panel[y * PANEL_W + area->x1], px + (size_t)(y - area->y1) * w * 2, (size_t)w * 2);
    }
    lv_display_flush_ready(disp);
}

static lv_display_t *test_display_start(lv_indev_t **touch_input)
{
    lv_display_t *display = lv_display_create(PANEL_W, PANEL_H);
    lv_tick_set_cb(sim_time_tick_ms);
    lv_display_set_color_format(display, LV_COLOR_FORMAT_RGB565);
    lv_display_set_buffers(display, s_draw, NULL, sizeof(s_draw), LV_DISPLAY_RENDER_MODE_PARTIAL);
    lv_display_set_flush_cb(display, flush);
    if (touch_input) {
        *touch_input = NULL;
    }
    return display;
}

int main(int argc, char **argv)
{
    bool retry = argc > 1 && !strcmp(argv[1], "retry");
    sim_time_reset();
    sim_services_reset();
    lv_init();
    muse_state_init();
    test_board = *sim_board_get();
    test_board.width = PANEL_W;
    test_board.height = PANEL_H;
    test_board.round = false;
    test_board.touch = false;
    test_board.touch_talk = false;
    test_board.frame_ms = 40;
    test_board.display_start = test_display_start;
    muse_board = &test_board;
    assert(muse_ui_start() == ESP_OK);
    muse_state_set_asleep(false);
    muse_state_set_mode(MUSE_MODE_IDLE);
    muse_state_set_caption("%s", "");

    refuse = retry ? 1 : 0;
    for (int frame = 0; frame < 5; frame++) {
        sim_time_advance_us(test_board.frame_ms * 1000);
        frame_tick(NULL);
        lv_refr_now(NULL);
    }
    assert(refuse == 0);   /* the first frame asked for its RAM */

    /* Where the canvas is, the panel shows what the screen holds now (a fresh render of it), and that is Muse:
     * not one colour. */
    lv_area_t at;
    lv_obj_get_coords(s_canvas, &at);
    assert(at.x1 >= 0 && at.y1 >= 0 && at.x2 < PANEL_W && at.y2 < PANEL_H);
    lv_draw_buf_t *screen = lv_snapshot_take(lv_screen_active(), LV_COLOR_FORMAT_RGB565);
    assert(screen && screen->header.w == PANEL_W && screen->header.h == PANEL_H);
    long pixels = 0, stale = 0, colours = 0;
    uint16_t first = s_panel[at.y1 * PANEL_W + at.x1];
    for (int32_t y = at.y1; y <= at.y2; y++) {
        const uint16_t *now = (const uint16_t *)(screen->data + (size_t)y * screen->header.stride);
        for (int32_t x = at.x1; x <= at.x2; x++) {
            pixels++;
            stale += s_panel[y * PANEL_W + x] != now[x];
            colours += s_panel[y * PANEL_W + x] != first;
        }
    }
    lv_draw_buf_destroy(screen);
    printf("still avatar (%s): %ld of the canvas's %ld pixels stale on the panel, %ld not its corner's colour\n",
           retry ? "first frame retried" : "first frame", stale, pixels, colours);
    fflush(stdout);
    assert(stale == 0);
    assert(colours > 0);
    lv_deinit();
}

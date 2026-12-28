/*
 * Copyright (c) Meta Platforms, Inc. and affiliates.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

/* Settings > Display > Sleep now in a Wi-Fi call: the production Settings page, muse_state and the UI's dark cover,
 * through real LVGL pointer dispatch. The button calls muse_state_set_asleep(true), or muse_state_sleep_unless_usb()
 * on a board USB keeps lit, straight; muse_state refuses either while its veto says a mic is live. The simulator runs
 * no input task, so the veto here stands in for muse_input_start()'s (tests/test_muse_ptt_ui.py runs that one in a
 * real call): a Wi-Fi call up or a capture running. */
#undef NDEBUG
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "sim_board.h"
#include "sim_platform.h"
#include "sim_services.h"
#include "../../components/muse/muse_ui.c"

static lv_point_t finger;
static bool down;
static muse_board_t test_board;

static bool mic_live(void)
{
    return muse_voice_in_call() || muse_mic_ring_on();
}

static void read_touch(lv_indev_t *indev, lv_indev_data_t *data)
{
    (void)indev;
    data->point = finger;
    data->state = down ? LV_INDEV_STATE_PRESSED : LV_INDEV_STATE_RELEASED;
}

static void frame(void)
{
    sim_time_advance_us(40000);
    frame_tick(NULL);
    lv_obj_update_layout(lv_layer_top());
    lv_obj_update_layout(lv_screen_active());
}

static void touch(int x, int y, bool pressed)
{
    finger = (lv_point_t){x, y};
    down = pressed;
    sim_time_advance_us(20000);
    lv_indev_read(s_indev);
    lv_obj_update_layout(lv_layer_top());
}

static lv_obj_t *find(lv_obj_t *obj, const char *text)
{
    if (lv_obj_check_type(obj, &lv_label_class) && strstr(lv_label_get_text(obj), text)) return obj;
    for (uint32_t i = 0; i < lv_obj_get_child_count(obj); ++i) {
        lv_obj_t *result = find(lv_obj_get_child(obj, i), text);
        if (result) return result;
    }
    return NULL;
}

static void tap(lv_obj_t *obj)
{
    lv_obj_scroll_to_view_recursive(obj, LV_ANIM_OFF);
    lv_obj_update_layout(lv_screen_active());
    lv_area_t area;
    lv_obj_get_coords(obj, &area);
    int x = (area.x1 + area.x2) / 2, y = (area.y1 + area.y2) / 2;
    assert(x >= 0 && x < s_w && y >= 0 && y < s_h);
    touch(x, y, true);
    touch(x, y, false);
    frame();
}

static bool dark(void)
{
    return muse_state_asleep() || s_dark || !lv_obj_has_flag(s_cover, LV_OBJ_FLAG_HIDDEN);
}

/* Opens Settings > Display and taps Sleep now. */
static void sleep_now(void)
{
    lv_tileview_set_tile(s_tv, s_settings, LV_ANIM_OFF);
    muse_settings_ui_open("display");
    frame();
    assert(!strcmp(muse_settings_ui_page_name(), "sleep"));   /* Display's page */
    lv_obj_t *label = find(s_settings, "Sleep now");
    assert(label);
    tap(lv_obj_get_parent(label));
    frame();
}

static void wake(void)
{
    muse_state_set_asleep(false);
    frame();
    assert(!dark());
}

int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    sim_time_reset();
    sim_services_reset();
    lv_init();
    muse_state_init();
    test_board = *sim_board_get();
    muse_board = &test_board;
    assert(muse_ui_start() == ESP_OK);
    muse_state_set_mode(MUSE_MODE_IDLE);
    muse_state_set_asleep(false);
    lv_indev_set_read_cb(s_indev, read_touch);
    frame();
    assert(s_tv && s_settings);
    muse_state_set_sleep_veto(mic_live);

    for (int usb_board = 0; usb_board < 2; usb_board++) {
        /* A battery board's Sleep now (muse_state_set_asleep), then one whose screen USB keeps on, on battery now
         * (muse_state_sleep_unless_usb). */
        test_board.screen_on_external_power = usb_board;

        /* In a Wi-Fi call: the screen, with the ring on it, stays lit. */
        sim_services_set_call(true);
        frame();
        sleep_now();
        if (dark()) fprintf(stderr, "Sleep now in a call (usb board %d): asleep %d, dark %d\n", usb_board,
                            muse_state_asleep(), s_dark);
        assert(!dark());
        for (int i = 0; i < 10; i++) frame();
        assert(!dark());

        /* Nor during a capture (a voice note's hold, a client's start_mic). */
        sim_services_set_call(false);
        muse_mic_ring_set(true);
        sleep_now();
        assert(!dark());
        muse_mic_ring_set(false);

        /* With no mic live, Sleep now sleeps as before, and the screen wakes as before. */
        sleep_now();
        if (!dark()) fprintf(stderr, "Sleep now out of a call (usb board %d): still lit\n", usb_board);
        assert(muse_state_asleep() && s_dark && !lv_obj_has_flag(s_cover, LV_OBJ_FLAG_HIDDEN));
        wake();
    }
    printf("sleep now: ok\n");
    return 0;
}

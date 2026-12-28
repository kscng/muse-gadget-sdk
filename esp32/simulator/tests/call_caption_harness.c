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

/* A live call's captions with the production UI (built with live calls,
 * CONFIG_MUSE_REALTIME_VOICE): the page the UI asks the call's reply to come
 * in, and what the caption label under Muse shows of a page once Muse stops
 * speaking. Arguments: width height round (default: the simulator's board). */
#undef NDEBUG
#include <assert.h>
#include "sim_board.h"
#include "sim_platform.h"
#include "sim_services.h"
#include "../../components/muse/muse_ui.c"

static muse_board_t test_board;

static lv_display_t *test_display_start(lv_indev_t **touch_input)
{
    lv_display_t *display = sim_board_get()->display_start(touch_input);
    lv_display_set_resolution(display, test_board.width, test_board.height);
    return display;
}

/* Muse says `page`, then stops speaking: the call's caption under Muse. */
static const char *page_after_reply(const char *page, float now)
{
    muse_state_set_caption("%s", page);
    update_status(MUSE_MODE_SPEAKING, now);
    update_status(MUSE_MODE_LISTENING, now + 1.0f);
    lv_obj_update_layout(lv_screen_active());
    assert(s_answer < 0 && !lv_obj_has_flag(s_caption_lbl, LV_OBJ_FLAG_HIDDEN));
    return lv_label_get_text(s_caption_lbl);
}

/* The caption label shows `shown` whole: no line cut off, no dots. */
static void assert_fits(const char *shown)
{
    lv_point_t size;
    lv_text_get_size(&size, shown, lv_obj_get_style_text_font(s_caption_lbl, 0), 0,
                     lv_obj_get_style_text_line_space(s_caption_lbl, 0), lv_obj_get_content_width(s_caption_lbl),
                     LV_TEXT_FLAG_NONE);
    assert(size.y <= lv_obj_get_content_height(s_caption_lbl));
}

/* What shows is the end of `page`, whole, and not all of it. */
static void assert_shows_end_of(const char *shown, const char *page)
{
    size_t n = strlen(shown), m = strlen(page);
    assert(n > 0 && n < m && !strcmp(page + m - n, shown));
    assert_fits(shown);
}

/* A screen with a reply box takes long pages: the caption under Muse, once
 * Muse stops speaking, shows a page's last words, not its first. */
static void full_size(void)
{
    assert(s_reply_lbl && !s_home);
    sim_services_set_call(true);
    static const char page[] = "Sure. The museum opens at ten tomorrow, and you can take the riverside path, stop for "
                               "coffee along the way and be at the garden by noon.";
    assert_shows_end_of(page_after_reply(page, 1.0f), page);
    /* A run with no spaces (CJK, say) gives way a character at a time. */
    char run[MUSE_VOICE_CALL_PAGE_MAX + 1];
    for (size_t i = 0; i < MUSE_VOICE_CALL_PAGE_MAX; i++) {
        run[i] = (char)('a' + i % 26);
    }
    run[MUSE_VOICE_CALL_PAGE_MAX] = '\0';
    assert_shows_end_of(page_after_reply(run, 3.0f), run);
    /* Outside a call a caption is the firmware's own, whole: it keeps its start. */
    sim_services_set_call(false);
    assert(!strncmp(page_after_reply(page, 5.0f), "Sure. The museum", 16));
    assert(sim_services_call_page() == MUSE_VOICE_CALL_PAGE_MAX);
}

/* A small screen's band shows a caption whole, so a call's pages fit it. */
static void small_screen(void)
{
    assert(s_small && !s_reply_lbl);
    assert(sim_services_call_page() == MUSE_VOICE_CALL_PAGE);
    sim_services_set_call(true);
    static const char page[] = "Sure. The museum opens at 10 am.";
    assert(strlen(page) == MUSE_VOICE_CALL_PAGE);
    muse_state_set_caption("%s", page);
    update_status(MUSE_MODE_SPEAKING, 1.0f);
    lv_obj_update_layout(lv_screen_active());
    assert(!strcmp(lv_label_get_text(s_caption_lbl), page));
    assert_fits(page);
    assert(!strcmp(page_after_reply(page, 2.0f), page));
    assert_fits(page);
}

int main(int argc, char **argv)
{
    sim_time_reset();
    sim_services_reset();
    lv_init();
    muse_state_init();
    test_board = *sim_board_get();
    if (argc == 4) {
        test_board.width = atoi(argv[1]);
        test_board.height = atoi(argv[2]);
        test_board.round = atoi(argv[3]) != 0;
    }
    /* Without touch, a board draws the face with its caption label, not the v1.0 home. */
    test_board.touch = false;
    test_board.touch_talk = false;
    test_board.display_start = test_display_start;
    muse_board = &test_board;
    assert(muse_ui_start() == ESP_OK);
    if (s_small) {
        small_screen();
    } else {
        full_size();
    }
    lv_deinit();
    return 0;
}

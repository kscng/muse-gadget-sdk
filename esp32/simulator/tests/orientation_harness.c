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

/*
 * Display > Orientation (CONFIG_MUSE_SCREEN_ROTATION) on the Waveshare S3 1.75C (MUSE_SIM_BOARD=w175: 466 round, the
 * talk key above the power key on the right): the production UI turned at its frame tick (orient_screen) as the
 * motion sensor's stable edge (Auto) or a fixed angle asks.
 *
 * TEST_CLASSIC_FACE builds it as the Wi-Fi image draws it, without the v1.0 home: at every turn, made on the face
 * by a tilt or in Settings by a fixed angle, each button hint sits beside its key, the speaker's swollen circle and
 * fingertip margin keep RIM_CLEAR px from both hints inside the ring, the read pages at every Text size keep clear
 * of the speaker, and the heard band hides exactly the hints it meets. Both builds: no turn while anything holds
 * the picture still (a call, a reply, a card or prompt asking for a tap or a code, Wi-Fi setup from a phone), and
 * the turn once it lets go.
 */
#undef NDEBUG
#include <assert.h>
#include <stdlib.h>
#ifdef TEST_CLASSIC_FACE
/* The host builds the BLE home; the Wi-Fi image draws the face, with Wi-Fi setup from a phone (the S3-18's). */
#include "muse_home_ui.h"
#undef MUSE_HOME_UI
#define MUSE_HOME_UI 0
#define CONFIG_MUSE_WIFI_PORTAL 1
#else
/* The Muse Gadget image's: BLE gadget audio, its update prompt (the fakes below, as confirm_disc_harness.c's). */
#define CONFIG_MUSE_GADGET_BLE_AUDIO 1
#endif
#include "sim_board.h"
#include "sim_platform.h"
#include "sim_services.h"
#include "../../components/muse/muse_ui.c"

/* The motion sensor's stable edge and the display's turn (muse_motion.c), and the saved settings (muse_settings.c). */
static int s_edge = -1, s_mode = MUSE_ROTATE_AUTO, s_upright;
static unsigned s_turn;
static bool s_lift, s_quiet;
int muse_motion_edge(void) { return s_edge; }
unsigned muse_display_turn(void) { return s_turn; }
void muse_display_set_turn(unsigned turn) { s_turn = turn; }
int muse_settings_orientation(void) { return s_mode; }
void muse_settings_set_orientation(int mode) { s_mode = mode; }
int muse_settings_upright(void) { return s_upright; }
void muse_settings_set_upright(int edge) { s_upright = edge; }
bool muse_settings_lift_wake(void) { return s_lift; }
bool muse_settings_face_down_quiet(void) { return s_quiet; }
void muse_settings_set_lift_wake(bool on) { s_lift = on; }
void muse_settings_set_face_down_quiet(bool on) { s_quiet = on; }
#if CONFIG_MUSE_GADGET_BLE_AUDIO
/* An update over Bluetooth: mg_ble.c's state for its card (MG_BLE_UPDATE_UI_ASK while it asks), and
 * muse_local_press.c's prompt for the confirm press, which asks before the card is drawn. */
static uint8_t s_upd;
static bool s_update_asks;
uint8_t mg_ble_update_ui(uint8_t *pct)
{
    if (pct) *pct = 0;
    return s_upd;
}
void mg_ble_update_ui_clear(void) { s_upd = 0; }
const char *mg_ble_update_stop_text(void) { return "Nothing was installed"; }
void mg_ble_update_ui_shown(uint8_t state) { (void)state; }
bool mg_ble_ptt_ready(void) { return false; }
bool muse_local_press_prompting(void) { return s_update_asks; }
uint32_t muse_local_press_prompt_gen(void) { return 1; }
void muse_local_press_shown(uint32_t gen, uint32_t seq)
{
    (void)gen;
    (void)seq;
}
bool muse_local_press_note(const char *what, uint32_t up_seq)
{
    (void)what;
    (void)up_seq;
    return false;
}
void muse_local_press_cancel(const char *what, uint32_t up_seq)
{
    (void)what;
    (void)up_seq;
}
#endif
/* Wi-Fi setup from a phone (wifi_portal.c). */
#if CONFIG_MUSE_WIFI_PORTAL
static bool s_portal;
bool muse_portal_active(void) { return s_portal; }
uint32_t muse_link_showing_add(void) { return 1; }   /* the Settings prompt's showing (none asks here) */
#endif

/* Frames of the UI's own tick, with the simulator's clock. */
static void run_frames(int n)
{
    for (int i = 0; i < n; i++) {
        sim_time_advance_us(40000);
        lv_timer_handler();
    }
    lv_obj_update_layout(lv_screen_active());
}

#ifdef TEST_CLASSIC_FACE
static float s_now = 1.0f;

static lv_area_t coords(lv_obj_t *o)
{
    lv_area_t a;
    lv_obj_get_coords(o, &a);
    return a;
}

/* At least `gap` px between a and b. */
static bool apart(lv_area_t a, lv_area_t b, int gap)
{
    return a.x2 + gap < b.x1 || b.x2 + gap < a.x1 || a.y2 + gap < b.y1 || b.y2 + gap < a.y1;
}

static bool shown(lv_obj_t *o)
{
    return !lv_obj_has_flag(o, LV_OBJ_FLAG_HIDDEN);
}

static void say(const char *what, lv_area_t a)
{
    fprintf(stderr, " %s (%d,%d)-(%d,%d)", what, (int)a.x1, (int)a.y1, (int)a.x2, (int)a.y2);
}

/* A label's text as drawn: from its capitals' top to its last line's bottom, as wide as its widest line. */
static lv_area_t text_box(lv_obj_t *l)
{
    lv_area_t c;
    lv_obj_get_content_coords(l, &c);
    const lv_font_t *f = lv_obj_get_style_text_font(l, 0);
    lv_point_t size;
    lv_text_get_size(&size, lv_label_get_text(l), f, lv_obj_get_style_text_letter_space(l, 0),
                     lv_obj_get_style_text_line_space(l, 0), lv_area_get_width(&c), LV_TEXT_FLAG_NONE);
    lv_font_glyph_dsc_t g;
    int cap = lv_font_get_glyph_dsc(f, &g, 'H', 0) ? f->line_height - f->base_line - (g.ofs_y + g.box_h) : 0;
    int w = size.x < lv_area_get_width(&c) ? size.x : lv_area_get_width(&c);
    lv_text_align_t align = lv_obj_get_style_text_align(l, 0);
    lv_area_t t = c;
    t.x1 = align == LV_TEXT_ALIGN_CENTER ? c.x1 + (lv_area_get_width(&c) - w) / 2
           : align == LV_TEXT_ALIGN_RIGHT ? c.x2 + 1 - w : c.x1;
    t.x2 = t.x1 + w - 1;
    t.y1 = c.y1 + cap;
    t.y2 = c.y1 + size.y - 1;
    return t;
}

/* Every label showing under o, but the hints, whose text comes within RIM_CLEAR of a hint; how many. */
static int labels_on_hints(lv_obj_t *o, lv_obj_t *const hints[2], unsigned q)
{
    int n = 0;
    for (uint32_t i = 0; i < lv_obj_get_child_count(o); i++) {
        lv_obj_t *c = lv_obj_get_child(o, (int32_t)i);
        if (c == hints[0] || c == hints[1] || !lv_obj_is_visible(c)) {
            continue;
        }
        if (lv_obj_check_type(c, &lv_label_class) && lv_label_get_text(c)[0]) {
            lv_area_t t = text_box(c);
            for (int k = 0; k < 2; k++) {
                if (!apart(t, coords(hints[k]), RIM_CLEAR)) {
                    fprintf(stderr, "turn %u: \"%s\" meets hint %d:", q, lv_label_get_text(c), k);
                    say("text", t);
                    say("hint", coords(hints[k]));
                    fprintf(stderr, "\n");
                    n++;
                }
            }
        }
        n += labels_on_hints(c, hints, q);
    }
    return n;
}

/* The speaker's box grown by `by` px each way: by SPEAKER_TOUCH_PX, where a touch presses it (build_speaker). */
static lv_area_t speaker_box(int by)
{
    lv_area_t a = coords(s_speaker);
    return (lv_area_t){ a.x1 - by, a.y1 - by, a.x2 + by, a.y2 + by };
}

/* How far the speaker's circle, swollen as when it's held, keeps from box b (negative: inside it). */
static float speaker_gap(lv_area_t b)
{
    lv_area_t a = coords(s_speaker);
    float cx = (a.x1 + a.x2 + 1) / 2.0f, cy = (a.y1 + a.y2 + 1) / 2.0f;
    float nx = cx < b.x1 ? b.x1 : cx > b.x2 + 1 ? b.x2 + 1 : cx, ny = cy < b.y1 ? b.y1 : cy > b.y2 + 1 ? b.y2 + 1 : cy;
    return sqrtf((nx - cx) * (nx - cx) + (ny - cy) * (ny - cy)) - (SPEAKER_PX + SPEAKER_GROW_PX) / 2.0f;
}

static void show_reply(bool heard)
{
    sim_services_set_speaker(heard);
    muse_state_set_caption("%s", "The museum opens at ten tomorrow. You can take the riverside path and stop for "
                                 "coffee along the way, then catch the ferry back before it gets dark.");
    update_status(MUSE_MODE_SPEAKING, s_now += 1.0f);
    lv_obj_update_layout(lv_screen_active());
    assert(s_answer == (heard ? ANSWER_HEARD : ANSWER_READ));
}

static void end_reply(void)
{
    update_status(MUSE_MODE_IDLE, s_now += 1.0f);
    sim_services_set_speaker(true);
    run_frames(2);
    assert(s_answer < 0);
}

/* The face at turn q (how: what turned it). */
static void check_face(unsigned q, const char *how)
{
    if (s_turn != q) {
        fprintf(stderr, "turn %u (%s): at %u (dark %d asleep %d answer %d mode %d)\n", q, how, s_turn, s_dark,
                muse_state_asleep(), s_answer, (int)muse_state_mode(NULL));
        abort();
    }
    assert(s_mic_icon && s_aux_icon && s_speaker);
    assert(shown(s_speaker));
    lv_obj_t *const hints[2] = { s_mic_icon, s_aux_icon };
    static muse_xy_t upright[2];   /* each hint's centre upright, from the screen's: beside its key */
    lv_area_t box[2];
    const lv_area_t reach = speaker_box(SPEAKER_TOUCH_PX), disc = speaker_box(0);
    for (int i = 0; i < 2; i++) {
        box[i] = coords(hints[i]);
        assert(shown(hints[i]));
        int cx = (box[i].x1 + box[i].x2 + 1) / 2 - s_w / 2, cy = (box[i].y1 + box[i].y2 + 1) / 2 - s_h / 2;
        if (q == 0) {
            upright[i] = (muse_xy_t){ cx, cy };
        }
        /* Still beside its key: where the key is on the glass, turned back into the picture. */
        muse_xy_t want = muse_inverse_vector(upright[i].x, upright[i].y, q);
        assert(abs(cx - want.x) <= 1 && abs(cy - want.y) <= 1);
        /* The speaker drawn RIM_CLEAR px from it, and a touch on it never the speaker's. */
        if (speaker_gap(box[i]) < RIM_CLEAR || !apart(reach, box[i], 0)) {
            fprintf(stderr, "turn %u (%s): the speaker %.1f px from hint %d:", q, how, speaker_gap(box[i]), i);
            say("speaker's touch", reach);
            say("hint", box[i]);
            fprintf(stderr, "\n");
            abort();
        }
    }
    /* No label's text on a hint. */
    if (labels_on_hints(lv_screen_active(), hints, q) + labels_on_hints(lv_layer_top(), hints, q)) {
        fprintf(stderr, "turn %u (%s): text on a hint\n", q, how);
        abort();
    }
    /* The swollen circle inside the ring, or the screen. */
    int dx = (disc.x1 + disc.x2 + 1) / 2 - s_w / 2, dy = (disc.y1 + disc.y2 + 1) / 2 - s_h / 2;
    int r = (SPEAKER_PX + SPEAKER_GROW_PX) / 2;
    assert(muse_board->round ? sqrtf((float)(dx * dx + dy * dy)) + r <= s_ring_in
                             : abs(dx) + r <= s_w / 2 && abs(dy) + r <= s_h / 2);

    /* Read pages at every Text size: none under the speaker. */
    const int size_was = muse_settings_text_size();
    for (int size = MUSE_TEXT_XSMALL; size <= MUSE_TEXT_XLARGE; size++) {
        muse_settings_set_text_size(size);
        show_reply(false);
        assert(s_read_size == size);
        lv_area_t page = coords(s_reply_lbl);
        if (speaker_gap(page) < RIM_CLEAR) {
            fprintf(stderr, "turn %u (%s): text size %d's read page %.1f px from the speaker:", q, how, size,
                    speaker_gap(page));
            say("page", page);
            say("speaker", disc);
            fprintf(stderr, "\n");
            abort();
        }
        end_reply();
    }
    muse_settings_set_text_size(size_was);
    show_reply(false);
    lv_area_t page = coords(s_reply_lbl);
    for (int i = 0; i < 2; i++) {
        assert(!shown(hints[i]) == !apart(reply_area(&s_answers[ANSWER_READ]), box[i], 0));
        assert(!shown(hints[i]) || apart(page, box[i], 0));
    }
    end_reply();

    /* The heard band: while it's up, the hints it meets hidden and only those. */
    show_reply(true);
    lv_area_t band = reply_area(&s_answers[ANSWER_HEARD]), text = coords(s_reply_lbl);
    for (int i = 0; i < 2; i++) {
        bool under = !apart(band, box[i], 0);
        if (shown(hints[i]) == under || (shown(hints[i]) && !apart(text, box[i], 0))) {
            fprintf(stderr, "turn %u (%s): hint %d %s under the heard band:", q, how, i,
                    shown(hints[i]) ? "shown" : "hidden");
            say("band", band);
            say("hint", box[i]);
            fprintf(stderr, "\n");
            abort();
        }
    }
    end_reply();
    for (int i = 0; i < 2; i++) {
        assert(shown(hints[i]));
    }
    printf("turn %u (%s): speaker at (%d,%d), hints at (%d,%d) and (%d,%d)\n", q, how, dx, dy,
           (box[0].x1 + box[0].x2 + 1) / 2 - s_w / 2, (box[0].y1 + box[0].y2 + 1) / 2 - s_h / 2,
           (box[1].x1 + box[1].x2 + 1) / 2 - s_w / 2, (box[1].y1 + box[1].y2 + 1) / 2 - s_h / 2);
}
#endif

/* While on() holds, a tilt to the opposite edge turns nothing; once off() lets go, it turns. */
static void held_by(const char *what, void (*on)(void), void (*off)(void))
{
    const unsigned was = s_turn, next = (was + 2) % 4;
    on();
    run_frames(3);
    s_mode = MUSE_ROTATE_AUTO;
    s_edge = (int)next;
    run_frames(15);
    if (s_turn != was) {
        fprintf(stderr, "turned from %u to %u under %s\n", was, s_turn, what);
        abort();
    }
    off();
    run_frames(60);
    if (s_turn != next) {
        fprintf(stderr, "still at %u, not %u, after %s\n", s_turn, next, what);
        abort();
    }
    printf("held by %s, then turned to %u\n", what, next);
}

static void voice_call_on(void) { sim_services_set_call(true); }
static void voice_call_off(void) { sim_services_set_call(false); }
static void live_call_on(void)
{
    sim_stubs_set_call_available(true);
    muse_call_start_from("test");
    assert(muse_call_active());
}
static void live_call_off(void)
{
    muse_call_end();
    assert(!muse_call_active());
}
static void confirm_on(void) { sim_services_set_link_state(MUSE_LINK_CONFIRM); }
static void confirm_off(void) { sim_services_set_link_state(MUSE_LINK_ONLINE); }
static void passkey_on(void)
{
    sim_services_set_ble(MUSE_BLE_CONNECTED, "MuseGadget-W175-43A0E4", 123456);
    run_frames(30);   /* the chrome's next pass (update_chrome) */
    assert(muse_ui_card_shown());
}
static void passkey_off(void) { sim_services_set_ble(MUSE_BLE_CONNECTED, "MuseGadget-W175-43A0E4", 0); }
static void reply_on(void)
{
    muse_state_set_caption("%s", "The museum opens at ten tomorrow.");
    muse_state_set_mode(MUSE_MODE_SPEAKING);
}
static void reply_off(void) { muse_state_set_mode(MUSE_MODE_IDLE); }
#if CONFIG_MUSE_GADGET_BLE_AUDIO
static void update_asks_on(void) { s_update_asks = true; }
static void update_card_on(void)
{
    s_update_asks = true;
    s_upd = MG_BLE_UPDATE_UI_ASK;
    run_frames(30);   /* the chrome's next pass (update_chrome) */
    assert(muse_ui_card_shown());
}
static void update_off(void)
{
    s_update_asks = false;
    s_upd = 0;
}
#endif
#if MUSE_HOME_UI
static void keypad_on(void)
{
    muse_passcode_ui_flow(MUSE_PASS_FLOW_SETUP, NULL);
    assert(muse_passcode_ui_covering());
}
static void keypad_off(void)
{
    muse_passcode_ui_screen_off();
    assert(!muse_passcode_ui_covering());
}
#endif
#if CONFIG_MUSE_WIFI_PORTAL
static void portal_on(void) { s_portal = true; }
static void portal_off(void) { s_portal = false; }
#endif

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);   /* what passed, before an abort */
    /* argv[1] "s3-18": the Waveshare S3-18 (368 x 448, both keys on the right edge; upright and upside down only),
     * as board_waveshare_s3_18.c has it, on the simulator's panel of that size. */
    const bool s3_18 = argc > 1 && !strcmp(argv[1], "s3-18");
    setenv("MUSE_SIM_BOARD", s3_18 ? "c6" : "w175", 1);
    sim_time_reset();
    sim_services_reset();
    lv_init();
    muse_state_init();
    static muse_board_t board;
    board = *sim_board_get();
    if (s3_18) {
        assert(board.width == 368 && board.height == 448 && !board.round);
        board.corner_px = 0;
        board.talk_button = "boot";
        board.aux_button = "pwr";
        board.talk_hint = (muse_button_hint_t){ LV_ALIGN_RIGHT_MID, -10, -124 };
        board.aux_hint = (muse_button_hint_t){ LV_ALIGN_RIGHT_MID, -10, 126 };
    } else {
        assert(board.round && board.aux_hint.align == LV_ALIGN_CENTER);
    }
    muse_board = &board;
    assert(muse_ui_start() == ESP_OK);
    muse_state_set_mode(MUSE_MODE_IDLE);
    sim_services_set_paired(true);
    sim_services_set_link_state(MUSE_LINK_ONLINE);
    sim_services_set_ble(MUSE_BLE_CONNECTED, "MuseGadget-W175-43A0E4", 0);
    run_frames(30);
    assert(s_turn == 0);

#ifdef TEST_CLASSIC_FACE
    assert(!s_home);
    const unsigned step = muse_board->round ? 1 : 2;   /* a rectangle turns only upside down */
    /* Tilted on the face (Auto, upright edge 0). */
    for (unsigned q = 0; q < 4; q += step) {
        s_edge = (int)q;
        run_frames(15);
        check_face(q, "tilted");
    }
    /* Turned in Settings > Display by a fixed angle, then back on the face. */
    for (unsigned q = 0; q < 4; q += step) {
        lv_tileview_set_tile(s_tv, s_settings, LV_ANIM_OFF);
        run_frames(3);
        s_mode = (int)q;
        run_frames(15);
        assert(s_turn == q);
        lv_tileview_set_tile(s_tv, s_face, LV_ANIM_OFF);
        run_frames(3);
        check_face(q, "in Settings");
    }
    s_mode = MUSE_ROTATE_AUTO;
    s_edge = 0;
    run_frames(15);
    assert(s_turn == 0);
#else
    assert(s_home && !s3_18);
#endif

    held_by("a reply", reply_on, reply_off);
    held_by("a Wi-Fi voice call", voice_call_on, voice_call_off);
    if (!s3_18) {
        held_by("a Live call", live_call_on, live_call_off);   /* the 1.75C's Muse Gadget image's */
    }
    held_by("the pairing confirm", confirm_on, confirm_off);
    held_by("a pairing code's card", passkey_on, passkey_off);
#if CONFIG_MUSE_GADGET_BLE_AUDIO
    held_by("an update asking for its press", update_asks_on, update_off);
    held_by("the update's card", update_card_on, update_off);
#endif
#if MUSE_HOME_UI
    held_by("the passcode keypad", keypad_on, keypad_off);
#endif
#if CONFIG_MUSE_WIFI_PORTAL
    held_by("Wi-Fi setup from a phone", portal_on, portal_off);
#endif
    lv_deinit();
    return 0;
}

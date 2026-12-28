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

/* CJK beside the screen language's letters, with the production UI in a Brazilian Portuguese or Vietnamese build
 * with the CJK caption font (CMakeLists.txt builds this with each, each with one of the CJK fonts, and Portuguese
 * once more on the ESP-Mosaico with its 24 px Korean, CONFIG_MUSE_CJK_FONT_24): a reply page at every Text size and
 * the home's state line draw every CJK character the CJK font has from that font, never as a box; a reply page at a
 * Montserrat size still draws the language's letters from its own font at that size, and a state line without CJK
 * keeps the panel's type. A reply page's lines never overlap, as LVGL draws them, the CJK font's taller letters
 * included. */
#undef NDEBUG
#include <assert.h>
#include "sim_board.h"
#include "sim_platform.h"
#include "sim_services.h"
#include "../../components/muse/muse_ui.c"
#include "muse_type.h"
#include "src/draw/lv_draw_label_private.h"   /* a drawn letter's box, and its line's */

#if CONFIG_MUSE_UI_LANG_PT_BR
#define LANGUAGE "Portuguese"
#define LETTERS "não, ação"
#else
#define LANGUAGE "Vietnamese"
#define LETTERS "Việt Nam"
#endif
#if CONFIG_MUSE_CJK_FONT_24
#define FONT_NOTE " (the ESP-Mosaico's 24 px Korean)"
#else
#define FONT_NOTE ""
#endif
#define CJK_TEXT "안녕하세요 你好 こんにちは"
/* A two-line reply page: Hangul, Han and kana beside the language's letters, accents and descenders. */
#if CONFIG_MUSE_UI_LANG_PT_BR
#define PAGE_LINES "안녕하세요 你好 não, ação\nこんにちは 中文 Ação, pão"
#else
#define PAGE_LINES "안녕하세요 你好 Việt Nam\nこんにちは 中文 Người Việt"
#endif

static int failures;

static uint32_t next_cp(const char **s)
{
    const unsigned char *p = (const unsigned char *)*s;
    uint32_t c = p[0];
    int n = c < 0x80 ? 1 : c < 0xE0 ? 2 : c < 0xF0 ? 3 : 4;
    if (n > 1) {
        c &= 0xFF >> (n + 1);
        for (int i = 1; i < n && p[i]; i++) {
            c = (c << 6) | (p[i] & 0x3F);
        }
    }
    *s += n;
    return c;
}

/* The font in `font`'s chain that draws c (NULL: none, a box). */
static const lv_font_t *drawn_by(const lv_font_t *font, uint32_t c)
{
    lv_font_glyph_dsc_t g;
    return lv_font_get_glyph_dsc(font, &g, c, 0) && !g.is_placeholder ? g.resolved_font : NULL;
}

/* Each of text's CJK characters that the CJK font has is drawn from it; returns how many. */
static int check_cjk(const lv_font_t *font, const char *text, const char *where)
{
    int n = 0;
    for (const char *s = text; *s;) {
        bool cjk = muse_text_cjk(s) != MUSE_TEXT_NOT_CJK;
        uint32_t c = next_cp(&s);
        lv_font_glyph_dsc_t g;
        if (!cjk || !CJK_FONT.get_glyph_dsc(&CJK_FONT, &g, c, 0)) {
            continue;   /* not CJK (the 24 px font has Latin-1 too), or not the CJK font's (Noto has no Hangul) */
        }
        n++;
        const lv_font_t *by = drawn_by(font, c);
        if (!by || by->dsc != CJK_FONT.dsc) {
            fprintf(stderr, "FAIL %s: U+%04X %s\n", where, (unsigned)c, by ? "drawn from another font" : "drawn as a box");
            failures++;
        }
    }
    return n;
}

/* Each accented letter of LETTERS is drawn, from `lang` where it's given. */
static void check_letters(const lv_font_t *font, const lv_font_t *lang, const char *where)
{
    for (const char *s = LETTERS; *s;) {
        uint32_t c = next_cp(&s);
        if (c < 0x80) {
            continue;
        }
        const lv_font_t *by = drawn_by(font, c);
        if (!by || (lang && by->dsc != lang->dsc)) {
            fprintf(stderr, "FAIL %s: U+%04X %s\n", where, (unsigned)c,
                    by ? "not drawn from the language's font at this size" : "drawn as a box");
            failures++;
        }
    }
}

/* The rows each letter of the reply page takes and the top of the line it's on, as LVGL's label drawing places
 * them (lv_draw_label_iterate_characters, as the software renderer calls it). */
static struct {
    int line, top, bottom;
} s_drawn[256];
static int s_drawn_n;

static void on_letter(lv_draw_task_t *t, lv_draw_glyph_dsc_t *dsc, lv_draw_fill_dsc_t *fill, const lv_area_t *area)
{
    (void)t;
    (void)fill;
    (void)area;
    if (dsc && dsc->letter_coords && dsc->bg_coords && dsc->g && dsc->g->resolved_font && !dsc->g->is_placeholder) {
        assert(s_drawn_n < (int)(sizeof(s_drawn) / sizeof(s_drawn[0])));
        s_drawn[s_drawn_n].line = dsc->bg_coords->y1;
        s_drawn[s_drawn_n].top = dsc->letter_coords->y1;
        s_drawn[s_drawn_n].bottom = dsc->letter_coords->y2;
        s_drawn_n++;
    }
}

static void on_draw_task(lv_event_t *e)
{
    lv_draw_task_t *t = lv_event_get_draw_task(e);
    if (lv_draw_task_get_type(t) == LV_DRAW_TASK_TYPE_LABEL) {
        lv_area_t area;
        lv_draw_task_get_area(t, &area);
        lv_draw_label_iterate_characters(t, lv_draw_task_get_label_dsc(t), &area, on_letter);
    }
}

/* The reply page showing PAGE_LINES: every letter drawn on a line ends above every letter on the next, so no
 * line's letters overlap its neighbour's. */
static void check_lines(const char *where)
{
    s_drawn_n = 0;
    lv_obj_set_send_draw_task_events(s_reply_lbl, true);
    lv_obj_add_event_cb(s_reply_lbl, on_draw_task, LV_EVENT_DRAW_TASK_ADDED, NULL);
    lv_draw_buf_t *shot = lv_snapshot_take(s_reply_lbl, LV_COLOR_FORMAT_ARGB8888);
    lv_obj_remove_event_cb(s_reply_lbl, on_draw_task);
    lv_obj_set_send_draw_task_events(s_reply_lbl, false);
    assert(shot);
    lv_draw_buf_destroy(shot);
    int first = s_drawn_n ? s_drawn[0].line : 0, second = first;
    for (int i = 0; i < s_drawn_n; i++) {
        if (s_drawn[i].line != first) {
            second = s_drawn[i].line;
        }
        for (int j = 0; j < s_drawn_n; j++) {
            if (s_drawn[i].line < s_drawn[j].line && s_drawn[i].bottom >= s_drawn[j].top) {
                fprintf(stderr, "FAIL %s: a letter on the line at %d reaches row %d, into the next line's from %d\n",
                        where, s_drawn[i].line, s_drawn[i].bottom, s_drawn[j].top);
                failures++;
                return;
            }
        }
    }
    assert(s_drawn_n >= 20 && second != first);   /* both lines drawn */
}

/* The reply page at Text size `size` (the speaker off: the read layout). */
static void check_reply(int size, float now)
{
    static const lv_font_t *const MONTSERRAT[] = {
        [MUSE_TEXT_XSMALL] = &lv_font_montserrat_14,
        [MUSE_TEXT_SMALL] = &lv_font_montserrat_16,
        [MUSE_TEXT_MEDIUM] = &lv_font_montserrat_20,
        [MUSE_TEXT_LARGE] = &lv_font_montserrat_28,
    };
    char text[128], where[64];
    snprintf(text, sizeof(text), "%s %s %d", CJK_TEXT, LETTERS, size);
    snprintf(where, sizeof(where), "reply page, Text size %d", size);
    muse_settings_set_text_size(size);
    muse_state_set_caption("%s", text);
    update_status(MUSE_MODE_SPEAKING, now);
    lv_obj_update_layout(lv_screen_active());
    assert(s_answer == ANSWER_READ && s_read_size == size);
    assert(strstr(lv_label_get_text(s_reply_lbl), "你好"));
    const lv_font_t *font = lv_obj_get_style_text_font(s_reply_lbl, 0);
    assert(check_cjk(font, text, where) >= 7);
    const lv_font_t *lang = NULL;
    if (size < MUSE_TEXT_XLARGE) {
        const lv_font_t *with_letters = muse_lang_montserrat(MONTSERRAT[size]);
        lang = with_letters != MONTSERRAT[size] ? with_letters->fallback : NULL;
        const lv_font_t *m = drawn_by(font, 'M');
        assert(m && m->dsc == MONTSERRAT[size]->dsc);   /* the page's own size */
    }
    check_letters(font, lang, where);

    muse_state_set_caption("%s", PAGE_LINES);
    update_status(MUSE_MODE_SPEAKING, now + 0.5f);
    lv_obj_update_layout(lv_screen_active());
    assert(!strcmp(lv_label_get_text(s_reply_lbl), PAGE_LINES));
    check_lines(where);
}

/* The visible label under `obj` (but not `skip`) whose text has `has`. */
static lv_obj_t *find_label(lv_obj_t *obj, const char *has, const lv_obj_t *skip)
{
    if (lv_obj_has_flag(obj, LV_OBJ_FLAG_HIDDEN)) {
        return NULL;
    }
    if (obj != skip && lv_obj_check_type(obj, &lv_label_class) && strstr(lv_label_get_text(obj), has)) {
        return obj;
    }
    for (uint32_t i = 0; i < lv_obj_get_child_count(obj); i++) {
        lv_obj_t *l = find_label(lv_obj_get_child(obj, (int32_t)i), has, skip);
        if (l) {
            return l;
        }
    }
    return NULL;
}

/* The home's state line showing `text` as a caption. */
static const lv_font_t *home_line_font(const char *text, const char *has, float now)
{
    muse_state_set_caption("%s", text);
    update_chrome(now);
    lv_obj_update_layout(lv_screen_active());
    lv_obj_t *line = find_label(lv_screen_active(), has, s_reply_lbl);
    assert(line);
    return lv_obj_get_style_text_font(line, 0);
}

int main(void)
{
    sim_time_reset();
    sim_services_reset();
    lv_init();
    muse_state_init();
    muse_board = sim_board_get();
    assert(muse_ui_start() == ESP_OK);
    assert(s_home);
    sim_services_set_paired(true);
    sim_services_set_call(true);
    sim_services_set_speaker(false);

    float now = 1.0f;
    for (int size = MUSE_TEXT_XSMALL; size <= MUSE_TEXT_XLARGE; size++) {
        check_reply(size, now);
        now += 1.0f;
    }
    muse_state_set_caption("%s", "");
    update_status(MUSE_MODE_IDLE, now);

    /* The state line: the heard words of a hands-free call, as any caption. */
    const muse_type_t *type = muse_type(s_w < s_h ? s_w : s_h);
    const lv_font_t *font = home_line_font(LETTERS, LETTERS, now += 1.0f);
    assert(font == type->date || font == type->conn || font == type->row);
    font = home_line_font(CJK_TEXT " " LETTERS, "你好", now += 1.0f);
    assert(check_cjk(font, CJK_TEXT, "state line") >= 7);
    check_letters(font, NULL, "state line");

    lv_deinit();
    if (failures) {
        fprintf(stderr, "%d characters not drawn as they should be, or lines overlapping\n", failures);
        return 1;
    }
    printf("CJK beside " LANGUAGE " letters" FONT_NOTE ": reply pages at every Text size and the state line draw it "
           "from the CJK font, and a reply page's lines don't overlap\n");
    return 0;
}

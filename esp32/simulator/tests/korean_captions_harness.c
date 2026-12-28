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
 * The ESP-Mosaico's 24 px Korean captions (CONFIG_MUSE_CJK_FONT with
 * CONFIG_MUSE_CJK_FONT_24, MUSE_SIM_BOARD=mosaico): Hangul, kana and ASCII in
 * Noto Sans KR at 24 px in replies, labels and call subtitles, and every page
 * the pager makes of a reply fits its box, heard and at every Text size.
 */
#undef NDEBUG
#include <assert.h>
#include <stdio.h>
#include "sim_board.h"
#include "sim_platform.h"
#include "sim_services.h"
#include "../../components/muse/muse_ui.c"
#include "../../components/muse/muse_chat_priv.h"   /* muse_chat_caption_at: the voice task's pager */

LV_FONT_DECLARE(muse_font_cjk_24)   /* Noto Sans KR */
const lv_font_t *korean_subs_font(void);   /* korean_subs_probe.c: the call subtitles' band font */

/* `letter` draws, from the font file whose glyphs `from` has, `width` px wide (0: any). */
static void check_draws(const lv_font_t *font, uint32_t letter, const lv_font_t *from, int width)
{
    lv_font_glyph_dsc_t g;
    bool drawn = lv_font_get_glyph_dsc(font, &g, letter, 0) && !g.is_placeholder;
    if (!drawn || !g.resolved_font || g.resolved_font->dsc != from->dsc || (width && g.adv_w != width)) {
        fprintf(stderr, "U+%04X: drawn %d, %d px wide, from the expected font %d\n", (unsigned)letter, drawn,
                (int)g.adv_w, g.resolved_font && g.resolved_font->dsc == from->dsc);
    }
    assert(drawn);
    assert(g.resolved_font && g.resolved_font->dsc == from->dsc);
    assert(!width || g.adv_w == width);
}

/* Hangul (22 px wide), kana and fullwidth forms (24 px) from Noto Sans KR. */
static void check_cjk(const lv_font_t *font)
{
    check_draws(font, 0xAC00, &muse_font_cjk_24, 22);   /* 가 */
    check_draws(font, 0xD7A3, &muse_font_cjk_24, 22);   /* 힣 */
    check_draws(font, 0x3042, &muse_font_cjk_24, 24);   /* あ */
    check_draws(font, 0xFF01, &muse_font_cjk_24, 24);   /* ！ */
}

/* Every page the pager (muse_chat_caption_at) makes of `text` for the layout
 * showing fits its box: the page's lines, measured in the label's fonts,
 * never wrap again on screen or run past the page. Returns how many pages. */
static int check_pages(const char *text, int layout)
{
    static float now;
    muse_state_set_caption("%s", "-");
    update_status(MUSE_MODE_SPEAKING, now += 1.0f);   /* the layout sets the pager's page and widths */
    assert(s_answer == layout && s_page_for == layout);
    const answer_layout_t *l = &s_answers[layout];
    assert(l->w <= s_w - 16 && l->top >= -s_h / 2 && l->top + l->h <= s_h / 2);
    char page[MUSE_CAPTION_MAX], last[MUSE_CAPTION_MAX] = "";
    int pages = 0;
    for (size_t at = 0; at < strlen(text); at++) {
        assert(muse_chat_caption_at(text, at, page, sizeof(page)));
        if (!strcmp(page, last)) {
            continue;
        }
        strcpy(last, page);
        pages++;
        muse_state_set_caption("%s", page);
        update_status(MUSE_MODE_SPEAKING, now += 1.0f);
        lv_obj_update_layout(lv_screen_active());
        assert(!strcmp(lv_label_get_text(s_reply_lbl), page));
        const lv_font_t *font = lv_obj_get_style_text_font(s_reply_lbl, 0);
        int lines = 1;
        for (const char *p = page; (p = strchr(p, '\n')); p++) {
            lines++;
        }
        assert(lines <= l->lines);
        lv_point_t size;
        lv_text_get_size(&size, page, font, 0, CAPTION_LINE_SPACE, l->w / l->scale, LV_TEXT_FLAG_NONE);
        assert(size.y == lines * lv_font_get_line_height(font) + (lines - 1) * CAPTION_LINE_SPACE);
        assert(size.y * l->scale <= l->h);
    }
    return pages;
}

int main(void)
{
    sim_time_reset();
    sim_services_reset();
    lv_init();
    muse_state_init();
    muse_board = sim_board_get();
    assert(muse_board->width == 480 && muse_board->height == 480 && !muse_board->round);   /* MUSE_SIM_BOARD=mosaico */
    assert(muse_ui_start() == ESP_OK);

    /* Replies, the heard ones and Extra large read pages: the caption font, 28 px lines. */
    assert(lv_font_get_line_height(caption_font()) == 28);
    check_draws(caption_font(), 'M', &muse_font_cjk_24, 20);
    check_cjk(caption_font());
    /* Read pages at the other Text sizes: Montserrat, then the caption font. */
    for (int size = MUSE_TEXT_XSMALL; size < MUSE_TEXT_XLARGE; size++) {
        layout_read(size);
        check_cjk(s_answers[ANSWER_READ].font);
    }
    layout_read(muse_settings_text_size());
    /* Labels with CJK (an agent's name, a status), and the call subtitles' band. */
    check_cjk(muse_lang_label_font("뮤즈 Muse", &lv_font_unscii_16));
    check_draws(muse_lang_label_font("뮤즈 Muse", &lv_font_unscii_16), 'M', &muse_font_cjk_24, 20);
    check_cjk(korean_subs_font());

    /* Each takes more than one heard page: Hangul (22 px) and kana (24 px)
     * are wider than the 20 px M the box's columns count. */
    static const char *const TEXTS[] = {
        "내일 아침 열 시에 박물관이 문을 엽니다. 강변 길을 따라 걸으면서 커피를 마실 수 있어요. "
        "오후에는 비가 올 수 있으니 우산을 챙기세요. 저녁에는 친구들과 한강 공원에서 산책을 하면 좋겠습니다.",
        "あしたは はれです。ひらがなと カタカナも、ハングルも ひょうじされます！"
        "ゆうがたには あめが ふるかもしれません。かさを わすれないで ください。",
        "가나다라마바사아자차카타파하가나다라마바사아자차카타파하가나다라마바사아자차카타파하"
        "가나다라마바사아자차카타파하가나다라마바사아자차카타파하가나다라마바사아자차카타파하",
        "Muse: 서울 날씨는 맑음, 최고 21도. Seoul is sunny today with a high of 21 degrees; "
        "내일은 흐리고 바람이 강하게 불 예정입니다.",
    };
    for (size_t i = 0; i < sizeof(TEXTS) / sizeof(TEXTS[0]); i++) {
        sim_services_set_speaker(true);
        assert(check_pages(TEXTS[i], ANSWER_HEARD) >= 2);
        sim_services_set_speaker(false);
        for (int size = MUSE_TEXT_XSMALL; size <= MUSE_TEXT_XLARGE; size++) {
            muse_settings_set_text_size(size);
            assert(check_pages(TEXTS[i], ANSWER_READ) >= 1);
        }
    }
    lv_deinit();
    return 0;
}

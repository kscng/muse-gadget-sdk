// SPDX-License-Identifier: Apache-2.0
#include "muse_rotation.h"
#include <assert.h>
#include <stdlib.h>

/* Check every pixel of each partial window in real DMA-sized pieces.
 * A tap at any destination must select exactly the original logical pixel. */
static void window(int w, int h, muse_rect_t a, int q)
{
    muse_rect_t p = muse_panel_window(a, w, h, q);
    int sw = a.x2 - a.x1, sh = a.y2 - a.y1, pw = p.x2 - p.x1, ph = p.y2 - p.y1;
    assert(sw * sh == pw * ph && p.x1 >= 0 && p.x2 <= w && p.y1 >= 0 && p.y2 <= h);
    assert(!((p.x1 | p.x2 | p.y1 | p.y2) & 1));
    uint16_t *src = malloc((size_t)sw * sh * sizeof(*src));
    assert(src);
    for (int i = 0; i < sw * sh; i++) src[i] = (uint16_t)(i * 997 + 43);
    uint16_t dst[466 * 8 + 1];
    int lines = (w * 8 / pw) & ~1;
    for (int first = 0; first < ph; first += lines) {
        int n = lines < ph-first ? lines : ph-first;
        dst[pw * n] = 0xdead;
        muse_rotate_piece(dst, src, sw, sh, first, n, q);
        assert(dst[pw * n] == 0xdead);
        for (int y = 0; y < n; y++) for (int x = 0; x < pw; x++) {
            muse_xy_t t = muse_touch_position(p.x1+x, p.y1+first+y, w, h, q);
            assert(t.x >= a.x1 && t.x < a.x2 && t.y >= a.y1 && t.y < a.y2);
            assert(dst[y*pw+x] == src[(t.y-a.y1)*sw+t.x-a.x1]);
        }
    }
    free(src);
}

int main(void)
{
    for (int q = 1; q <= 3; q++) {
        window(466,466,(muse_rect_t){0,0,466,118},q);
        window(466,466,(muse_rect_t){0,354,466,466},q);
        window(466,466,(muse_rect_t){20,48,162,84},q);
        window(466,466,(muse_rect_t){462,44,464,46},q);
        for (int sign = -1; sign <= 1; sign += 2) {
            muse_xy_t hint = muse_inverse_vector(153, sign * 129, q);
            muse_xy_t original = muse_inverse_vector(hint.x, hint.y, 4-q);
            assert(original.x == 153 && original.y == sign * 129);
        }
    }
    window(368,448,(muse_rect_t){0,0,368,112},2);
    window(368,448,(muse_rect_t){16,336,368,448},2);
    muse_xy_t boot = muse_inverse_vector(161, -124, 2);
    assert(boot.x == -161 && boot.y == 124);
    assert(muse_up_edge(0,0,1000) == -1 && muse_up_edge(700,700,0) == -1);
    assert(muse_up_edge(1400,50,100) == -1 && muse_up_edge(20,500,855) == -1);
    assert(muse_up_edge(990,10,0) == 1 && muse_up_edge(-945,50,200) == 3);
    assert(muse_up_edge(0,-1000,0) == 2 && muse_up_edge(0,920,210) == 0);
    for (int ref = 0; ref < 4; ++ref) {
        assert(muse_target_turn(ref,ref,4,false) == 0);
        assert(muse_target_turn((ref+2)%4,ref,4,false) == 2);
        assert(muse_target_turn((ref+1)%4,ref,4,false) == -1);
        assert(muse_target_turn((ref+1)%4,ref,4,true) == 1);
        assert(muse_target_turn(-1,ref,4,true) == -1);
        assert(muse_target_turn(-1,ref,2,false) == 2);
    }
    muse_tilt_t t = { .edge = -1 };
    uint32_t start = UINT32_MAX - 300;
    for (uint32_t ms = 0; ms < 500; ms += 50) assert(muse_stable_edge(&t,2,start+ms) == -1);
    assert(muse_stable_edge(&t,2,start+500) == 2);
    assert(muse_stable_edge(&t,2,start+850) == -1);
    assert(muse_stable_edge(&t,-1,start+950) == -1);
    assert(muse_stable_edge(&t,2,start+1000) == -1);
}

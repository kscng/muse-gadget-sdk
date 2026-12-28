// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdint.h>
#include <stdbool.h>

/* Clockwise quarter turns from logical UI to glass. Quarter turns are
 * allowed only on a square. Pixel rectangles have exclusive right/bottom. */
enum { MUSE_ROTATE_AUTO = 4 };
typedef struct { int x, y; } muse_xy_t;
typedef struct { int x1, y1, x2, y2; } muse_rect_t;

static inline muse_xy_t muse_inverse_vector(int x, int y, unsigned q)
{
    switch (q) {
    case 1: return (muse_xy_t){ y, -x };
    case 2: return (muse_xy_t){ -x, -y };
    case 3: return (muse_xy_t){ -y, x };
    default: return (muse_xy_t){ x, y };
    }
}

static inline muse_xy_t muse_touch_position(int x, int y, int w, int h, unsigned q)
{
    if (q == 1 || q == 2) x = w - 1 - x;
    if (q == 2 || q == 3) y = h - 1 - y;
    return q & 1 ? (muse_xy_t){ y, x } : (muse_xy_t){ x, y };
}

static inline muse_rect_t muse_panel_window(muse_rect_t a, int w, int h, unsigned q)
{
    switch (q) {
    case 1: return (muse_rect_t){w-a.y2, a.x1, w-a.y1, a.x2};
    case 2: return (muse_rect_t){w-a.x2, h-a.y2, w-a.x1, h-a.y1};
    case 3: return (muse_rect_t){a.y1, h-a.x2, a.y2, h-a.x1};
    default: return a;
    }
}

/* Rotate one DMA piece directly from the LVGL band. Each opaque pixel
 * retains the adapter's byte order. Never allocate a second frame. */
static inline void muse_rotate_piece(uint16_t *dst, const uint16_t *src,
                                     int w, int h, int first, int rows, unsigned q)
{
    if (q == 2) {
        const uint16_t *end = src + (h - first) * w;
        for (int n = rows * w; n; --n) *dst++ = *--end;
    } else {
        /* Read contiguous segments of each source row, writing to internal RAM. */
        for (int y = 0; y < h; ++y) {
            int x = q == 1 ? first : w - first - rows;
            const uint16_t *in = src + y * w + x;
            for (int i = 0; i < rows; ++i)
                dst[q == 1 ? i*h + h-1-y : (rows-1-i)*h + y] = in[i];
        }
    }
}

/* QMI8658 reports acceleration towards the upper edge at rest. Reject
 * near-flat, diagonal and non-gravity samples. */
static inline int muse_up_edge(int x, int y, int z)
{
    int64_t g2 = (int64_t)x*x + (int64_t)y*y + (int64_t)z*z;
    if (g2 < 800*800 || g2 > 1200*1200) return -1;
    int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
    if (ax >= 550 && ax > ay + 180) return x > 0 ? 1 : 3;
    if (ay >= 550 && ay > ax + 180) return y > 0 ? 0 : 2;
    return -1;
}

typedef struct { int edge; uint32_t since, last; } muse_tilt_t;
static inline int muse_stable_edge(muse_tilt_t *s, int edge, uint32_t now)
{
    if (s->edge != edge || now - s->last > 250) {
        s->edge = edge;
        s->since = now;
    }
    s->last = now;
    return now - s->since >= 500 ? edge : -1;
}

static inline int muse_target_turn(int edge, int upright, int mode, bool round_face)
{
    int q = mode == MUSE_ROTATE_AUTO ? (edge < 0 ? -1 : (edge - upright + 4) % 4) : mode;
    return !round_face && (q & 1) ? -1 : q;
}

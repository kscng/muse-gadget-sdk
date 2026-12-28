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

// Host checks for daily_wake_core.c (tests/test_daily_wake.py).

#define _POSIX_C_SOURCE 200809L
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "daily_wake_core.h"

static int s_failures;
#define CHECK(cond)                                                     \
    do {                                                                \
        if (!(cond)) {                                                  \
            fprintf(stderr, "%s:%d: CHECK(%s)\n", __FILE__, __LINE__, #cond); \
            s_failures++;                                               \
        }                                                               \
    } while (0)

// A local wall time in the current TZ.
static time_t local(int y, int mo, int d, int h, int mi, int s) {
    struct tm tm = {.tm_year = y - 1900, .tm_mon = mo - 1, .tm_mday = d, .tm_hour = h, .tm_min = mi,
                    .tm_sec = s, .tm_isdst = -1};
    return mktime(&tm);
}

static const int START = 6 * 60 + 45;   // 06:45
static const int END = 7 * 60 + 20;     // 07:20

static void test_seconds_until(void) {
    // Same day, later.
    CHECK(dw_seconds_until(local(2026, 12, 1, 6, 0, 0), START) == 45 * 60);
    // Passed today: tomorrow.
    CHECK(dw_seconds_until(local(2026, 12, 1, 7, 0, 0), START) == 23 * 3600 + 45 * 60);
    // Exactly now: tomorrow, never 0.
    CHECK(dw_seconds_until(local(2026, 12, 1, 6, 45, 0), START) == 24 * 3600);
    // Spring forward (US, 2027-03-14 at 02:00): 18:00 Saturday to 06:45
    // Sunday is an hour shorter than on the clock.
    CHECK(dw_seconds_until(local(2027, 3, 13, 18, 0, 0), START) == 11 * 3600 + 45 * 60);
    // Fall back (2026-11-01): an hour longer.
    CHECK(dw_seconds_until(local(2026, 10, 31, 18, 0, 0), START) == 13 * 3600 + 45 * 60);
    CHECK(dw_seconds_until(local(2026, 12, 1, 6, 0, 0), -1) == -1);
    CHECK(dw_seconds_until(local(2026, 12, 1, 6, 0, 0), 1440) == -1);
}

static void test_window(void) {
    CHECK(!dw_in_window(local(2026, 12, 1, 6, 44, 59), START, END));
    CHECK(dw_in_window(local(2026, 12, 1, 6, 45, 0), START, END));
    CHECK(dw_in_window(local(2026, 12, 1, 7, 19, 59), START, END));
    CHECK(!dw_in_window(local(2026, 12, 1, 7, 20, 0), START, END));
}

static void test_early(void) {
    // 40 minutes early: back to sleep.
    CHECK(dw_woke_early(local(2026, 12, 1, 6, 5, 0), START, 120, 3 * 3600));
    // Within the slack: stay.
    CHECK(!dw_woke_early(local(2026, 12, 1, 6, 44, 0), START, 120, 3 * 3600));
    // Inside or past the window: not early (tomorrow's start is ~23 h off).
    CHECK(!dw_woke_early(local(2026, 12, 1, 6, 50, 0), START, 120, 3 * 3600));
    CHECK(!dw_woke_early(local(2026, 12, 1, 9, 0, 0), START, 120, 3 * 3600));
}

static void test_sleep_seconds(void) {
    // From 07:00 to tomorrow 06:45 (85500 s), less 3 % (2565 s).
    CHECK(dw_sleep_seconds(local(2026, 12, 1, 7, 0, 0), true, START, 3, 300, 60, 3600) == 85500 - 2565);
    // A short gap: the minimum margin applies (40 min - 5 min).
    CHECK(dw_sleep_seconds(local(2026, 12, 1, 6, 5, 0), true, START, 3, 300, 60, 3600) == 40 * 60 - 300);
    // Closer than the margin: the whole gap.
    CHECK(dw_sleep_seconds(local(2026, 12, 1, 6, 42, 0), true, START, 3, 300, 60, 3600) == 180);
    // Closer than the minimum sleep: the minimum.
    CHECK(dw_sleep_seconds(local(2026, 12, 1, 6, 44, 30), true, START, 3, 300, 60, 3600) == 60);
    // No clock: retry.
    CHECK(dw_sleep_seconds(local(2026, 12, 1, 7, 0, 0), false, START, 3, 300, 60, 3600) == 3600);
}

static const dw_policy_t POLICY = {
    .window_start_min = 6 * 60 + 45,
    .window_end_min = 7 * 60 + 20,
    .early_max_s = 3 * 3600,
    .button_awake_s = 300,
    .after_draw_s = 60,
    .refresh_wait_s = 600,
    .after_command_s = 60,
    .schedule_fallback_s = 2400,
    .near_window_s = 60,
};

// may_sleep at uptime `ms`, local wall time `wall`.
static bool may_sleep(dw_awake_t *a, const dw_policy_t *p, int64_t ms, time_t wall) {
    return dw_awake_may_sleep(a, p, ms, wall, true);
}

static void test_awake_schedule(void) {
    dw_awake_t a;
    time_t t0646 = local(2026, 12, 1, 6, 46, 0);
    // A scheduled wake at 06:46 with the clock: until 07:20.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, t0646, true, 0);
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == 34 * 60 * 1000);
    CHECK(!may_sleep(&a, &POLICY, 34 * 60 * 1000 - 1, t0646 + 34 * 60 - 1));
    CHECK(may_sleep(&a, &POLICY, 34 * 60 * 1000, t0646 + 34 * 60));
    // The morning image at 06:51: a minute later it sleeps.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, t0646, true, 0);
    dw_awake_drawn(&a, &POLICY, 300000, t0646 + 300);
    CHECK(!a.want_draw);
    CHECK(a.deadline_ms == 360000);
    CHECK(a.last_draw == t0646 + 300);
    // A second draw doesn't push it out, and doesn't shorten it further.
    dw_awake_drawn(&a, &POLICY, 310000, t0646 + 310);
    CHECK(a.deadline_ms == 360000);
    CHECK(may_sleep(&a, &POLICY, 360000, t0646 + 360));
    // A command keeps it a minute past the command.
    dw_awake_command(&a, &POLICY, 350000);
    CHECK(!may_sleep(&a, &POLICY, 409999, t0646 + 409));
    CHECK(may_sleep(&a, &POLICY, 410000, t0646 + 410));
    // A clock correction after the draw doesn't reopen the wait.
    dw_awake_clock_set(&a, &POLICY, 360000, local(2026, 12, 1, 6, 52, 0));
    CHECK(a.deadline_ms == 360000);

    // Without a clock: the fallback, then the window's end once SNTP answers.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, 0, false, 0);
    CHECK(a.deadline_ms == 2400 * 1000);
    dw_awake_clock_set(&a, &POLICY, 5000, local(2026, 12, 1, 7, 10, 0));
    CHECK(a.deadline_ms == 5000 + 10 * 60 * 1000);
    // A late wake (past the window) on the retained clock: the fallback, not
    // a negative budget. Once SNTP confirms it's late: no wait at all.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, local(2026, 12, 1, 8, 0, 0), true, 0);
    CHECK(a.deadline_ms == 2400 * 1000);
    dw_awake_clock_set(&a, &POLICY, 4000, local(2026, 12, 1, 7, 21, 0));
    CHECK(!a.want_draw);
    CHECK(a.deadline_ms == 4000);
    CHECK(may_sleep(&a, &POLICY, 4000, local(2026, 12, 1, 7, 21, 0)));
    // Inside the early slack (06:44): through the whole window.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, local(2026, 12, 1, 6, 44, 0), true, 0);
    CHECK(a.deadline_ms == 36 * 60 * 1000);

    // A button press during the morning wait, then the draw: the button's
    // five minutes still hold, though the window's wait ends a minute later.
    time_t t0650 = local(2026, 12, 1, 6, 50, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, t0650, true, 0);
    dw_awake_press(&a, &POLICY, 100000);
    dw_awake_drawn(&a, &POLICY, 110000, t0650 + 110);
    CHECK(a.deadline_ms == 170000);
    CHECK(!may_sleep(&a, &POLICY, 170000, t0650 + 170));
    CHECK(!dw_awake_quiet(&a, 399999));
    CHECK(may_sleep(&a, &POLICY, 400000, t0650 + 400));
    // A clock correction doesn't cut the button's time either.
    dw_awake_clock_set(&a, &POLICY, 120000, local(2026, 12, 1, 7, 19, 0));
    CHECK(!may_sleep(&a, &POLICY, 399999, t0650 + 399));

    // A command just before SNTP corrects an early wake: not quiet, so the
    // early wake doesn't go straight back to sleep.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, 0, false, 0);
    dw_awake_command(&a, &POLICY, 1000);
    CHECK(!dw_awake_quiet(&a, 2000));
    CHECK(dw_awake_quiet(&a, 61000));

    // A device.discover sent a minute after the morning image, that runs past
    // its command's minute: discover_task() restarts the minute when the scan
    // ends, so the board is still up to send the reply.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, t0646, true, 0);
    dw_awake_drawn(&a, &POLICY, 300000, t0646 + 300);
    dw_awake_command(&a, &POLICY, 330000);          // device.discover arrives
    CHECK(may_sleep(&a, &POLICY, 390000, t0646 + 390)); // (held by the scan slot)
    dw_awake_command(&a, &POLICY, 400000);          // the scan ends at 70 s
    CHECK(!may_sleep(&a, &POLICY, 459999, t0646 + 459));
    CHECK(may_sleep(&a, &POLICY, 460000, t0646 + 460));
}

static void test_awake_button(void) {
    dw_awake_t a;
    time_t noon = local(2026, 12, 1, 12, 0, 0);
    // A button wake outside the window: five minutes, and a draw doesn't end it.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, noon, true, 0);
    CHECK(!a.want_draw);
    CHECK(a.user_until_ms == 300000);
    dw_awake_drawn(&a, &POLICY, 10000, noon + 10);
    CHECK(!may_sleep(&a, &POLICY, 299999, noon + 299));
    CHECK(may_sleep(&a, &POLICY, 300000, noon + 300));
    // A press keeps it five minutes past the press, never shorter.
    dw_awake_press(&a, &POLICY, 100000);
    CHECK(a.user_until_ms == 400000);
    dw_awake_press(&a, &POLICY, 50000);
    CHECK(a.user_until_ms == 400000);

    // A button at 06:44: the window opens before its five minutes are up, so
    // it waits for the morning image (until 07:20), then sleeps a minute
    // after the draw.
    time_t t0644 = local(2026, 12, 1, 6, 44, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, t0644, true, 0);
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == 36 * 60 * 1000);
    dw_awake_drawn(&a, &POLICY, 17 * 60 * 1000, t0644 + 17 * 60);
    CHECK(a.deadline_ms == 18 * 60 * 1000);
    CHECK(may_sleep(&a, &POLICY, 18 * 60 * 1000, t0644 + 18 * 60));
    // At 06:39 the window is too far: five minutes...
    time_t t0639 = local(2026, 12, 1, 6, 39, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, t0639, true, 0);
    CHECK(!a.want_draw);
    // ...but a press at 06:43 carries it to 06:48, into the window: it waits
    // there for the image instead of sleeping until tomorrow.
    dw_awake_press(&a, &POLICY, 4 * 60 * 1000);
    CHECK(!may_sleep(&a, &POLICY, 9 * 60 * 1000, t0639 + 9 * 60));
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == 9 * 60 * 1000 + 32 * 60 * 1000);
    CHECK(may_sleep(&a, &POLICY, 41 * 60 * 1000, t0639 + 41 * 60));

    // A restart inside the window without a clock: five minutes, then the
    // window's end once SNTP sets the clock.
    dw_awake_begin(&a, &POLICY, DW_WAKE_POWER_ON, 0, 0, false, 0);
    CHECK(a.user_until_ms == 300000);
    dw_awake_clock_set(&a, &POLICY, 20000, local(2026, 12, 1, 7, 0, 0));
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == 20000 + 20 * 60 * 1000);

    // A button at 07:05 after the morning image came at 07:01 (kept through
    // the sleep): no waiting for another, five minutes.
    time_t t0705 = local(2026, 12, 1, 7, 5, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, t0705, true, local(2026, 12, 1, 7, 1, 0));
    CHECK(!a.want_draw);
    CHECK(may_sleep(&a, &POLICY, 300000, t0705 + 300));
    // SNTP corrects a button wake's clock from 06:46 back to 06:20: the
    // window is now too far for its five minutes, so no wait.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, local(2026, 12, 1, 6, 46, 0), true, 0);
    CHECK(a.want_draw);
    dw_awake_clock_set(&a, &POLICY, 10000, local(2026, 12, 1, 6, 20, 0));
    CHECK(!a.want_draw);
    CHECK(!may_sleep(&a, &POLICY, 299999, local(2026, 12, 1, 6, 24, 0)));
    CHECK(may_sleep(&a, &POLICY, 300000, local(2026, 12, 1, 6, 25, 0)));
    // ...or forward past the window: no wait either.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, local(2026, 12, 1, 6, 46, 0), true, 0);
    dw_awake_clock_set(&a, &POLICY, 10000, local(2026, 12, 1, 7, 30, 0));
    CHECK(!a.want_draw);
    CHECK(a.deadline_ms == 10000);
    // A draw before the clock was known still ends the wait for this wake.
    dw_awake_begin(&a, &POLICY, DW_WAKE_POWER_ON, 0, 0, false, 0);
    dw_awake_drawn(&a, &POLICY, 5000, 0);
    dw_awake_clock_set(&a, &POLICY, 10000, local(2026, 12, 1, 7, 0, 0));
    CHECK(!a.want_draw);
    // A button at 06:42, and an image drawn at 06:43, before the window: not
    // the morning's, so at 06:47 it still waits for the window's image.
    time_t t0642 = local(2026, 12, 1, 6, 42, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, t0642, true, 0);
    CHECK(a.want_draw);
    dw_awake_drawn(&a, &POLICY, 60000, t0642 + 60);
    CHECK(a.want_draw);
    CHECK(!may_sleep(&a, &POLICY, 5 * 60 * 1000, t0642 + 5 * 60));
    CHECK(a.deadline_ms == 38 * 60 * 1000);
    // ...and the window's own image then ends it a minute later.
    dw_awake_drawn(&a, &POLICY, 19 * 60 * 1000, t0642 + 19 * 60);
    CHECK(!a.want_draw);
    CHECK(may_sleep(&a, &POLICY, 20 * 60 * 1000, t0642 + 20 * 60));
    // A clockless draw that SNTP then places before the window: still waiting.
    dw_awake_begin(&a, &POLICY, DW_WAKE_POWER_ON, 0, 0, false, 0);
    dw_awake_drawn(&a, &POLICY, 5000, 0);
    dw_awake_clock_set(&a, &POLICY, 65000, local(2026, 12, 1, 6, 44, 0));
    CHECK(a.want_draw);
    // Yesterday's image doesn't count for today's window.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, t0705, true, local(2026, 11, 30, 7, 1, 0));
    CHECK(a.want_draw);
}

// A press carries a button wake into the window, and Muse's image comes
// just before the press's time is up: a minute after the draw still.
static void test_awake_press_into_window(void) {
    dw_awake_t a;
    time_t t0639 = local(2026, 12, 1, 6, 39, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, t0639, true, 0);
    CHECK(!a.want_draw);
    dw_awake_press(&a, &POLICY, 240000);                 // 06:43, up until 06:48
    dw_awake_drawn(&a, &POLICY, 535000, t0639 + 535);    // 06:47:55
    CHECK(a.deadline_ms == 595000);
    CHECK(!may_sleep(&a, &POLICY, 540000, t0639 + 540));
    CHECK(may_sleep(&a, &POLICY, 595000, t0639 + 595));
    // A second image in the same window doesn't add another minute.
    dw_awake_drawn(&a, &POLICY, 590000, t0639 + 590);
    CHECK(a.deadline_ms == 595000);
}

// A button wake with no clock: the image comes at 4:55 of its five
// minutes, and SNTP at 4:58 places it in the window. Its minute still holds.
static void test_awake_clockless_draw(void) {
    dw_awake_t a;
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, 0, false, 0);
    CHECK(!a.want_draw);
    dw_awake_drawn(&a, &POLICY, 295000, 0);
    dw_awake_clock_set(&a, &POLICY, 298000, local(2026, 12, 1, 6, 50, 3));
    CHECK(a.last_draw == local(2026, 12, 1, 6, 50, 0));
    CHECK(a.deadline_ms == 355000);
    CHECK(!may_sleep(&a, &POLICY, 300000, local(2026, 12, 1, 6, 50, 5)));
    CHECK(may_sleep(&a, &POLICY, 355000, local(2026, 12, 1, 6, 51, 0)));
}

// Buttons: a press needs the new level on two samples at least the debounce
// apart; one glitched sample never counts.
static void test_debounce(void) {
    dw_button_t b = {true, -1};   // held at the boot (the wake's press)
    CHECK(!dw_debounce(&b, true, 0, 30));
    CHECK(!dw_debounce(&b, false, 50, 30));    // released: first sample
    CHECK(!dw_debounce(&b, false, 100, 30));   // a release isn't a press
    CHECK(!b.down);
    // A lone low sample between highs: no press.
    CHECK(!dw_debounce(&b, true, 150, 30));
    CHECK(!dw_debounce(&b, false, 200, 30));
    CHECK(!b.down);
    // Pressed for two samples: one press, once.
    CHECK(!dw_debounce(&b, true, 250, 30));
    CHECK(dw_debounce(&b, true, 300, 30));
    CHECK(!dw_debounce(&b, true, 350, 30));
    // Samples closer together than the debounce wait for it.
    dw_button_t c = {false, -1};
    CHECK(!dw_debounce(&c, true, 0, 30));
    CHECK(!dw_debounce(&c, true, 20, 30));
    CHECK(dw_debounce(&c, true, 30, 30));
}

// The image, then the status screen over it: a button wake later in the
// window waits for the image again.
static void test_awake_image_gone(void) {
    dw_awake_t a;
    time_t t0650 = local(2026, 12, 1, 6, 50, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, t0650, true, 0);
    dw_awake_drawn(&a, &POLICY, 60000, t0650 + 60);
    dw_awake_image_gone(&a, &POLICY, 60000, t0650 + 60, false);
    time_t kept = a.last_draw;
    CHECK(kept == 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, local(2026, 12, 1, 7, 0, 0), true, kept);
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == 20 * 60 * 1000);
}

// A 00:00-23:59 window: a timer wake at 23:55 that a press keeps up past
// midnight waits for the new day's image instead of sleeping a day.
static void test_awake_timer_past_midnight(void) {
    dw_policy_t p = POLICY;
    p.window_start_min = 0;
    p.window_end_min = 23 * 60 + 59;
    dw_awake_t a;
    time_t t2355 = local(2026, 12, 1, 23, 55, 0);
    dw_awake_begin(&a, &p, DW_WAKE_SCHEDULE, 0, t2355, true, 0);
    dw_awake_clock_set(&a, &p, 0, t2355);
    dw_awake_press(&a, &p, 2 * 60 * 1000);   // 23:57: up until 00:02
    int64_t at = 7 * 60 * 1000;               // 00:02
    CHECK(!dw_awake_may_sleep(&a, &p, at, t2355 + 7 * 60, true));
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == at + (int64_t)(local(2026, 12, 2, 23, 59, 0) - (t2355 + 7 * 60)) * 1000);
}

static void test_awake_refresh(void) {
    dw_awake_t a;
    time_t noon = local(2026, 12, 1, 12, 0, 0);
    // A refresh at noon waits up to ten minutes for its image; the draw (not
    // in the window) ends it a minute later, once the button's five are up.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, noon, true, 0);
    dw_awake_refresh(&a, &POLICY, 20000);
    dw_awake_refresh_sent(&a, &POLICY, 20000);
    CHECK(!may_sleep(&a, &POLICY, 619999, noon + 619));
    CHECK(may_sleep(&a, &POLICY, 620000, noon + 620));
    dw_awake_drawn(&a, &POLICY, 90000, noon + 90);
    dw_awake_refresh_drawn(&a, &POLICY, 90000);
    CHECK(!may_sleep(&a, &POLICY, 319999, noon + 319));
    CHECK(may_sleep(&a, &POLICY, 320000, noon + 320));
    // The server's Date, coming while it waits, doesn't cut the wait short;
    // the request's time counts from when it was sent.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, noon, true, 0);
    dw_awake_refresh(&a, &POLICY, 0);
    dw_awake_refresh_sent(&a, &POLICY, 20000);
    dw_awake_clock_set(&a, &POLICY, 21000, noon + 21);
    CHECK(!may_sleep(&a, &POLICY, 619999, noon + 619));
    dw_awake_drawn(&a, &POLICY, 500000, noon + 500);
    dw_awake_refresh_drawn(&a, &POLICY, 500000);
    CHECK(!may_sleep(&a, &POLICY, 559999, noon + 559));
    CHECK(may_sleep(&a, &POLICY, 560000, noon + 560));
    // A draw with less than a minute of the wait left still gets its minute.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, noon, true, 0);
    dw_awake_refresh(&a, &POLICY, 0);
    dw_awake_refresh_sent(&a, &POLICY, 0);
    dw_awake_drawn(&a, &POLICY, 595000, noon + 595);
    dw_awake_refresh_drawn(&a, &POLICY, 595000);
    CHECK(!may_sleep(&a, &POLICY, 654999, noon + 654));
    CHECK(may_sleep(&a, &POLICY, 655000, noon + 655));
    // The refresh's image begun just before the wait's end and drawn after
    // it still gets its minute (the panel held the board up meanwhile).
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, noon, true, 0);
    dw_awake_refresh(&a, &POLICY, 0);
    dw_awake_refresh_sent(&a, &POLICY, 0);
    dw_awake_drawn(&a, &POLICY, 640000, noon + 640);
    dw_awake_refresh_drawn(&a, &POLICY, 640000);
    CHECK(!may_sleep(&a, &POLICY, 699999, noon + 699));
    CHECK(may_sleep(&a, &POLICY, 700000, noon + 700));
    // Not yet sent: an image drawn meanwhile (an earlier one) doesn't end
    // the hold to send it.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, noon, true, 0);
    dw_awake_refresh(&a, &POLICY, 0);
    dw_awake_drawn(&a, &POLICY, 30000, noon + 30);
    CHECK(!may_sleep(&a, &POLICY, 599999, noon + 599));
    CHECK(may_sleep(&a, &POLICY, 600000, noon + 600));
    // Nor is a timer wake that's early sent back to sleep while it waits.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, 0, false, 0);
    dw_awake_refresh(&a, &POLICY, 1000);
    CHECK(!dw_awake_quiet(&a, 600999));
    CHECK(dw_awake_quiet(&a, 601000));
}

static void test_body(void) {
    char out[512];
    char out2[DW_REFRESH_PROMPT_MAX * 2 + DW_NODE_ID_MAX * 6 + 160];
    size_t n = dw_refresh_body(out, sizeof(out), "Please \"refresh\" \\now\n", "MuseGadget-Disp-D0851C\"",
                               "node:1.2_x\"}");
    CHECK(n == strlen(out));
    CHECK(!strcmp(out, "{\"node_id\":\"node:1.2_x\\\"}\",\"message\":\"Please \\\"refresh\\\" \\\\now (gadget: "
                       "MuseGadget-Disp-D0851C)\",\"output_modality\":\"text\"}"));
    // Any language: UTF-8 goes as it is.
    n = dw_refresh_body(out, sizeof(out), "\xe4\xbb\x8a\xe6\x97\xa5\xe3\x81\xae\xe7\x94\xbb\xe5\x83\x8f", "g", "n");
    CHECK(n && strstr(out, "\"message\":\"\xe4\xbb\x8a\xe6\x97\xa5\xe3\x81\xae\xe7\x94\xbb\xe5\x83\x8f (gadget: g)\""));
    // The longest prompt, all quotes, fits the firmware's buffer; one byte
    // more isn't cut short: no request.
    char long_prompt[DW_REFRESH_PROMPT_MAX + 2];
    memset(long_prompt, '"', DW_REFRESH_PROMPT_MAX);
    long_prompt[DW_REFRESH_PROMPT_MAX] = '\0';
    char quoted_node[DW_NODE_ID_MAX + 1];
    memset(quoted_node, '"', DW_NODE_ID_MAX);
    quoted_node[DW_NODE_ID_MAX] = '\0';
    CHECK(dw_refresh_body(out2, DW_REFRESH_PROMPT_MAX * 2 + DW_NODE_ID_MAX * 6 + 160, long_prompt,
                          "MuseGadget-Disp-D0851C", quoted_node) > 0);
    long_prompt[DW_REFRESH_PROMPT_MAX] = 'x';
    long_prompt[DW_REFRESH_PROMPT_MAX + 1] = '\0';
    CHECK(dw_refresh_body(out2, sizeof(out2), long_prompt, "g", "n") == 0);
    CHECK(dw_refresh_body(out, 20, "x", "y", "z") == 0);
    n = dw_refresh_body(out, sizeof(out), "x", NULL, "node1");
    CHECK(n && strstr(out, "(gadget: this one)"));
    CHECK(dw_refresh_body(out, sizeof(out), "x", "y", NULL) == 0);
    CHECK(dw_refresh_body(out, sizeof(out), "x", "y", "") == 0);
    // The node id as stored: a "+" (a product prefix may have one) and a
    // control byte kept, escaped; one too long sends nothing, never cut.
    n = dw_refresh_body(out, sizeof(out), "x", "y", "acme+1:\x01");
    CHECK(n && strstr(out, "\"node_id\":\"acme+1:\\u0001\""));
    char long_node[DW_NODE_ID_MAX + 2];
    memset(long_node, 'a', DW_NODE_ID_MAX + 1);
    long_node[DW_NODE_ID_MAX + 1] = '\0';
    CHECK(dw_refresh_body(out2, sizeof(out2), "x", "y", long_node) == 0);
    long_node[DW_NODE_ID_MAX] = '\0';
    CHECK(dw_refresh_body(out2, sizeof(out2), "x", "y", long_node) > 0);
}





static void test_refresh_answer(void) {
    CHECK(dw_refresh_answer(200) == DW_REFRESH_TAKEN);
    CHECK(dw_refresh_answer(303) == DW_REFRESH_TAKEN);   // not followed: may have been done
    CHECK(dw_refresh_answer(503) == DW_REFRESH_TAKEN);   // a gateway's: Muse may go on
    CHECK(dw_refresh_answer(-1) == DW_REFRESH_TAKEN);    // a break after it went out
    CHECK(dw_refresh_answer(400) == DW_REFRESH_GIVE_UP);
    CHECK(dw_refresh_answer(429) == DW_REFRESH_GIVE_UP);
    CHECK(dw_refresh_answer(DW_REQ_NO_SESSION) == DW_REFRESH_GIVE_UP);
    // Refused: the refresh's waits end, the button's time stays.
    dw_awake_t a;
    time_t noon = local(2026, 12, 1, 12, 0, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, noon, true, 0);
    dw_awake_refresh(&a, &POLICY, 0);
    dw_awake_refresh_dropped(&a);
    CHECK(!may_sleep(&a, &POLICY, 299999, noon + 299));
    CHECK(may_sleep(&a, &POLICY, 300000, noon + 300));
}

static void test_refresh_requests(void) {
    dw_refresh_t r;
    uint32_t p;
    // One request per press: sent once there's a session, then waited on.
    dw_refresh_init(&r, &POLICY, false, 0);
    CHECK(dw_refresh_claim(&r, 0) == 0);
    CHECK(dw_refresh_tap(&r, &POLICY, false, 1000) == DW_TAP_NEW);
    p = dw_refresh_claim(&r, 1000);
    CHECK(p == 1 && dw_refresh_claim(&r, 1000) == 0);
    CHECK(dw_refresh_sent(&r, &POLICY, p, DW_SEND_LATER, 1000, 1) == DW_SENT_NONE);   // no session yet
    p = dw_refresh_claim(&r, 2000);
    CHECK(p == 1);
    CHECK(dw_refresh_tap(&r, &POLICY, false, 2100) == DW_TAP_ASKED);   // during the send: joins it
    CHECK(dw_refresh_sent(&r, &POLICY, p, DW_SEND_QUEUED, 2200, 10) == DW_SENT_FIRST);
    CHECK(dw_refresh_tap(&r, &POLICY, false, 3000) == DW_TAP_ASKED);   // Muse has it: no second
    CHECK(dw_refresh_on_answer(&r, p, 200) == DW_REFRESH_TAKEN);
    CHECK(!dw_refresh_drawn(&r, 10));   // began at the send or before: not its
    CHECK(dw_refresh_drawn(&r, 11));
    CHECK(!dw_refresh_drawn(&r, 12));   // done already
    CHECK(dw_refresh_tap(&r, &POLICY, false, 4000) == DW_TAP_NEW);    // done: a new request
    CHECK(r.press == 2 && dw_refresh_claim(&r, 4000) == 2);
    // Refused: done, nothing resent; a press asks again.
    dw_refresh_sent(&r, &POLICY, 2, DW_SEND_QUEUED, 4000, 20);
    CHECK(dw_refresh_on_answer(&r, 2, 429) == DW_REFRESH_GIVE_UP);
    CHECK(dw_refresh_claim(&r, 5000) == 0);
    CHECK(dw_refresh_on_answer(&r, 2, 503) == DW_REFRESH_STALE);
    CHECK(dw_refresh_tap(&r, &POLICY, false, 6000) == DW_TAP_NEW && r.press == 3);
    // Couldn't be opened or queued, or can never be sent: done.
    p = dw_refresh_claim(&r, 6000);
    CHECK(dw_refresh_sent(&r, &POLICY, p, DW_SEND_FAILED, 6000, 30) == DW_SENT_GIVE_UP);
    CHECK(dw_refresh_claim(&r, 6100) == 0);
    dw_refresh_tap(&r, &POLICY, false, 7000);
    p = dw_refresh_claim(&r, 7000);
    CHECK(dw_refresh_sent(&r, &POLICY, p, DW_SEND_NEVER, 7000, 40) == DW_SENT_GIVE_UP);
    // Sent, no image in its wait: a tap after it is new.
    dw_refresh_init(&r, &POLICY, false, 0);
    dw_refresh_tap(&r, &POLICY, false, 0);
    p = dw_refresh_claim(&r, 0);
    dw_refresh_sent(&r, &POLICY, p, DW_SEND_QUEUED, 0, 1);
    CHECK(dw_refresh_tap(&r, &POLICY, false, 599999) == DW_TAP_ASKED);
    CHECK(dw_refresh_tap(&r, &POLICY, false, 600000) == DW_TAP_NEW && r.press == 2);
    // Never sent in its wait (offline): not sent later; a tap meanwhile
    // renews that one request's wait.
    dw_refresh_init(&r, &POLICY, false, 0);
    dw_refresh_tap(&r, &POLICY, false, 0);
    CHECK(dw_refresh_tap(&r, &POLICY, false, 599000) == DW_TAP_NEW && r.press == 1);
    CHECK(dw_refresh_claim(&r, 1198999) == 1);
    dw_refresh_sent(&r, &POLICY, 1, DW_SEND_LATER, 1198999, 1);
    CHECK(dw_refresh_claim(&r, 1199000) == 0 && r.done);
    // Woken by the button: that press is the request; its release (held at
    // the button task's start) is no second one, even once it's done.
    dw_refresh_init(&r, &POLICY, true, 0);
    p = dw_refresh_claim(&r, 0);
    CHECK(p == 1);
    CHECK(dw_refresh_tap(&r, &POLICY, true, 1050) == DW_TAP_WAKE_PRESS);
    dw_refresh_sent(&r, &POLICY, p, DW_SEND_QUEUED, 1100, 1);
    dw_refresh_drawn(&r, 2);
    CHECK(dw_refresh_tap(&r, &POLICY, true, 1300) == DW_TAP_WAKE_PRESS);
    CHECK(dw_refresh_tap(&r, &POLICY, false, 1400) == DW_TAP_NEW);
    // Not woken by the button: a press held from the boot is a request.
    dw_refresh_init(&r, &POLICY, false, 0);
    CHECK(dw_refresh_tap(&r, &POLICY, true, 500) == DW_TAP_NEW);
}

static void test_chat(void) {
    dw_chat_t c = {0};
    uint32_t press;
    int status;
    // Its first final answer only (a 100 isn't); its end closes it.
    uint32_t g1 = dw_chat_start(&c, 1);
    CHECK(c.open && !dw_chat_answer(&c, &press, &status));
    dw_chat_event(&c, g1, 100, false);
    CHECK(!dw_chat_answer(&c, &press, &status));
    dw_chat_event(&c, g1, 200, false);
    dw_chat_event(&c, g1, -1, true);
    CHECK(!c.open && dw_chat_answer(&c, &press, &status) && press == 1 && status == 200);
    CHECK(!dw_chat_answer(&c, &press, &status));
    // Cancelled (its callback may not come): closed, and a late one ignored.
    uint32_t g2 = dw_chat_start(&c, 2);
    dw_chat_closed(&c, g2);
    CHECK(!c.open);
    dw_chat_event(&c, g2, 400, true);
    CHECK(!dw_chat_answer(&c, &press, &status));
    uint32_t g3 = dw_chat_start(&c, 3);
    dw_chat_event(&c, g1, 503, true);   // an earlier request's
    CHECK(c.open && !dw_chat_answer(&c, &press, &status));
    dw_chat_closed(&c, g1);             // not the current one: nothing
    CHECK(c.open && c.gen == g3);
}

static void test_awake_long_window(void) {
    // A 06:00-10:00 window: a scheduled wake at 06:00 waits the full four hours.
    dw_policy_t p = POLICY;
    p.window_start_min = 6 * 60;
    p.window_end_min = 10 * 60;
    dw_awake_t a;
    dw_awake_begin(&a, &p, DW_WAKE_SCHEDULE, 0, local(2026, 12, 1, 6, 0, 0), true, 0);
    CHECK(a.deadline_ms == 4LL * 3600 * 1000);
    dw_awake_begin(&a, &p, DW_WAKE_SCHEDULE, 0, local(2026, 12, 1, 9, 0, 0), true, 0);
    CHECK(a.deadline_ms == 3600LL * 1000);

    // A 00:00-23:00 window: at 21:00 tomorrow's start is three hours off, but
    // today's window is open, so the wake isn't an early one.
    p.window_start_min = 0;
    p.window_end_min = 23 * 60;
    CHECK(!dw_woke_early_for(local(2026, 12, 1, 21, 0, 0), &p, 120));
    CHECK(dw_woke_early_for(local(2026, 12, 1, 23, 30, 0), &p, 120));
    // The default window: early before it, not inside it.
    CHECK(dw_woke_early_for(local(2026, 12, 1, 6, 0, 0), &POLICY, 120));
    CHECK(!dw_woke_early_for(local(2026, 12, 1, 6, 50, 0), &POLICY, 120));
}

// A retained RTC that drifted across the window's start: a draw made before
// SNTP is dated again on the corrected clock.
static void test_awake_drift(void) {
    dw_awake_t a;
    // The RTC says 06:43 at the draw, really 06:48: the morning's image after all.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, local(2026, 12, 1, 6, 41, 0), true, 0);
    dw_awake_drawn(&a, &POLICY, 120000, local(2026, 12, 1, 6, 43, 0));
    CHECK(a.want_draw);
    dw_awake_clock_set(&a, &POLICY, 130000, local(2026, 12, 1, 6, 48, 10));
    CHECK(a.last_draw == local(2026, 12, 1, 6, 48, 0));
    CHECK(!a.want_draw);
    CHECK(a.deadline_ms == 180000);
    CHECK(may_sleep(&a, &POLICY, 180000, local(2026, 12, 1, 6, 49, 0)));

    // The RTC says 06:47 at the draw, really 06:42: not the morning's image,
    // so the wait for it goes on to the window's end.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, local(2026, 12, 1, 6, 45, 0), true, 0);
    dw_awake_drawn(&a, &POLICY, 120000, local(2026, 12, 1, 6, 47, 0));
    CHECK(!a.want_draw);
    dw_awake_clock_set(&a, &POLICY, 130000, local(2026, 12, 1, 6, 42, 10));
    CHECK(a.last_draw == local(2026, 12, 1, 6, 42, 0));
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == 130000 + (int64_t)(37 * 60 + 50) * 1000);
    // Once SNTP has set the clock, a draw is dated on it alone.
    dw_awake_drawn(&a, &POLICY, 400000, local(2026, 12, 1, 6, 46, 40));
    CHECK(a.draw_ms == 0);
    CHECK(!a.want_draw);
    CHECK(a.deadline_ms == 460000);

    // A button wake on a drifted RTC: the draw is placed on the corrected clock too.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, local(2026, 12, 1, 12, 0, 0), true, 0);
    dw_awake_drawn(&a, &POLICY, 10000, local(2026, 12, 1, 12, 0, 10));
    dw_awake_clock_set(&a, &POLICY, 20000, local(2026, 12, 1, 12, 5, 20));
    CHECK(a.last_draw == local(2026, 12, 1, 12, 5, 10));
}

// A retained draw time across a sleep, and a timer wake in a window that
// already has its image.
static void test_awake_retained(void) {
    dw_awake_t a;
    // A button wake on an RTC that says 06:47 when it's 06:40: SNTP dates the
    // draw back to 06:40, and that time is what the sleep keeps.
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, local(2026, 12, 1, 6, 46, 0), true, 0);
    dw_awake_drawn(&a, &POLICY, 60000, local(2026, 12, 1, 6, 47, 0));
    dw_awake_clock_set(&a, &POLICY, 70000, local(2026, 12, 1, 6, 40, 10));
    time_t kept = a.last_draw;
    CHECK(kept == local(2026, 12, 1, 6, 40, 0));
    // The wake at the window's start: that picture isn't today's.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, local(2026, 12, 1, 6, 45, 0), true, kept);
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == 35 * 60 * 1000);

    // A timer wake at 06:50 when the window's image came at 06:48: it
    // doesn't wait (nor take the fallback).
    time_t served = local(2026, 12, 1, 6, 48, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, local(2026, 12, 1, 6, 50, 0), true, served);
    CHECK(!a.want_draw);
    CHECK(a.deadline_ms == 0);
    CHECK(may_sleep(&a, &POLICY, 0, local(2026, 12, 1, 6, 50, 0)));
    // The same, with the clock known only once SNTP answers.
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, 0, false, served);
    CHECK(a.deadline_ms == 2400 * 1000);
    dw_awake_clock_set(&a, &POLICY, 5000, local(2026, 12, 1, 6, 50, 0));
    CHECK(!a.want_draw);
    CHECK(a.deadline_ms == 5000);
    // A command still keeps it its minute.
    dw_awake_command(&a, &POLICY, 6000);
    CHECK(!may_sleep(&a, &POLICY, 65999, local(2026, 12, 1, 6, 51, 0)));
    CHECK(may_sleep(&a, &POLICY, 66000, local(2026, 12, 1, 6, 51, 1)));
}

// A button's time that runs out just before the window: the board stays up
// into it rather than set a sleep the window's start would cut short.
static void test_awake_near_window(void) {
    dw_awake_t a;
    // A button at 06:39:15: its five minutes end at 06:44:15, 45 s before
    // the window. It stays up into the window, and through it.
    time_t t = local(2026, 12, 1, 6, 39, 15);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, t, true, 0);
    CHECK(!a.want_draw);
    CHECK(!may_sleep(&a, &POLICY, 300000, t + 300));
    CHECK(a.want_draw);
    CHECK(a.deadline_ms == 300000 + (int64_t)(35 * 60 + 45) * 1000);
    // At 06:38 its time ends two minutes before the window: it sleeps.
    t = local(2026, 12, 1, 6, 38, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_BUTTON, 0, t, true, 0);
    CHECK(may_sleep(&a, &POLICY, 300000, t + 300));
}

// Only an image whose rows and refresh the status screen left alone counts.
static void test_draw_track(void) {
    dw_draw_t d = {0};
    dw_draw_rows(&d);
    CHECK(dw_draw_finish(&d, true, true) == 1);
    dw_draw_rows(&d);
    CHECK(dw_draw_finish(&d, true, false) == -1);
    // The status screen mid-download: later rows don't bring it back.
    dw_draw_rows(&d);
    dw_draw_replaced(&d);
    dw_draw_rows(&d);
    CHECK(dw_draw_finish(&d, true, true) == 0);
    // Mid-refresh (rows done, the refresh not yet): still not counted.
    dw_draw_rows(&d);
    dw_draw_replaced(&d);
    CHECK(dw_draw_finish(&d, true, true) == 0);
    // The status screen between two images doesn't count against the next.
    dw_draw_replaced(&d);
    dw_draw_rows(&d);
    CHECK(dw_draw_finish(&d, true, true) == 1);
    // No refresh at all: nothing to count, and the next starts clean.
    dw_draw_rows(&d);
    CHECK(dw_draw_finish(&d, false, false) == 0);
    CHECK(!d.pending && !d.spoiled);
}

// The server's Date: a fallback for SNTP, and a check on it.
static void test_server_clock(void) {
    time_t srv = local(2026, 12, 1, 6, 50, 0);
    // None came: never.
    CHECK(!dw_use_server_clock(false, 0, 0, 120000, 60000, 600));
    // No SNTP yet: only once Wi-Fi has been up the grace.
    CHECK(!dw_use_server_clock(false, 0, srv, -1, 60000, 600));
    CHECK(!dw_use_server_clock(false, 0, srv, 59999, 60000, 600));
    CHECK(dw_use_server_clock(false, 0, srv, 60000, 60000, 600));
    // SNTP's clock within the tolerance stands; further either way, not.
    CHECK(!dw_use_server_clock(true, srv + 600, srv, 0, 60000, 600));
    CHECK(!dw_use_server_clock(true, srv - 600, srv, 0, 60000, 600));
    CHECK(dw_use_server_clock(true, srv + 601, srv, 0, 60000, 600));
    CHECK(dw_use_server_clock(true, srv - 3600, srv, 0, 60000, 600));
}

// The schedule's clock is the server's Date, else the clock slept with (when
// a Date had set it) and the time since; nothing else, so SNTP never decides.
static void test_schedule_clock(void) {
    time_t srv = local(2026, 12, 1, 6, 50, 0), slept = local(2026, 12, 1, 6, 44, 0);
    CHECK(dw_schedule_clock(0, 0, 90) == 0);           // neither: no clock (the no-clock budget)
    CHECK(dw_schedule_clock(0, slept, 90) == slept + 90);
    CHECK(dw_schedule_clock(srv, slept, 90) == srv);    // a Date wins over the clock slept with
    CHECK(dw_schedule_clock(srv, 0, 0) == srv);
}

// A timer wake's image, then a broken download's rows over it: the window
// waits for an image again until its end, not the minute after the first.
static void test_awake_image_gone_reopens(void) {
    dw_awake_t a;
    time_t t0650 = local(2026, 12, 1, 6, 50, 0);
    dw_awake_begin(&a, &POLICY, DW_WAKE_SCHEDULE, 0, t0650, true, 0);
    dw_awake_clock_set(&a, &POLICY, 0, t0650);
    dw_awake_drawn(&a, &POLICY, 1000, t0650 + 1);
    CHECK(!a.want_draw && a.deadline_ms <= 1000 + POLICY.after_draw_s * 1000);
    dw_awake_image_gone(&a, &POLICY, 5000, t0650 + 5, true);
    CHECK(a.want_draw && a.last_draw == 0);
    CHECK(a.deadline_ms == 5000 + (int64_t)(local(2026, 12, 1, 7, 20, 0) - (t0650 + 5)) * 1000);
    // Without a clock, only the marks go.
    dw_awake_t b;
    dw_awake_begin(&b, &POLICY, DW_WAKE_SCHEDULE, 0, t0650, true, 0);
    dw_awake_clock_set(&b, &POLICY, 0, t0650);
    dw_awake_drawn(&b, &POLICY, 1000, t0650 + 1);
    int64_t deadline = b.deadline_ms;
    dw_awake_image_gone(&b, &POLICY, 5000, 0, false);
    CHECK(!b.want_draw && b.deadline_ms == deadline && b.last_draw == 0);
}

int main(void) {
    setenv("TZ", "PST8PDT,M3.2.0,M11.1.0", 1);
    tzset();
    test_seconds_until();
    test_window();
    test_early();
    test_sleep_seconds();
    test_awake_schedule();
    test_awake_button();
    test_awake_long_window();
    test_awake_timer_past_midnight();
    test_awake_press_into_window();
    test_awake_clockless_draw();
    test_debounce();
    test_awake_image_gone();
    test_awake_near_window();
    test_draw_track();
    test_server_clock();
    test_schedule_clock();
    test_awake_image_gone_reopens();
    test_awake_drift();
    test_awake_retained();
    test_awake_refresh();
    test_body();
    test_refresh_answer();
    test_refresh_requests();
    test_chat();
    if (s_failures) {
        fprintf(stderr, "%d failure(s)\n", s_failures);
        return 1;
    }
    printf("ok\n");
    return 0;
}

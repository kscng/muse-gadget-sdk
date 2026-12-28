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

// The daily wake's decisions (daily_wake.h), with no ESP-IDF in them so the
// host tests can run them: when the next morning window starts, how long a
// boot stays awake, and whether a scheduled wake came too early. Local time
// follows the process's TZ (setenv + tzset), so daylight saving moves the
// window with the clock.

#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <time.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    DW_WAKE_POWER_ON = 0,   // power-on, reset, flash or crash: not from the daily sleep
    DW_WAKE_SCHEDULE,       // the timer: the morning window, or a re-sleep after an early wake
    DW_WAKE_BUTTON,         // one of the wake buttons
} dw_wake_t;

// Seconds from `now` to the next local `minute_of_day` (0-1439), always in
// (0, ~25 h]: a time already passed today, or this very second, is tomorrow's.
// -1 if the local time can't be worked out.
int64_t dw_seconds_until(time_t now, int minute_of_day);

// Whether local `now` is inside [start_min, end_min), on the same day (the
// window may not cross midnight).
bool dw_in_window(time_t now, int start_min, int end_min);

// A scheduled wake that the slow clock brought in more than `slack_s` early:
// the window starts within `max_early_s`. Such a wake goes back to sleep until
// the window itself.
bool dw_woke_early(time_t now, int start_min, int slack_s, int max_early_s);

// How long to sleep from `now` so the board wakes no later than the next
// `start_min`: the gap less a margin for the RTC's drift (`drift_pct` of the
// gap, at least `min_margin_s`), never under `min_sleep_s`. Without a wall
// clock, `retry_s`.
int64_t dw_sleep_seconds(time_t now, bool clock_known, int start_min, int drift_pct, int min_margin_s,
                         int min_sleep_s, int retry_s);

// The awake budget.
typedef struct {
    int window_start_min;      // the morning window, local minutes after midnight
    int window_end_min;        // when a wake waiting for the image gives up
    int early_max_s;           // a scheduled wake this far before the window waits through it
    int button_awake_s;        // a button wake, a restart, or a press while awake
    int after_draw_s;          // after the image a wake was waiting for is drawn
    int refresh_wait_s;        // a refresh request: how long to wait for Muse's image
    int after_command_s;       // after Muse sends any command
    int schedule_fallback_s;   // a scheduled wake with no wall clock
    int near_window_s;         // a window opening this soon is waited for awake (a shorter sleep can't be set)
} dw_policy_t;

// dw_woke_early() for the policy's window, and never while it is open.
bool dw_woke_early_for(time_t now, const dw_policy_t *p, int slack_s);

typedef struct {
    dw_wake_t why;
    int64_t deadline_ms;       // uptime (ms): the window's wait (or a draw's minute) until then
    int64_t user_until_ms;     // uptime (ms): a button or a restart keeps it up until then
    int64_t command_until_ms;  // uptime (ms): Muse's last command keeps it up until then
    time_t last_draw;          // wall clock of the last image drawn (kept through the sleep), 0 none
    int64_t draw_ms;           // uptime (ms) of a draw made before the server's Date set the clock, 0 none
    bool want_draw;            // a draw ends the window's wait early
    bool synced;               // the server's Date has set the clock this wake (before, a retained one may drift)
    int64_t send_until_ms;     // uptime (ms): a refresh request not yet sent keeps the board up until then (draws don't end it)
    int64_t refresh_until_ms;  // uptime (ms): a refresh request waits for its image until then (any draw ends it)
} dw_awake_t;

// A button's debounced level. Start with since_ms = -1 and down = the level
// it starts at (held, for the press that woke the board).
typedef struct {
    bool down;
    int64_t since_ms;   // uptime (ms) of the first sample at the other level, -1 none
} dw_button_t;
// One sample of the button: true when it is a press, the new level having
// held for at least `debounce_ms` from its first sample (so a lone glitch
// never counts, however long apart the samples are).
bool dw_debounce(dw_button_t *b, bool down, int64_t now_ms, int debounce_ms);

// The budget a boot starts with. A scheduled wake waits for the window's
// image; a button wake or a restart gets button_awake_s, and also waits
// through the window if it's open or opens before then. `last_draw`: when the
// last image was drawn (0 unknown); a window that already has its image
// isn't waited for again.
void dw_awake_begin(dw_awake_t *a, const dw_policy_t *p, dw_wake_t why, int64_t now_ms, time_t wall,
                    bool clock_known, time_t last_draw);
// A button press while awake: button_awake_s more, whatever the window does.
void dw_awake_press(dw_awake_t *a, const dw_policy_t *p, int64_t now_ms);
// The refresh's image was drawn at uptime `drawn_ms` (dw_refresh_drawn() or
// DW_REFRESH_DONE said so, with dw_refresh_t's drawn_ms): a minute from then.
void dw_awake_refresh_drawn(dw_awake_t *a, const dw_policy_t *p, int64_t drawn_ms);
// No image is coming for the refresh: its waits end (a button's time stays).
void dw_awake_refresh_dropped(dw_awake_t *a);
// A refresh request (CONFIG_HOMEHUB_DAILY_WAKE_REFRESH): a press that also
// stays up to refresh_wait_s to send it (draws don't end that).
void dw_awake_refresh(dw_awake_t *a, const dw_policy_t *p, int64_t now_ms);
// The request went out (the tunnel was up at last): up to refresh_wait_s from
// now for its image.
void dw_awake_refresh_sent(dw_awake_t *a, const dw_policy_t *p, int64_t now_ms);
// A command from Muse: it is using the board, so stay a little longer.
void dw_awake_command(dw_awake_t *a, const dw_policy_t *p, int64_t now_ms);
// An image drawn at `wall` (0 if the clock isn't known): if the wake was
// waiting for the window's image and this is it (inside the window, or no
// clock to tell), the wake ends soon after (never before a button's time is
// up). A draw before the window doesn't end the wait.
void dw_awake_drawn(dw_awake_t *a, const dw_policy_t *p, int64_t now_ms, time_t wall);
// The server's Date has set the wall clock: a draw made before it is dated again on this
// clock (a retained RTC drifts), then a scheduled wake waits until the
// window's end (a late one, the fallback), and any other wake does too if the
// window is open or opens before it would end. dw_awake_begin() does the same
// with a retained clock, as a first guess.
void dw_awake_clock_set(dw_awake_t *a, const dw_policy_t *p, int64_t now_ms, time_t wall);
// Whether every reason to stay up has run out. With the clock known (`wall`),
// a window that is open, or opens within near_window_s, and has no image yet
// is a reason too: a press can carry a wake into it after
// dw_awake_clock_set() last looked, and a sleep shorter than that can't be
// set.
bool dw_awake_may_sleep(dw_awake_t *a, const dw_policy_t *p, int64_t now_ms, time_t wall, bool clock_known);
// The image went (the status screen, or a broken download's rows over it):
// no window counts as having it, and with the clock (`wall`) known, the
// window open now waits for one again.
void dw_awake_image_gone(dw_awake_t *a, const dw_policy_t *p, int64_t now_ms, time_t wall, bool clock_known);
// Whether no button, restart or command is keeping it up (an early wake may
// then go straight back to sleep).
bool dw_awake_quiet(const dw_awake_t *a, int64_t now_ms);

// Whether the server's clock (`server`, from the Date of an answer over
// HTTPS; 0 none) should set the board's (`clock`): before SNTP has (`synced`),
// once it has been silent `grace_ms` since Wi-Fi came up (`wifi_ms` ago, -1
// not up); after, when SNTP's is more than `tolerance_s` from it.
bool dw_use_server_clock(bool synced, time_t clock, time_t server, int64_t wifi_ms, int64_t grace_ms,
                         int tolerance_s);

// The schedule's clock: the server's Date now (`server`, from an answer over
// HTTPS and the time since; 0 none yet), else the clock the board slept with
// (`slept_with`, at this boot, if a Date had set it; 0 none) and `since_s`
// since the boot; 0 with neither. SNTP's never counts: an unauthenticated
// answer could end the morning's wait or set the next sleep.
time_t dw_schedule_clock(time_t server, time_t slept_with, int64_t since_s);

// Which image refresh may count as the morning's: one whose rows and refresh
// the status screen didn't interrupt. epaper_status.c keeps one, under its lock.
typedef struct {
    bool pending;   // rows of an image arrived, and its refresh hasn't finished
    bool spoiled;   // the status screen took the panel while it was pending
} dw_draw_t;
// An image's rows (or a grayscale image's start) arrived.
void dw_draw_rows(dw_draw_t *d);
// The status screen replaced the image: a pending one no longer counts, even
// if its later rows bring it back.
void dw_draw_replaced(dw_draw_t *d);
// The image's refresh finished: 1 shown, -1 the refresh failed, 0 nothing to
// count (no refresh, or the status screen interrupted it). Starts afresh.
int dw_draw_finish(dw_draw_t *d, bool refreshed, bool ok);

// The chat request a refresh sends Muse (POST /chat/stream): `prompt` plus
// the gadget's name, as JSON, the shape of the picture test's
// (session_image_core.c), with the node id exactly as stored (escaped). 0 if
// it doesn't fit, the prompt is longer than DW_REFRESH_PROMPT_MAX, or the
// node id is empty or longer than DW_NODE_ID_MAX. The node id and the
// prompt are JSON-escaped, never rewritten (don't clean a node id first: it
// would name another gadget); the gadget's name, only a label in the
// message, keeps letters, digits, '-', '_' and spaces.
size_t dw_refresh_body(char *out, size_t cap, const char *prompt, const char *gadget_name, const char *node_id);
// The longest prompt dw_refresh_body() sends, in bytes.
#define DW_REFRESH_PROMPT_MAX 400
// The longest node id it sends: a longer one sends nothing (never cut).
#define DW_NODE_ID_MAX 64

// A refresh request, one per press, never sent twice: a second could make a
// second image. Refused (4xx, or a BLE session that never came,
// DW_REQ_NO_SESSION) ends its wait; any other answer, a 5xx or a break after it
// went out included, waits for the image. A press asks again.
#define DW_REQ_NO_SESSION (-3)   // NOISE_CTRL_REQ_NO_SESSION
typedef enum { DW_REFRESH_TAKEN, DW_REFRESH_GIVE_UP, DW_REFRESH_STALE } dw_refresh_answer_t;
dw_refresh_answer_t dw_refresh_answer(int status);

typedef struct {
    uint32_t press;         // presses so far this boot; the latest is the one that counts (0 none)
    bool woke_by_press;     // the press that woke the board was the first
    bool pending;           // its request waits to be sent
    bool sending;           // being sent now (claimed)
    bool sent;              // it went out
    bool done;              // its image came, it was refused, or it can't be sent
    uint64_t sent_order;    // when it went out, on the caller's count of sends and download starts
    int64_t expires_ms;     // uptime: unsent, given up then; sent, its image's wait ends then
} dw_refresh_t;
void dw_refresh_init(dw_refresh_t *r, const dw_policy_t *p, bool woke_by_press, int64_t now_ms);
// A tap (the button task's short press): DW_TAP_WAKE_PRESS for the release of
// the press that woke the board (`held_at_start`, button_press_held_at_start());
// DW_TAP_ASKED while Muse has the request and its image hasn't come (no
// second); else DW_TAP_NEW, a request to send (a new one, or the unsent one
// with its wait renewed).
typedef enum { DW_TAP_NEW, DW_TAP_ASKED, DW_TAP_WAKE_PRESS } dw_tap_t;
dw_tap_t dw_refresh_tap(dw_refresh_t *r, const dw_policy_t *p, bool held_at_start, int64_t now_ms);
// The press whose request to send now (0 none), taken off the queue: one not
// sent in its wait isn't sent later.
uint32_t dw_refresh_claim(dw_refresh_t *r, int64_t now_ms);
typedef enum {
    DW_SEND_LATER,    // no session or node id yet: queued again
    DW_SEND_QUEUED,   // it went out
    DW_SEND_FAILED,   // it couldn't be opened or queued
    DW_SEND_NEVER,    // it can never be sent as it is
} dw_send_t;
// DW_SENT_FIRST: it went out (the image's wait starts); DW_SENT_GIVE_UP: it
// couldn't (no image coming); else DW_SENT_NONE. `order`: the send's place
// among download starts (dw_refresh_drawn()).
typedef enum { DW_SENT_NONE, DW_SENT_FIRST, DW_SENT_GIVE_UP } dw_sent_t;
dw_sent_t dw_refresh_sent(dw_refresh_t *r, const dw_policy_t *p, uint32_t press, dw_send_t result, int64_t now_ms,
                          uint64_t order);
// Muse's answer to `press`'s request: DW_REFRESH_STALE if a newer press has
// come or it's done; else dw_refresh_answer()'s.
dw_refresh_answer_t dw_refresh_on_answer(dw_refresh_t *r, uint32_t press, int status);
// An image whose download began at `began_order` was drawn: true if it began
// after the request went out (its image: done). Any image Muse draws then
// answers it: the request asks for today's image.
bool dw_refresh_drawn(dw_refresh_t *r, uint64_t began_order);

// The request on the wire, one at a time: its generation (the callback's
// context, so a late callback from an earlier one is ignored), whether it's
// open, and its first final answer. Kept under one lock by the caller.
typedef struct {
    uint32_t gen;
    uint32_t press;
    uint32_t answered_gen;
    int status;   // its first final answer (a 1xx isn't), 0 none yet
    bool open;
} dw_chat_t;
uint32_t dw_chat_start(dw_chat_t *c, uint32_t press);
void dw_chat_event(dw_chat_t *c, uint32_t gen, int status, bool end);
// Request `gen` was cancelled (its callback may not come): closed, ignored.
void dw_chat_closed(dw_chat_t *c, uint32_t gen);
bool dw_chat_answer(dw_chat_t *c, uint32_t *press, int *status);

#ifdef __cplusplus
}
#endif

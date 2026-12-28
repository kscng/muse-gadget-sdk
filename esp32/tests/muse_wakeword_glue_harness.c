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

/* The wake task's side of a wake (components/muse/muse_wakeword_glue.c, the whole unmodified translation unit) with
 * the real session core, against fakes for the input queue, the screen state and the runner: what a wake asks for,
 * driven a chunk at a time as wake_task() does (apply_requests(), then the chunk's tick). The voice task's side of a
 * call the wake asked for is muse_ptt_voice_harness.c's (350-356). */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <muse_wakeword_glue_fakes.h>   /* the staged copy the stub headers include (test_muse_wakeword.py) */
#include "muse_wakeword_glue.c"

/* The input queue: what the glue posted (a hands-free note's synthetic edges). */
static muse_input_event_t posted[64];
static int posted_n;
BaseType_t xQueueSend(QueueHandle_t q, const void *item, TickType_t t)
{
    (void)q;
    (void)t;
    assert(posted_n < 64);
    memcpy(&posted[posted_n++], item, sizeof(muse_input_event_t));
    return pdTRUE;
}
uint32_t muse_input_call_epoch(void) { return 1; }

/* Asks for a call: the wake's own (with its disable generation), and the plain one, which carries none. */
static bool locked;
static int wake_calls, plain_calls, keypads;
static uint32_t wake_call_gen;
bool muse_input_call_wake(uint32_t disables)
{
    if (locked) {
        ++keypads;   /* "Unlock to call" */
        return false;
    }
    ++wake_calls;
    wake_call_gen = disables;
    return true;
}
bool muse_input_call(void)
{
    if (locked) {
        ++keypads;
        return false;
    }
    ++plain_calls;
    return true;
}

/* The screen's state, as far as the glue sets it. */
static char caption[96];
static bool prompt_shown;   /* "HEY MUSE HEARD - SPEAK NOW": the wake's note prompt */
static muse_mode_t mode = MUSE_MODE_IDLE;
void muse_state_set_asleep(bool asleep) { (void)asleep; }
void muse_state_nudge(void) {}
void muse_state_set_mode(muse_mode_t m) { mode = m; }
muse_mode_t muse_state_mode(float *secs) { (void)secs; return mode; }
static void set_caption(const char *fmt, va_list ap)
{
    vsnprintf(caption, sizeof(caption), fmt, ap);
    prompt_shown |= !strcmp(caption, "HEY MUSE HEARD - SPEAK NOW");
}
void muse_state_set_caption(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    set_caption(fmt, ap);
    va_end(ap);
}
uint32_t muse_state_set_caption_owned(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    set_caption(fmt, ap);
    va_end(ap);
    return 1;
}
static bool saved_on;
bool muse_settings_wakeword_on(void) { return saved_on; }
void muse_settings_set_wakeword_on(bool on) { saved_on = on; }
void muse_voice_seed_preroll(const int16_t *pcm, size_t frames) { (void)pcm; (void)frames; }
bool muse_voice_resting(void) { return false; }
static int64_t now_us;
int64_t esp_timer_get_time(void) { return now_us; }

/* The runner: the event each chunk's inference gives. */
static ww_event_t next_event;
ww_runner_t *ww_runner_create(const ww_config_t *cfg) { (void)cfg; return NULL; }
void ww_runner_destroy(ww_runner_t *r) { (void)r; }
void ww_runner_reset(ww_runner_t *r) { (void)r; }
ww_event_t ww_runner_feed(ww_runner_t *r, const int16_t *pcm, size_t frames)
{
    (void)r;
    (void)pcm;
    (void)frames;
    ww_event_t ev = next_event;
    next_event = WW_EVENT_NONE;
    return ev;
}
void ww_runner_set_listening(ww_runner_t *r, bool on) { (void)r; (void)on; }
void ww_runner_set_suppressed(ww_runner_t *r, bool on) { (void)r; (void)on; }
bool ww_runner_ok(ww_runner_t *r) { (void)r; return true; }

/* Only muse_wakeword_init() (not run here) and the tap use these. */
void *heap_caps_malloc(size_t n, unsigned caps) { (void)caps; return malloc(n); }
StreamBufferHandle_t xStreamBufferCreateWithCaps(size_t n, size_t trigger, unsigned caps)
{
    (void)n; (void)trigger; (void)caps;
    return NULL;
}
void vStreamBufferDeleteWithCaps(StreamBufferHandle_t b) { (void)b; }
size_t xStreamBufferSpacesAvailable(StreamBufferHandle_t b) { (void)b; return 0; }
size_t xStreamBufferSend(StreamBufferHandle_t b, const void *p, size_t n, TickType_t t)
{
    (void)b; (void)p; (void)t;
    return n;
}
size_t xStreamBufferReceive(StreamBufferHandle_t b, void *p, size_t n, TickType_t t)
{
    (void)b; (void)p; (void)n; (void)t;
    return 0;
}
BaseType_t xStreamBufferReset(StreamBufferHandle_t b) { (void)b; return pdTRUE; }
BaseType_t xTaskCreatePinnedToCoreWithCaps(void (*fn)(void *), const char *name, uint32_t stack, void *arg,
                                           UBaseType_t prio, TaskHandle_t *task, BaseType_t core, unsigned caps)
{
    (void)fn; (void)name; (void)stack; (void)arg; (void)prio; (void)task; (void)core; (void)caps;
    return pdFAIL;
}

static int fake_runner, fake_tap;

/* As muse_wakeword_init() leaves it, listening on, without its task. */
static void start(void)
{
    static int16_t pre[PRE_FRAMES], snap[PRE_FRAMES];
    static muse_ww_chunk_t hist[MUSE_WAKEWORD_BACKLOG_CHUNKS];
    s_queue = (QueueHandle_t)&posted;
    s_tap = (StreamBufferHandle_t)&fake_tap;
    s_runner = (ww_runner_t *)&fake_runner;
    s_snap = snap;
    muse_ww_ring_init(&s_pre, pre, PRE_FRAMES);
    muse_ww_history_init(&s_hist, hist, MUSE_WAKEWORD_BACKLOG_CHUNKS);
    muse_wakeword_config_t cfg = {
        .start_timeout_chunks = muse_wakeword_ms_to_chunks(CONFIG_MUSE_WAKEWORD_START_TIMEOUT_MS),
        .end_silence_chunks = muse_wakeword_ms_to_chunks(CONFIG_MUSE_WAKEWORD_END_SILENCE_MS),
        .max_capture_chunks = muse_wakeword_ms_to_chunks(CONFIG_MUSE_WAKEWORD_MAX_CAPTURE_MS),
        .energy_endpointing = true,
    };
    muse_wakeword_core_init(&s_core, &cfg);
    s_enabled = s_applied_enabled = saved_on = true;
    s_started = true;
}

/* One chunk through the wake task's loop body: its tick, after the requests applied at the loop's top. */
static void chunk(ww_event_t ev, bool voiced)
{
    static muse_ww_chunk_t item;
    for (size_t i = 0; i < MUSE_AUDIO_CHUNK; i++) {
        item.pcm[i] = voiced ? (int16_t)((i & 1) ? 4000 : -4000) : 0;
    }
    item.seq = s_have_seq ? s_last_seq + 1 : 0;
    s_have_seq = true;
    muse_ww_ring_push(&s_pre, item.pcm, MUSE_AUDIO_CHUNK);
    s_last_seq = item.seq;
    next_event = ev;
    muse_wakeword_input_t in = next_input(item.pcm);
    tick(&in);
    now_us += 20000;
}

static int synthetic_downs(void)
{
    int n = 0;
    for (int i = 0; i < posted_n; i++) {
        n += posted[i].synthetic && posted[i].type == MUSE_PTT_DOWN;
    }
    return n;
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    int scenario = atoi(argv[1]);
    start();
#if CONFIG_MUSE_WAKEWORD_STARTS_CALL
    if (scenario == 1) {
        /* A wake with listening on asks for the call with the disable generation it was heard in: still wanted,
         * until listening is turned off (and wanted no more even once it's back on). Nothing is captured. */
        apply_requests();
        chunk(WW_EVENT_WAKE, false);
        assert(!plain_calls && wake_calls == 1);
        assert(muse_wakeword_turn_wanted(wake_call_gen));
        muse_wakeword_set_enabled(false);
        assert(!muse_wakeword_turn_wanted(wake_call_gen));
        muse_wakeword_set_enabled(true);
        assert(!muse_wakeword_turn_wanted(wake_call_gen));
        assert(!posted_n && muse_wakeword_core_state(&s_core) == MUSE_WW_IDLE && !prompt_shown);
        return 0;
    }
    if (scenario == 2) {
        /* Listening turned off (another task) after the loop applied its requests, while the chunk is read and
         * inferred: the wake that chunk gives, with the core still told it's enabled, asks for nothing. */
        apply_requests();
        muse_wakeword_set_enabled(false);
        chunk(WW_EVENT_WAKE, false);
        assert(!plain_calls && !wake_calls && !posted_n && !prompt_shown);
        for (int i = 0; i < 10; i++) {   /* and nothing after, speech or not */
            apply_requests();
            chunk(i ? WW_EVENT_SPEECH_START : WW_EVENT_WAKE, true);
        }
        assert(!plain_calls && !wake_calls && !posted_n && !prompt_shown);
        return 0;
    }
    if (scenario == 3) {
        /* A locked gadget: the wake opens the keypad ("Unlock to call") and starts nothing, no note either, however
         * much speech follows. */
        locked = true;
        apply_requests();
        chunk(WW_EVENT_WAKE, false);
        for (int i = 0; i < 40; i++) {
            apply_requests();
            chunk(i < 30 ? WW_EVENT_SPEECH_START : WW_EVENT_NONE, i < 30);
        }
        assert(keypads == 1 && !wake_calls && !plain_calls);
        assert(!synthetic_downs() && !posted_n && !prompt_shown && muse_wakeword_core_state(&s_core) == MUSE_WW_IDLE);
        return 0;
    }
#else
    if (scenario == 4) {
        /* Without the option a wake is a voice note, as before: armed, then the speech that follows opens it with a
         * synthetic press of the wake's disable generation. */
        apply_requests();
        chunk(WW_EVENT_WAKE, false);
        assert(prompt_shown && !posted_n);
        apply_requests();
        chunk(WW_EVENT_SPEECH_START, true);
        assert(!wake_calls && !plain_calls && synthetic_downs() == 1 && muse_wakeword_turn_wanted(posted[0].disables));
        return 0;
    }
#endif
    fprintf(stderr, "no scenario %d in this build\n", scenario);
    return 2;
}

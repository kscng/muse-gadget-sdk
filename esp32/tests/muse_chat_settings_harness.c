/* Copyright (c) Meta Platforms, Inc. and affiliates.
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at http://www.apache.org/licenses/LICENSE-2.0
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
/* The real settings store's Settings > Chat (tests/test_muse_side_chat.py): ids read from flash are checked before
 * they reach a request body, the session's replacement of a deleted side chat takes effect at once and is stored on a
 * task of its own (the session's stack is in PSRAM: no flash write there), and an owner change drops the side chats. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "esp_log.h"
/* Retain log-tag references when compiling the settings source with host stubs. */
#undef ESP_LOGI
#undef ESP_LOGW
#define ESP_LOGI(tag, ...) ((void)(tag))
#define ESP_LOGW(tag, ...) ((void)(tag))
#include "muse_settings.c"

#ifndef ESP_ERR_NVS_INVALID_LENGTH
#define ESP_ERR_NVS_INVALID_LENGTH 0x110c
#endif

/* NVS's string keys: what a set wrote, and what a commit made stick (what a restart reads). */
struct key { const char *name; char set[80], flash[80]; bool is_set, in_flash; };
static struct key keys[] = { { .name = "chat_sid" }, { .name = "side_sid" } };
static bool session_task;   /* running on the voice session's task, whose stack is in PSRAM */
static int session_writes;  /* NVS writes made there */
static struct key *find(const char *name)
{
    for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); i++) {
        if (!strcmp(keys[i].name, name)) return &keys[i];
    }
    return NULL;
}
static void flash_holds(const char *name, const char *v)
{
    struct key *k = find(name);
    strcpy(k->flash, v);
    strcpy(k->set, v);
    k->in_flash = k->is_set = true;
}
static void flash_wipe(void)
{
    for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); i++) keys[i].is_set = keys[i].in_flash = false;
}
static const char *flash(const char *name)
{
    struct key *k = find(name);
    return k->in_flash ? k->flash : NULL;
}
esp_err_t nvs_flash_init(void) { return ESP_OK; }
esp_err_t nvs_flash_erase(void) { assert(!"must preserve existing settings"); return ESP_FAIL; }
esp_err_t nvs_open(const char *ns, nvs_open_mode_t mode, nvs_handle_t *h)
{
    assert(!strcmp(ns, "muse") && mode == NVS_READWRITE);
    *h = 1;
    return ESP_OK;
}
/* No other key is stored: each reads as missing, its default. */
esp_err_t nvs_get_u8(nvs_handle_t h, const char *key, uint8_t *v) { (void)h; (void)key; (void)v; return ESP_ERR_NVS_NOT_FOUND; }
esp_err_t nvs_get_u16(nvs_handle_t h, const char *key, uint16_t *v)
{
    (void)h; (void)key; (void)v;
    return ESP_ERR_NVS_NOT_FOUND;
}
/* As ESP-IDF's: a value longer than the buffer is an error, and nothing is written. */
esp_err_t nvs_get_str(nvs_handle_t h, const char *name, char *v, size_t *n)
{
    (void)h;
    struct key *k = find(name);
    if (!k || !k->in_flash) return ESP_ERR_NVS_NOT_FOUND;
    if (strlen(k->flash) + 1 > *n) return ESP_ERR_NVS_INVALID_LENGTH;
    strcpy(v, k->flash);
    *n = strlen(k->flash) + 1;
    return ESP_OK;
}
esp_err_t nvs_set_u8(nvs_handle_t h, const char *key, uint8_t v)
{
    (void)h; (void)key; (void)v;
    assert(!"no other key");
    return ESP_FAIL;
}
esp_err_t nvs_set_str(nvs_handle_t h, const char *name, const char *v)
{
    (void)h;
    session_writes += session_task;
    struct key *k = find(name);
    assert(k && strlen(v) < sizeof(k->set));
    strcpy(k->set, v);
    k->is_set = true;
    return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t h)
{
    (void)h;
    session_writes += session_task;
    for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); i++) {
        if (keys[i].is_set) {
            strcpy(keys[i].flash, keys[i].set);
            keys[i].in_flash = true;
        }
    }
    return ESP_OK;
}
esp_err_t nvs_erase_key(nvs_handle_t h, const char *key) { (void)h; (void)key; return ESP_ERR_NVS_NOT_FOUND; }
const char *esp_err_to_name(esp_err_t e) { (void)e; return "error"; }
SemaphoreHandle_t xSemaphoreCreateMutex(void) { return (void *)1; }
BaseType_t xSemaphoreTake(SemaphoreHandle_t h, TickType_t wait) { (void)wait; assert(h == (void *)1); return pdTRUE; }
BaseType_t xSemaphoreGive(SemaphoreHandle_t h) { assert(h == (void *)1); return pdTRUE; }

/* Tasks: started, then run when the test lets them (as FreeRTOS would once the session's task waits). */
static void (*task_fn)(void *);
static void *task_arg;
static int tasks_started, tasks_deleted;
static bool task_fails;   /* the next start fails (no internal RAM for its stack) */
BaseType_t xTaskCreate(void (*fn)(void *), const char *name, unsigned stack, void *arg, unsigned prio, TaskHandle_t *t)
{
    (void)name; (void)stack; (void)prio; (void)t;
    if (task_fails) {
        task_fails = false;
        return 0;
    }
    assert(!task_fn);   /* one store task at a time */
    task_fn = fn;
    task_arg = arg;
    tasks_started++;
    return pdPASS;
}
void vTaskDelete(TaskHandle_t t) { assert(!t); tasks_deleted++; }
static void run_task(void)
{
    void (*fn)(void *) = task_fn;
    assert(fn);
    task_fn = NULL;
    fn(task_arg);
}

static char chosen[MUSE_CHAT_SESSION_MAX + 1], side[MUSE_CHAT_SESSION_MAX + 1];
static void read_back(void)
{
    muse_settings_chat_session(chosen, sizeof(chosen));
    muse_settings_side_chat(side, sizeof(side));
}
/* A restart with flash as it is. */
static void restart(void)
{
    assert(muse_settings_init() == ESP_OK);
    read_back();
}

/* The session's replacement of a deleted side chat, on its own task. */
static bool replace(const char *was, const char *id)
{
    session_task = true;
    bool r = muse_settings_replace_chat_session(was, id);
    session_task = false;
    return r;
}

/* Ids read from flash: only letters, digits and dashes reach a request body; one that isn't is the main chat. */
static void loaded_ids_checked(void)
{
    flash_holds("chat_sid", "x\",\"node_id\":\"other");
    flash_holds("side_sid", "side-1");
    restart();
    assert(!strcmp(chosen, "") && !strcmp(side, "side-1"));
    flash_wipe();
    flash_holds("chat_sid", "side-2");
    flash_holds("side_sid", "not an id");
    restart();
    assert(!strcmp(chosen, "side-2") && !strcmp(side, "side-2"));   /* a side chat chosen is the one to go back to */
    flash_holds("chat_sid", "0123456789012345678901234567890123456");   /* 37: too long */
    flash_holds("side_sid", "side-3");
    restart();
    assert(!strcmp(chosen, "") && !strcmp(side, "side-3"));
}

/* Settings > Chat's own choice (the UI's task) is stored before it returns; one that isn't an id is refused. */
static void chosen_in_settings(void)
{
    restart();
    assert(!muse_settings_set_chat_session("a b") && !muse_settings_set_chat_session("q\"x"));
    assert(muse_settings_set_chat_session("side-4"));
    read_back();
    assert(!strcmp(chosen, "side-4") && !strcmp(side, "side-4"));
    assert(!strcmp(flash("chat_sid"), "side-4") && !strcmp(flash("side_sid"), "side-4"));
    assert(muse_settings_set_chat_session(""));
    read_back();
    assert(!strcmp(chosen, "") && !strcmp(side, "side-4") && !strcmp(flash("chat_sid"), ""));
}

/* Muse refused side-4 (deleted): the session's replacement takes effect at once, writes nothing on its task, and a
 * task of its own stores it, so a restart keeps it. */
static void replaced_off_the_sessions_task(void)
{
    restart();
    assert(muse_settings_set_chat_session("side-4"));
    assert(replace("side-4", "fresh-1"));
    read_back();
    assert(!strcmp(chosen, "fresh-1") && !strcmp(side, "fresh-1"));
    assert(session_writes == 0 && tasks_started == 1 && !strcmp(flash("chat_sid"), "side-4"));
    run_task();
    assert(session_writes == 0 && tasks_deleted == 1);
    assert(!strcmp(flash("chat_sid"), "fresh-1") && !strcmp(flash("side_sid"), "fresh-1"));
    restart();
    assert(!strcmp(chosen, "fresh-1"));
}

/* Another chat chosen meanwhile stays: nothing replaced, nothing started. */
static void a_choice_meanwhile_stays(void)
{
    restart();
    assert(muse_settings_set_chat_session("side-5"));
    assert(!replace("side-4", "fresh-2"));
    read_back();
    assert(!strcmp(chosen, "side-5") && tasks_started == 0 && session_writes == 0);
    assert(!replace("side-5", "not an id") && !replace("side-5", ""));
}

/* Two replacements and a choice in the Settings before the store runs: one task, and the last choice is kept. */
static void the_last_choice_is_kept(void)
{
    restart();
    assert(muse_settings_set_chat_session("fresh-1"));
    assert(replace("fresh-1", "fresh-3") && replace("fresh-3", "fresh-4"));
    assert(tasks_started == 1 && session_writes == 0);
    assert(muse_settings_set_chat_session(""));
    run_task();
    assert(!strcmp(flash("chat_sid"), "") && !strcmp(flash("side_sid"), "fresh-4"));
    restart();
    assert(!strcmp(chosen, "") && !strcmp(side, "fresh-4"));
}

/* No task to store it: this boot goes to the new chat, and the next replacement tries a task again. */
static void no_task(void)
{
    restart();
    assert(muse_settings_set_chat_session("fresh-4"));
    task_fails = true;
    assert(replace("fresh-4", "fresh-5"));
    read_back();
    assert(!strcmp(chosen, "fresh-5") && !strcmp(flash("chat_sid"), "fresh-4") && session_writes == 0);
    assert(replace("fresh-5", "fresh-6") && tasks_started == 1);
    run_task();
    assert(!strcmp(flash("chat_sid"), "fresh-6") && session_writes == 0);
}

/* An owner change: the last owner's side chats go at once; turns go to the main chat. */
static void owner_change(void)
{
    restart();
    assert(muse_settings_set_chat_session("side-6"));
    muse_settings_forget_owner();
    read_back();
    assert(!strcmp(chosen, "") && !strcmp(side, ""));
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    switch (atoi(argv[1])) {
    case 0: loaded_ids_checked(); break;
    case 1: chosen_in_settings(); break;
    case 2: replaced_off_the_sessions_task(); break;
    case 3: a_choice_meanwhile_stays(); break;
    case 4: the_last_choice_is_kept(); break;
    case 5: no_task(); break;
    case 6: owner_change(); break;
    default: assert(!"no such mode");
    }
    puts("ok");
    return 0;
}

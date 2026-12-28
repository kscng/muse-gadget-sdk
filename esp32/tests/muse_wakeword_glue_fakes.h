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

/* What muse_wakeword_glue.c takes from ESP-IDF, FreeRTOS and the rest of Muse, for muse_wakeword_glue_harness.c:
 * every header it includes but its own, muse_input.h and the wake word core's is staged as this one
 * (test_muse_wakeword.py). */
#pragma once

#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "sdkconfig.h"

typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_NOT_SUPPORTED 0x106

#define ESP_LOGI(tag, ...) ((void)(tag))
#define ESP_LOGW(tag, ...) ((void)(tag))
#define ESP_LOGE(tag, ...) ((void)(tag))

typedef int BaseType_t;
typedef unsigned UBaseType_t;
typedef uint32_t TickType_t;
#define pdTRUE 1
#define pdFALSE 0
#define pdPASS 1
#define pdFAIL 0
#define pdMS_TO_TICKS(ms) ((TickType_t)(ms))
typedef void *QueueHandle_t;
typedef void *TaskHandle_t;
typedef void *StreamBufferHandle_t;
BaseType_t xQueueSend(QueueHandle_t q, const void *item, TickType_t t);
StreamBufferHandle_t xStreamBufferCreateWithCaps(size_t n, size_t trigger, unsigned caps);
void vStreamBufferDeleteWithCaps(StreamBufferHandle_t b);
size_t xStreamBufferSpacesAvailable(StreamBufferHandle_t b);
size_t xStreamBufferSend(StreamBufferHandle_t b, const void *p, size_t n, TickType_t t);
size_t xStreamBufferReceive(StreamBufferHandle_t b, void *p, size_t n, TickType_t t);
BaseType_t xStreamBufferReset(StreamBufferHandle_t b);
BaseType_t xTaskCreatePinnedToCoreWithCaps(void (*fn)(void *), const char *name, uint32_t stack, void *arg,
                                           UBaseType_t prio, TaskHandle_t *task, BaseType_t core, unsigned caps);

#define MALLOC_CAP_SPIRAM (1u << 10)
#define MALLOC_CAP_8BIT (1u << 2)
#define MALLOC_CAP_INTERNAL (1u << 11)
void *heap_caps_malloc(size_t n, unsigned caps);
int64_t esp_timer_get_time(void);

/* muse_audio.h, muse_mem.h */
#define MUSE_AUDIO_RATE 16000
#define MUSE_AUDIO_CHUNK 320
#define MUSE_BIG_CAPS (MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT)
#define MUSE_AUDIO_CORE 1

/* muse_state.h */
typedef enum { MUSE_MODE_IDLE, MUSE_MODE_LISTENING, MUSE_MODE_THINKING, MUSE_MODE_SPEAKING } muse_mode_t;
void muse_state_set_asleep(bool asleep);
void muse_state_nudge(void);
void muse_state_set_mode(muse_mode_t m);
muse_mode_t muse_state_mode(float *secs_in_mode);
void muse_state_set_caption(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
uint32_t muse_state_set_caption_owned(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

/* muse_settings.h, muse_voice.h */
bool muse_settings_wakeword_on(void);
void muse_settings_set_wakeword_on(bool on);
void muse_voice_seed_preroll(const int16_t *pcm, size_t frames);
bool muse_voice_resting(void);

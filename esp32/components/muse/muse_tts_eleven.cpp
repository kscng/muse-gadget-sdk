/* ElevenLabs speech for Muse's replies (muse_tts.h).
 *
 * One task does the HTTPS request and appends the MP3 (22 kHz, 32 kbps) to the request's own buffer, which the voice
 * session reads as it grows. Each request has its own buffer, so a cancelled one's bytes are never played. */
#include <atomic>
#include <memory>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "sdkconfig.h"
#include "cJSON.h"
#include "esp_crt_bundle.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/idf_additions.h"
#include "freertos/queue.h"
#include "freertos/task.h"

#include "muse_tts.h"
#include "muse_tts_eleven.h"
#if CONFIG_MUSE_ELEVENLABS_EMOTION
#include "muse_head_tone.h"
#endif

static const char *TAG = "tts_eleven";
static const char KEY[] = CONFIG_MUSE_ELEVENLABS_API_KEY;

#define MP3_CAP (512 * 1024)   /* two minutes of speech at 32 kbps */

namespace {
struct job_t {
    char *text = nullptr;
    uint8_t *mp3 = nullptr;
    size_t pos = 0;                  /* the session task's */
    std::atomic<size_t> len{0};      /* written by the fetch task */
    std::atomic<muse_tts_state_t> state{MUSE_TTS_RUNNING};
    std::atomic<bool> cancelled{false};
    uint8_t emotion = 0;
    ~job_t()
    {
        free(text);
        free(mp3);
    }
};
typedef std::shared_ptr<job_t> job_ref;
}

static job_ref s_job;          /* the session task's */
static uint8_t s_emotion;
static QueueHandle_t s_queue;  /* of job_ref * */

void muse_tts_eleven_emotion(uint8_t emotion)
{
    s_emotion = emotion;
}

/* One request. *retry is set when trying again could help: ElevenLabs busy (429, 5xx) or the connection dropped. */
static bool attempt(job_t &job, const char *url, const char *body, bool *retry)
{
    *retry = false;
    esp_http_client_config_t cfg = {};
    cfg.url = url;
    cfg.method = HTTP_METHOD_POST;
    cfg.timeout_ms = 12000;
    cfg.crt_bundle_attach = esp_crt_bundle_attach;
    esp_http_client_handle_t h = esp_http_client_init(&cfg);
    if (!h) {
        return false;
    }
    bool ok = false;
    int blen = (int)strlen(body);
    esp_http_client_set_header(h, "xi-api-key", KEY);
    esp_http_client_set_header(h, "Content-Type", "application/json");
    if (esp_http_client_open(h, blen) == ESP_OK && esp_http_client_write(h, body, blen) == blen &&
        esp_http_client_fetch_headers(h) >= 0) {
        int status = esp_http_client_get_status_code(h);
        if (status == 200) {
            int n = 0;
            size_t len = job.len;
            while (!job.cancelled && len < MP3_CAP &&
                   (n = esp_http_client_read(h, (char *)job.mp3 + len, MP3_CAP - len < 1024 ? MP3_CAP - len : 1024)) > 0) {
                len += n;
                job.len = len;
            }
            ok = len > 0 && n >= 0;
            *retry = len == 0;
        } else {
            ESP_LOGW(TAG, "HTTP %d", status);
            *retry = status == 429 || status >= 500;
        }
    } else {
        ESP_LOGW(TAG, "request failed, errno %d", esp_http_client_get_errno(h));
        *retry = true;
    }
    esp_http_client_cleanup(h);
    return ok;
}

static bool fetch(job_t &job)
{
    const char *text = job.text;
#if CONFIG_MUSE_ELEVENLABS_EMOTION
    /* An audio tag in front of the text sets how it is spoken; the caption on screen is the plain text. Muse's own
     * tag wins; without one, the tone of the first sentence picks a tag. */
    static const char *const tone_tags[] = { "", "", "[sighs] ", "[curious] ", "[excited] " };   /* G_NONE .. G_BOUNCE */
    size_t cap = strlen(text) + 32;
    std::unique_ptr<char[]> tagged(new char[cap]);
    if (job.emotion > 0) {
        snprintf(tagged.get(), cap, "[%s] %s", muse_emotion_name(job.emotion), text);
    } else {
        uint8_t tone = muse_head_tone(text);
        snprintf(tagged.get(), cap, "%s%s", tone < sizeof(tone_tags) / sizeof(tone_tags[0]) ? tone_tags[tone] : "", text);
    }
    text = tagged.get();
#endif
    cJSON *j = cJSON_CreateObject();
    cJSON_AddStringToObject(j, "text", text);
    cJSON_AddStringToObject(j, "model_id", CONFIG_MUSE_ELEVENLABS_MODEL);
    char *body = cJSON_PrintUnformatted(j);
    cJSON_Delete(j);
    if (!body) {
        return false;
    }
    char url[192];
    snprintf(url, sizeof(url), "https://api.elevenlabs.io/v1/text-to-speech/%s?output_format=mp3_22050_32",
             CONFIG_MUSE_ELEVENLABS_VOICE_ID);
    /* ElevenLabs answers 429 when it's busy; a short wait and another go usually gets through. */
    bool ok = false, retry = false;
    for (int n = 1; n <= 3 && !job.cancelled; n++) {
        ok = attempt(job, url, body, &retry);
        if (ok || !retry) {
            break;
        }
        ESP_LOGW(TAG, "try %d failed, %s", n, n < 3 ? "retrying" : "giving up");
        if (n < 3) {
            vTaskDelay(pdMS_TO_TICKS(1500 * n));
        }
    }
    cJSON_free(body);
    return ok;
}

static void fetch_task(void *)
{
    for (;;) {
        job_ref *ref;
        if (xQueueReceive(s_queue, &ref, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        job_t &job = **ref;
        if (!job.cancelled) {
            job.state = fetch(job) ? MUSE_TTS_DONE : MUSE_TTS_FAILED;
        }
        delete ref;
    }
}

static void cancel(void)
{
    if (s_job) {
        s_job->cancelled = true;
        s_job.reset();
    }
}

static bool start(const char *text)
{
    cancel();
    job_ref job = std::make_shared<job_t>();
    job->emotion = s_emotion;
    job->text = strdup(text);
    job->mp3 = static_cast<uint8_t *>(heap_caps_malloc(MP3_CAP, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (!job->text || !job->mp3) {
        return false;
    }
    job_ref *ref = new job_ref(job);
    if (xQueueSend(s_queue, &ref, 0) != pdTRUE) {
        delete ref;
        return false;
    }
    s_job = job;
    return true;
}

static size_t read_mp3(uint8_t *buf, size_t len)
{
    if (!s_job) {
        return 0;
    }
    size_t have = s_job->len - s_job->pos;
    size_t n = have < len ? have : len;
    memcpy(buf, s_job->mp3 + s_job->pos, n);
    s_job->pos += n;
    return n;
}

static muse_tts_state_t state(void)
{
    return s_job ? s_job->state.load() : MUSE_TTS_IDLE;
}

void muse_tts_eleven_register(void)
{
    static const muse_tts_provider_t provider = { start, read_mp3, state, cancel };
    if (sizeof(KEY) <= 1 || s_queue) {
        return;
    }
    /* ponytail: one task, so a new reply waits for a cancelled one's connect (12 s at most) */
    s_queue = xQueueCreate(4, sizeof(job_ref *));
    if (!s_queue || xTaskCreatePinnedToCoreWithCaps(fetch_task, "tts_eleven", 8192, NULL, 5, NULL, tskNO_AFFINITY,
                                                    MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT) != pdPASS) {
        ESP_LOGE(TAG, "no task: replies stay text");
        return;
    }
    muse_tts_set_provider(&provider);
}

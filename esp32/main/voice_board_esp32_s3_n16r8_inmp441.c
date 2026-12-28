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
 * ESP32-S3-WROOM-1 N16R8 dev board (DevKitC-1 style, 16 MB quad flash,
 * 8 MB octal PSRAM) with an INMP441 I2S microphone module wired on, and no
 * speaker. The BOOT button (GPIO0) is push-to-talk and the onboard WS2812
 * shows the status; both are handled by the light profile, not here. This
 * file only supplies the microphone half of voice_board.h.
 *
 * Wiring (pins are Kconfig options, defaults in parentheses):
 *   INMP441 SCK -> GPIO4  (CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_BCLK_GPIO)
 *   INMP441 WS  -> GPIO5  (CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_WS_GPIO)
 *   INMP441 SD  -> GPIO6  (CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_SD_GPIO)
 *   INMP441 L/R -> GND    (left slot, the one read below)
 *   INMP441 VDD -> 3V3, GND -> GND
 * GPIO4-6 are plain header pins: not strapping pins (0, 3, 45, 46), not
 * native USB (19, 20), not the flash/PSRAM lines (26-37 on an R8 module),
 * not UART0 (43, 44, the USB-UART bridge console) and not the status LED
 * (GPIO48; see the overlay).
 *
 * The I2S setup follows the Guition JC3248W535 board's added-INMP441 path
 * (components/muse/boards/board_guition_jc3248w535.c): the ESP32-S3 is the
 * clock master at 16 kHz, Philips slots, 16-bit samples in 32-bit slots
 * (64 clocks a frame, which an INMP441 needs; each sample is the slot's top
 * 16 bits), stereo with the mic in the left slot. The DC-offset removal and
 * the roughly 30 dB of gain are from there too: an INMP441 is about
 * -26 dBFS at 94 dB SPL, and the processed channels the other voice boards
 * hand over are far hotter than the raw mic.
 */
#include "voice_board.h"

#include "driver/i2s_std.h"
#include "esp_check.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"

#if !CONFIG_HOMEHUB_VOICE_BOARD_ESP32_S3_N16R8_INMP441
#error "voice_board_esp32_s3_n16r8_inmp441.c requires CONFIG_HOMEHUB_VOICE_BOARD_ESP32_S3_N16R8_INMP441"
#endif

#define CHUNK 320               /* 20 ms at 16 kHz, one capture chunk */
#define MIC_GAIN 32             /* about 30 dB, as on the JC3248W535 */

static const char *TAG = "link.inmp441";
static i2s_chan_handle_t s_rx;
static bool s_mic_on;
static int32_t s_dc;            /* the slot's zero level, x256 */

void voice_board_set_volume(int percent)
{
    (void)percent;              /* no speaker */
}

bool voice_board_echo_cancelled(void)
{
    return false;               /* no speaker, so nothing to cancel */
}

bool voice_board_muted(void)
{
    return false;               /* no mute switch */
}

int voice_board_dial_steps(void)
{
    return 0;                   /* no dial */
}

void voice_board_amp(bool on)
{
    (void)on;                   /* no amplifier */
}

esp_err_t voice_board_speaker_write(const int32_t *frames, size_t count)
{
    (void)frames;
    (void)count;
    return ESP_OK;              /* no speaker: drop the reply audio */
}

esp_err_t voice_board_mic_start(void)
{
    if (!s_rx) return ESP_ERR_INVALID_STATE;
    if (s_mic_on) return ESP_OK;
    esp_err_t err = i2s_channel_enable(s_rx);
    if (err == ESP_OK) s_mic_on = true;
    return err;
}

void voice_board_mic_stop(void)
{
    if (s_mic_on) {
        i2s_channel_disable(s_rx);
        s_mic_on = false;
    }
}

size_t voice_board_mic_read(int16_t *pcm, size_t frames, int *peak)
{
    *peak = 0;
    if (!s_mic_on) return 0;
    if (frames > CHUNK) frames = CHUNK;
    static int16_t raw[CHUNK * 2];      /* stereo slots, left is the mic */
    size_t bytes = 0;
    if (i2s_channel_read(s_rx, raw, frames * 2 * sizeof(int16_t), &bytes,
                         pdMS_TO_TICKS(500)) != ESP_OK) {
        return 0;
    }
    size_t count = bytes / (2 * sizeof(int16_t));
    for (size_t i = 0; i < count; i++) {
        int32_t sample = raw[2 * i];
        /* A MEMS mic's slot has a small DC offset, which the gain would
         * turn into clipping: track the zero level and take it off first.
         * The tracker is fast (>>5, an ~80 Hz high-pass at 16 kHz) on
         * purpose: this mic's quiet-room noise is mostly sub-100 Hz
         * wander, which at >>8 kept the wake-word capture's silence
         * detector (RMS < 512 for 700 ms) from ever firing, so notes
         * ran to the 15 s limit. */
        s_dc += (sample * 256 - s_dc) >> 5;
        int32_t v = (sample - (s_dc >> 8)) * MIC_GAIN;
        pcm[i] = v > INT16_MAX ? INT16_MAX : v < INT16_MIN ? INT16_MIN : (int16_t)v;
        int magnitude = pcm[i] < 0 ? -(int)pcm[i] : pcm[i];
        if (magnitude > *peak) *peak = magnitude;
    }
    return count;
}

esp_err_t voice_board_init(void)
{
    i2s_chan_config_t chan = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    chan.dma_desc_num = 6;
    chan.dma_frame_num = CHUNK;
    ESP_RETURN_ON_ERROR(i2s_new_channel(&chan, NULL, &s_rx), TAG, "mic channel");
    i2s_std_config_t cfg = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(VOICE_MIC_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT,
                                                        I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_BCLK_GPIO,
            .ws = CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_WS_GPIO,
            .dout = I2S_GPIO_UNUSED,
            .din = CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_SD_GPIO,
        },
    };
    /* 32-bit slots (64 clocks a frame), which an INMP441 needs. */
    cfg.slot_cfg.slot_bit_width = I2S_SLOT_BIT_WIDTH_32BIT;
    cfg.slot_cfg.ws_width = 32;
    esp_err_t err = i2s_channel_init_std_mode(s_rx, &cfg);
    if (err != ESP_OK) {
        i2s_del_channel(s_rx);
        s_rx = NULL;
        ESP_LOGE(TAG, "mic i2s: %s", esp_err_to_name(err));
        return err;
    }
    ESP_LOGI(TAG, "INMP441 ready (BCLK GPIO%d, WS GPIO%d, SD GPIO%d, L/R to GND); "
                  "BOOT is push-to-talk, no speaker",
             CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_BCLK_GPIO,
             CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_WS_GPIO,
             CONFIG_HOMEHUB_ESP32_S3_N16R8_INMP441_SD_GPIO);
    return ESP_OK;
}

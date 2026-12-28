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
 * M5Stack Tab5: ESP32-P4 (16 MB flash, 32 MB PSRAM) with a 5" 720x1280
 * MIPI-DSI panel, ES8388 speaker codec, ES7210 dual-mic AEC front end, an
 * NP-F550 battery (IP2326 charger, INA226 gauge), and an ESP32-C6-MINI-1U
 * for Wi-Fi and BLE over SDIO (ESP-Hosted). The panel ships in three
 * revisions (ILI9881C + GT911, ST7123 TDDI, ST7121 TDDI); Espressif's BSP
 * (espressif/m5stack_tab5) probes the touch controller at boot and picks
 * the panel driver, DPI timings and touch driver to match (the GT911's, or
 * esp_lcd_touch_st7123 for both ST712x parts), so this board drives the
 * display through the BSP's low-level handles, reads touch through the
 * BSP's touch handle and runs LVGL through esp_lv_adapter, as the Waveshare
 * P4 3.5 board does.
 *
 * The panel is portrait-native; the UI runs landscape (1280x720) through
 * the adapter's 90-degree rotation. There is no talk key: the power
 * button belongs to the board's PMS150G power MCU, so talking and pairing
 * confirmation are on-screen (touch_talk). BOOT (GPIO35) is the SAFE-mode
 * key.
 *
 * Board control lines live on two PI4IOE5V6408 expanders: 0x43 (speaker
 * amp P1, LCD enable P4, touch enable P5) and 0x44 (C6 3V3 rail P0, USB
 * 5V P3, power-off pulse P4, quick-charge P5 active low, charge status
 * P6, charge enable P7). Pin facts: the BSP's m5stack_tab5.h, M5Stack's
 * Tab5 documentation, and the espp Tab5 component. The touch range, the
 * ST7123's reads and the charge state from the gauge's current follow
 * M5Stack's own code (M5GFX's Touch_ST7123 and board_detect, M5Unified's
 * Power_Class).
 */
#include "bsp/esp-bsp.h"
#include "bsp/display.h"
#include "bsp/touch.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "esp_check.h"
#include "esp_io_expander.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_io_interface.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_touch.h"
#include "esp_idf_version.h"
#include "esp_log.h"
#include "esp_private/startup_internal.h"
#include "esp_timer.h"
#include "esp_lv_adapter.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "muse_adapter_draw.h"
#include "muse_audio.h"
#include "muse_board.h"
#include "muse_lcd_touch_report.h"
#include "muse_mem.h"
#include "muse_press_order.h"
#include "muse_touch_cache.h"

static const char *TAG = "board";

#define TAB5_W 1280     /* the UI's landscape width; the panel is 720x1280 */
#define TAB5_H 720
#define BOOT_GPIO GPIO_NUM_35
#define BACKLIGHT_GPIO GPIO_NUM_22

/* The second expander (0x44): the C6 rail, charging and power-off. Its P6,
 * the IP2326's status line, goes unread: it marks only the trickle and
 * constant-current stages (M5Unified), so the gauge's current tells charging. */
#define EXP1_CHARGE_EN IO_EXPANDER_PIN_NUM_7
#define EXP1_QUICK_CHARGE IO_EXPANDER_PIN_NUM_5
#define EXP1_POWER_OFF IO_EXPANDER_PIN_NUM_4

/* INA226 battery gauge on the internal I2C bus, 5 mOhm shunt. */
#define INA226_ADDR 0x41
#define INA226_REG_CONFIG 0x00
#define INA226_REG_BUS_V 0x02
#define INA226_REG_CURRENT 0x04
#define INA226_REG_CAL 0x05
/* AVG 16, 1.1 ms conversions, shunt+bus continuous (bit 14 kept set). */
#define INA226_CONFIG 0x4527
/* CAL for a 100 uA current LSB across 5 mOhm: 0.00512 / (0.0001 * 0.005). */
#define INA226_CAL 10240
/* Under this the bus reads no 2S pack: the bay is empty. */
#define TAB5_PACK_MV 4000
/* The pack's current, either way, under which it neither charges nor
 * discharges (M5Unified's 10 mA), in Muse's 100 uA. */
#define TAB5_IDLE_100UA 100

static i2c_master_dev_handle_t s_ina226;
static esp_lcd_panel_handle_t s_panel;
static int s_brightness;

static esp_err_t ina226_write(uint8_t reg, uint16_t val)
{
    uint8_t buf[3] = { reg, (uint8_t)(val >> 8), (uint8_t)val };
    return i2c_master_transmit(s_ina226, buf, sizeof(buf), 100);
}

static esp_err_t ina226_read(uint8_t reg, uint16_t *val)
{
    uint8_t buf[2];
    ESP_RETURN_ON_ERROR(i2c_master_transmit_receive(s_ina226, &reg, 1, buf, sizeof(buf), 100), TAG, "ina226 read");
    *val = ((uint16_t)buf[0] << 8) | buf[1];
    return ESP_OK;
}

/* Bus voltage in mV, or -1 when the gauge doesn't answer. */
static int ina226_bus_mv(void)
{
    uint16_t raw;
    if (!s_ina226 || ina226_read(INA226_REG_BUS_V, &raw) != ESP_OK) {
        return -1;
    }
    return (int)raw * 5 / 4;    /* 1.25 mV per LSB */
}

/* The gauge set up, or no gauge at all: one whose setup failed reads no
 * calibrated current, so it gives no readings. */
static esp_err_t ina226_init(void)
{
    const i2c_device_config_t dev_cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = INA226_ADDR,
        .scl_speed_hz = 400000,
    };
    ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(bsp_i2c_get_handle(), &dev_cfg, &s_ina226), TAG, "ina226 add");
    esp_err_t err = ina226_write(INA226_REG_CONFIG, INA226_CONFIG);
    if (err == ESP_OK) {
        err = ina226_write(INA226_REG_CAL, INA226_CAL);
    }
    if (err != ESP_OK) {
        i2c_master_bus_rm_device(s_ina226);
        s_ina226 = NULL;
    }
    return err;
}

static esp_err_t exp1_set(uint32_t pin, int level)
{
    esp_io_expander_handle_t exp = bsp_io_expander1_init();
    ESP_RETURN_ON_FALSE(exp, ESP_ERR_INVALID_STATE, TAG, "expander 0x44");
    ESP_RETURN_ON_ERROR(esp_io_expander_set_dir(exp, pin, IO_EXPANDER_OUTPUT), TAG, "expander dir");
    /* PI4IOE5V6408 resets with OUT_H_IM=0xFF: without push-pull the pin
     * floats and set_level only latches a register bit (charging never
     * enabled on any host). Clear high-impedance like stock M5Unified. */
    ESP_RETURN_ON_ERROR(esp_io_expander_set_output_mode(exp, pin, IO_EXPANDER_OUTPUT_MODE_PUSH_PULL), TAG, "expander push-pull");
    return esp_io_expander_set_level(exp, pin, level);
}

/* The C6's 3V3 rail is gated by expander 0x44 and its output state does
 * not survive power loss, but Wi-Fi/BLE bring-up (ESP-Hosted) runs before
 * board init. Power the rail early, before app_main, so the coprocessor
 * is up when the host looks for it. */
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0)
ESP_SYSTEM_INIT_FN(tab5_c6_rail_early, CORE, BIT(0), 120)
#else
ESP_SYSTEM_INIT_FN(tab5_c6_rail_early, BIT(0), 120)
#endif
{
    bsp_i2c_init();
    bsp_io_expander_init();
    bsp_io_expander1_init();
    bsp_feature_enable(BSP_FEATURE_WIFI, true);
    return ESP_OK;
}

static esp_err_t init(void)
{
    ESP_RETURN_ON_ERROR(bsp_i2c_init(), TAG, "i2c init");
    ESP_RETURN_ON_FALSE(bsp_io_expander_init(), ESP_ERR_INVALID_STATE, TAG, "expander 0x43");
    ESP_RETURN_ON_FALSE(bsp_io_expander1_init(), ESP_ERR_INVALID_STATE, TAG, "expander 0x44");

    /* The C6 rail was powered early (tab5_c6_rail_early); keep its EN
     * (GPIO15) parked high. ESP-Hosted pulses the slave reset itself. */
    ESP_RETURN_ON_ERROR(bsp_feature_enable(BSP_FEATURE_WIFI, true), TAG, "C6 power");
    gpio_config_t rst_cfg = {
        .pin_bit_mask = 1ULL << 15,
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&rst_cfg);
    gpio_set_level(15, 1);

    if (ina226_init() != ESP_OK) {
        ESP_LOGW(TAG, "INA226 unavailable: no battery status");
    }
    /* Stock M5Unified leaves nCHG_QC_EN low (quick charge on); with
     * push-pull driving, QC-off makes the charger cycle. */
    esp_err_t qc = exp1_set(EXP1_QUICK_CHARGE, 0);
    /* Charging only with a pack the gauge reads, so the charger doesn't
     * retry into an empty bay; otherwise off, whatever an earlier boot left
     * (the expander keeps its outputs across a restart). CHG_EN (P7) high
     * charges, as in stock M5Unified. */
    int mv = ina226_bus_mv();
    bool charge = mv >= TAB5_PACK_MV;
    esp_err_t en = exp1_set(EXP1_CHARGE_EN, charge);
    if (qc != ESP_OK || en != ESP_OK) {
        ESP_LOGW(TAG, "charge control: quick charge %s, enable %s", esp_err_to_name(qc), esp_err_to_name(en));
    } else if (!charge) {
        ESP_LOGI(TAG, "no pack read (%d mV): charging off", mv);
    }
    return ESP_OK;
}

static bool safe_key(void)
{
    return muse_gpio_safe_key(BOOT_GPIO, true);
}

static void safe_display_off(void)
{
    muse_board_pin_hold(BACKLIGHT_GPIO, 0);
}

/*
 * Touch, through the BSP's driver for the controller it found (the GT911, or
 * esp_lcd_touch_st7123 for the ST7123 and ST7121), polled on a task of its own
 * as on the S3 1.46 and the Watcher (muse_touch_cache.h): it shares the BSP's
 * I2C bus with the codecs and the gauge, so a slow transfer never holds up
 * LVGL, whose read takes the last poll. Each poll reads the controller whether
 * or not its interrupt line is asserted, as M5GFX's Touch_ST7123 does: the
 * ST7123's line goes high between reports with a finger held, so it can't
 * tell a lift. A lift takes TP_LIFT_MS of polls that find no finger (about
 * three of the panel's 17 ms frames at the BSP's ST7123 timing): a tap is
 * reported at its length, and a held finger stays down through a poll that
 * falls between reports. The GT911's reads with no new report
 * (muse_lcd_touch_report.h) let its last report stand, except after a
 * failed read.
 */
#define TP_LIFT_MS 60      /* touch reads empty this long before the finger counts as lifted */
#define TP_POLL_MS 10      /* between touch polls while a finger is down or not yet lifted */
#define TP_IDLE_POLL_MS 20 /* and while not: at most half TP_LIFT_MS (muse_touch_cache.h) */
/* Every revision's controller reports the portrait panel: x 0-719, y 0-1279
 * (M5GFX's Tab5 touch range). */
#define TP_RAW_W 720
#define TP_RAW_H 1280
/* esp_lcd_touch_st7123 reads the controller's report count (0x0009), then that
 * many 7-byte reports into room for ten (the most the controller sends). */
#define ST7123_REG_MAX_TOUCHES 0x0009
#define ST7123_REPORTS 10

static esp_lcd_touch_handle_t s_tp;
static TaskHandle_t s_tp_task;
static portMUX_TYPE s_tp_lock = portMUX_INITIALIZER_UNLOCKED;
static esp_lcd_touch_point_data_t s_tp_point;
static muse_touch_cache_t s_tp_cache;
static bool s_tp_finger;   /* the last report's: a finger (the poll task's own) */
static bool s_tp_unsure;   /* a read failed since the last report (the poll task's own) */

/* A report count over ten is a frame the controller can't send: a failed read,
 * and its reports go unread (the driver would read them past its buffer). */
static esp_err_t (*s_tp_rx)(esp_lcd_panel_io_t *io, int lcd_cmd, void *param, size_t param_size);

static esp_err_t tp_rx_param(esp_lcd_panel_io_t *io, int lcd_cmd, void *param, size_t param_size)
{
    esp_err_t err = s_tp_rx(io, lcd_cmd, param, param_size);
    if (err == ESP_OK && lcd_cmd == ST7123_REG_MAX_TOUCHES && param_size == 1
        && *(const uint8_t *)param > ST7123_REPORTS) {
        return ESP_ERR_INVALID_RESPONSE;
    }
    return err;
}

/* The adapter turns the picture, not touch: portrait to the UI's landscape,
 * a point past the panel's edge kept on it. */
static esp_lcd_touch_point_data_t tp_landscape(esp_lcd_touch_point_data_t p)
{
    uint16_t x = p.x < TP_RAW_W ? p.x : TP_RAW_W - 1;
    uint16_t y = p.y < TP_RAW_H ? p.y : TP_RAW_H - 1;
    p.x = y;
    p.y = TP_RAW_W - 1 - x;
    return p;
}

/* One poll of the panel, made after reading seq, the prompt's showing (no
 * finger in it, none after this showing). Returns whether the finger's lift
 * needs polls close together. */
static bool tp_poll(uint32_t seq)
{
    esp_lcd_touch_point_data_t p;
    uint8_t n = 0;
    muse_lcd_report_t r = muse_lcd_touch_fetch(s_tp, &p, &n, 1);
    int64_t now = esp_timer_get_time();
    if (r == MUSE_LCD_REPORT_NEW) {
        s_tp_finger = n > 0;
        s_tp_unsure = false;
    } else if (r == MUSE_LCD_REPORT_FAILED) {
        s_tp_unsure = true;
    }
    /* Nothing new: the last report, unless a read failed since (it may have
     * taken the report that came after). */
    bool ok = r == MUSE_LCD_REPORT_NEW || (r == MUSE_LCD_REPORT_SAME && !s_tp_unsure);
    taskENTER_CRITICAL(&s_tp_lock);
    if (r == MUSE_LCD_REPORT_NEW && n) {
        s_tp_point = tp_landscape(p);
    }
    muse_touch_cache_poll(&s_tp_cache, ok, ok && s_tp_finger, now, TP_LIFT_MS, seq);
    bool held = muse_touch_cache_held(&s_tp_cache);
    taskEXIT_CRITICAL(&s_tp_lock);
    return held;
}

static void tp_task(void *arg)
{
    (void)arg;
    for (;;) {
        bool held = tp_poll(muse_link_prompt_seq());
        /* Sooner when a prompt arms and the last poll was before it (tp_read). */
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(held ? TP_POLL_MS : TP_IDLE_POLL_MS));
    }
}

static esp_err_t tp_read(esp_lcd_touch_handle_t tp, esp_lcd_touch_point_data_t *points, uint8_t *count,
                         uint8_t max_count, void *ctx)
{
    (void)tp;
    (void)ctx;
    taskENTER_CRITICAL(&s_tp_lock);
    points[0] = s_tp_point;
    *count = s_tp_cache.down && max_count;
    uint32_t up_seq = s_tp_cache.up_seq, read_seq = s_tp_cache.read_seq;
    lv_indev_t *indev = lv_indev_active();   /* LVGL's read of this panel, or NULL (the arming's) */
    bool lost = s_tp_cache.lost && indev;
    if (lost) {
        s_tp_cache.lost = false;
    }
    taskEXIT_CRITICAL(&s_tp_lock);
    if (lost) {
        lv_indev_wait_release(indev);   /* ended by failed polls: no click */
    }
    /* The last poll's, not a read now: it counts as up only after the showing read before that poll, and the touch
     * counts as read under a showing only once a poll under it has worked. */
    muse_input_touch_cached(up_seq, read_seq);
    if (read_seq != muse_link_prompt_seq() && s_tp_task) {
        xTaskNotifyGive(s_tp_task);   /* a showing since: the panel read now, by its poller */
    }
    return ESP_OK;
}

static lv_display_t *display_start(lv_indev_t **touch)
{
    esp_lv_adapter_config_t cfg = ESP_LV_ADAPTER_DEFAULT_CONFIG();
    cfg.task_core_id = MUSE_UI_CORE;
    cfg.task_priority = MUSE_UI_PRIORITY;
    cfg.task_stack_size = 32 * 1024;

    /* The BSP probes the panel revision, powers the DSI PHY and creates the
     * panel with CONFIG_BSP_LCD_DPI_BUFFER_NUMS frame buffers. 965 Mbps
     * lanes suit all three revisions (the ST7121 wants 965, not the BSP's
     * 1000 default). phy_clk_src 0 lets IDF pick the PHY reference for the
     * silicon (v1.x here), as on the Waveshare P4 4.3. */
    const bsp_display_config_t disp_cfg = {
        .dsi_bus = {
            .phy_clk_src = 0,
            .lane_bit_rate_mbps = 965,
        },
    };
    bsp_lcd_handles_t handles;
    if (esp_lv_adapter_init(&cfg) != ESP_OK || bsp_display_new_with_handles(&disp_cfg, &handles) != ESP_OK) {
        return NULL;
    }
    s_panel = handles.panel;
    if (esp_lcd_panel_disp_on_off(s_panel, true) != ESP_OK) {
        ESP_LOGE(TAG, "panel on failed");
        return NULL;
    }

    /* Landscape on a portrait panel: 90-degree rotation needs a tearing
     * mode (NONE forbids rotation) and three frame buffers. */
    esp_lv_adapter_display_config_t dc = ESP_LV_ADAPTER_DISPLAY_MIPI_DEFAULT_CONFIG(
        s_panel, NULL, BSP_LCD_H_RES, BSP_LCD_V_RES, ESP_LV_ADAPTER_ROTATE_90);
    dc.tear_avoid_mode = ESP_LV_ADAPTER_TEAR_AVOID_MODE_DOUBLE_PARTIAL;
    lv_display_t *disp = esp_lv_adapter_register_display(&dc);
    const esp_lv_adapter_draw_bitmap_callbacks_t draw = { .custom_draw_bitmap = muse_adapter_draw_bitmap };
    if (!disp || esp_lv_adapter_set_draw_bitmap_callbacks(disp, &draw, NULL) != ESP_OK) {
        return NULL;
    }

    const bsp_touch_config_t tc = { 0 };
    if (bsp_touch_new(&tc, &s_tp) != ESP_OK) {
        ESP_LOGE(TAG, "touch");
        return NULL;
    }
    /* Polled (tp_task), so LVGL reads the cache on every tick: the GT911
     * revision's INT is held low by the BSP, and the ST712x's can't tell a
     * lift. */
    s_tp->config.int_gpio_num = GPIO_NUM_NC;
    s_tp_rx = s_tp->io->rx_param;
    s_tp->io->rx_param = tp_rx_param;
    if (xTaskCreatePinnedToCore(tp_task, "touch", 4096, NULL, MUSE_UI_PRIORITY, &s_tp_task, !MUSE_UI_CORE) != pdPASS) {
        ESP_LOGE(TAG, "touch task");
        return NULL;
    }
    esp_lv_adapter_touch_config_t ic = ESP_LV_ADAPTER_TOUCH_DEFAULT_CONFIG(disp, s_tp);
    ic.callbacks.custom_touch_read = tp_read;
    *touch = esp_lv_adapter_register_touch(&ic);
    return *touch && esp_lv_adapter_start() == ESP_OK ? disp : NULL;
}

static bool display_lock(int timeout_ms)
{
    return esp_lv_adapter_lock(timeout_ms) == ESP_OK;
}

static void set_brightness(int pct)
{
    s_brightness = pct;
    bsp_display_brightness_set(pct);
}

static void panel_sleep(bool sleep)
{
    esp_err_t err = esp_lcd_panel_disp_sleep(s_panel, sleep);   /* SLPIN/SLPOUT */
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "panel %s: %s", sleep ? "sleep" : "wake", esp_err_to_name(err));
    }
}

static esp_err_t audio_init(esp_codec_dev_handle_t *spk, esp_codec_dev_handle_t *mic)
{
    /* Muse records two slots; the BSP's no-argument default is mono 48 kHz. */
    const i2s_std_config_t cfg = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(MUSE_AUDIO_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = BSP_I2S_MCLK,
            .bclk = BSP_I2S_SCLK,
            .ws = BSP_I2S_LCLK,
            .dout = BSP_I2S_DOUT,
            .din = BSP_I2S_DSIN,
        },
    };
    ESP_RETURN_ON_ERROR(bsp_audio_init(&cfg), TAG, "duplex audio init");
    *spk = bsp_audio_codec_speaker_init();     /* ES8388, DAC mode */
    *mic = bsp_audio_codec_microphone_init();  /* ES7210 */
    return *spk && *mic ? ESP_OK : ESP_FAIL;
}

static void audio_power(bool on)
{
    /* The speaker amp's enable is expander 0x43 P1, behind the BSP feature. */
    bsp_feature_enable(BSP_FEATURE_SPEAKER, on);
}

static void set_mic_gain(esp_codec_dev_handle_t mic, int db)
{
    /* ES7210 PGA steps are 3 dB; snap so the UI shows what's applied. */
    db = (db / 3) * 3;
    /* esp_codec_dev rounds 33 dB down to 30; the next real step up is 34.5. */
    esp_codec_dev_set_in_gain(mic, db == 33 ? 34.5f : (float)db);
}

static unsigned poll_buttons(void)
{
    /* No key reaches the P4: the power button is the PMS150G's. Talking,
     * pairing confirmation and menu input are all on-screen. */
    return 0;
}

/* 2S LiPo (NP-F550): percent from resting voltage, piecewise. */
static int battery_pct_from_mv(int mv)
{
    static const struct { int mv, pct; } curve[] = {
        { 6000, 0 }, { 6400, 5 }, { 6800, 15 }, { 7200, 35 },
        { 7600, 60 }, { 8000, 85 }, { 8400, 100 },
    };
    if (mv <= curve[0].mv) return 0;
    for (size_t i = 1; i < sizeof(curve) / sizeof(curve[0]); i++) {
        if (mv <= curve[i].mv) {
            int span_mv = curve[i].mv - curve[i - 1].mv;
            int span_pct = curve[i].pct - curve[i - 1].pct;
            return curve[i - 1].pct + (mv - curve[i - 1].mv) * span_pct / span_mv;
        }
    }
    return 100;
}

/* One reading from the gauge: the bus (the pack) in mV and the current
 * register, positive while the pack discharges, as it's wired. The pack
 * charges or discharges by its current, past 10 mA either way (M5Unified's
 * rule). USB is in unless the pack discharges: on USB the board runs from it
 * and the pack charges or rests (charging done or off, it reads idle), and
 * with the bay empty only USB can power it. */
static void tab5_power_from(int bus_mv, int16_t raw_current, muse_power_t *out)
{
    if (bus_mv < TAB5_PACK_MV) {
        out->battery_pct = -1;
        out->battery_mv = 0;
        out->charging = false;
        out->usb = true;
        out->has_current = false;
        return;
    }
    out->battery_mv = bus_mv;
    out->battery_pct = battery_pct_from_mv(bus_mv);
    out->current_100ua = -(int)raw_current;   /* the calibrated LSB is 100 uA, Muse's unit; Muse counts charge up */
    out->has_current = true;
    out->charging = out->current_100ua > TAB5_IDLE_100UA;
    out->usb = out->current_100ua >= -TAB5_IDLE_100UA;
}

/* Both registers or no reading: USB is read from the current. */
static esp_err_t read_power(muse_power_t *out)
{
    uint16_t bus, current;
    if (!s_ina226) {
        return ESP_ERR_INVALID_STATE;   /* no gauge (init said so) */
    }
    ESP_RETURN_ON_ERROR(ina226_read(INA226_REG_BUS_V, &bus), TAG, "gauge bus");
    ESP_RETURN_ON_ERROR(ina226_read(INA226_REG_CURRENT, &current), TAG, "gauge current");
    tab5_power_from((int)bus * 5 / 4, (int16_t)current, out);   /* 1.25 mV per LSB */
    return ESP_OK;
}

static esp_err_t power_off(void)
{
    /* A pulse on expander 0x44 P4 asks the PMS150G to cut power. */
    bsp_display_backlight_off();
    esp_err_t err = exp1_set(EXP1_POWER_OFF, 1);
    if (err == ESP_OK) {
        vTaskDelay(pdMS_TO_TICKS(200));
        exp1_set(EXP1_POWER_OFF, 0);
        vTaskDelay(pdMS_TO_TICKS(500));
        err = ESP_FAIL;   /* still running */
    }
    /* Light the screen again for the error: the UI won't, its brightness is unchanged. */
    bsp_display_brightness_set(s_brightness);
    return err;
}

static const muse_board_t s_board = {
    .name = "M5Stack Tab5",
    .width = TAB5_W,
    .height = TAB5_H,
    .round = false,
    .touch = true,
    .touch_talk = true,         /* the screen's microphone; no talk key */
    .pairing_on_screen = true,  /* pairing confirms on-screen, not by a talk press */
    .talk_button = "screen microphone",
    .talk_hint = { LV_ALIGN_BOTTOM_RIGHT, -24, -24 },   /* clear of the speaker circle, top-left */
    .diagonal_in = 5.0f,
    .panel_w_mm = 110.0,        /* derived from the 5" diagonal at 1280:720 */
    .frame_ms = 40,
    .init = init,
    .safe_key = safe_key,
    .safe_display_off = safe_display_off,
    .display_start = display_start,
    .display_lock = display_lock,
    .display_unlock = esp_lv_adapter_unlock,
    .set_brightness = set_brightness,
    .panel_sleep = panel_sleep,
    .audio_init = audio_init,
    .mic_slot = -1,             /* two mics, one on each slot */
    .set_mic_gain = set_mic_gain,
    .audio_power = audio_power,
    .poll_buttons = poll_buttons,
    .read_power = read_power,
    .charged = MUSE_CHARGED_PERCENT,    /* percent fallback: the IP2326's status line has no done state */
    .power_off = power_off,
    /* No low-battery shutdown (battery_shutdown_mv 0) until the gauge's
     * reading is checked against a meter (devices/README.md). */
};

const muse_board_t *muse_board_get(void)
{
    return &s_board;
}

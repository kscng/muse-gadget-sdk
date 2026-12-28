// SPDX-License-Identifier: Apache-2.0
/* The StackChan body's 5 V, for its LEDs. Copied unchanged from boards/board_m5stack_stackchan.c (upstream Muse Gadget
 * SDK), which the CoreS3 profile doesn't build. */
#include <stdbool.h>
#include <stdint.h>

#include "bsp/esp-bsp.h"
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "muse_body_power.h"

static const char *TAG = "body_power";

/* -------------------------------------------------------------------------
 * The body's 5 V
 * ------------------------------------------------------------------------- */

/* The body's LEDs run on the CoreS3's 5 V bus: its SY7088 boost (BUS_5V, enabled by the AW9523's P1_7) switched
 * onto the M-Bus 5 V (P0_1). M5Stack's StackChan docs: "the BUS side also requires BOOST_EN and BUS_OUT_EN to provide
 * 5 V" for the light bar, and M5Stack's own firmwares turn both on. The BSP's AW9523 driver resets the expander on
 * its first use, every output low, and only raises the pins of the features asked of it, so both stay off unless
 * turned on here. The sequence is M5Stack's (esphome-yaml examples/kit/stackchan-bsp.factory.yaml, bus_power_on):
 * the boost first, then eight short pulses of the switch that precharge the body's capacitance, then the switch on
 * for good. The bus is a capacitive load, and a converter's under-voltage meanwhile would latch the AXP2101 off until
 * the power key: its DCDC under-voltage power-off (REG 23H bits 4:0) is held off for the switch-on. M5Stack's script
 * leaves it off; here it is put back on after (bits 4:0 to their power-on value, whatever an interrupted earlier
 * switch-on or another firmware left, which goes back first). The hold-off, the restore, the boost and the switch's
 * close and open are read back from the chips; the pulses go by their writes' status. M5Stack's pulses are I2C writes
 * at 100 kHz, each on about 0.3 ms plus its delay; these are at 400 kHz, so BODY_PULSE_BASE_US adds about the
 * difference. */
#define BODY_BOOST_EN          IO_EXPANDER_PIN_NUM_15   /* AW9523 P1_7: the SY7088 boost (BUS_5V) */
#define BODY_BUS_OUT_EN        IO_EXPANDER_PIN_NUM_1    /* AW9523 P0_1: BUS_5V onto the M-Bus 5 V, the body's */
#define BODY_PULSE_BASE_US     160
#define BODY_PULSE_TIMEOUT_MS  10     /* a pulse's write: a stuck one ends the precharge, not after the driver's 1 s */
#define BODY_RECOVER_US        1000000   /* a failed roll-back or restore, asked again this long (plus timeouts) */
#define BODY_RECOVER_MS        50        /* ... this far apart: a short I2C outage passes */
#define AW9523_I2C_ADDR        0x58
#define AW9523_REG_OUTPUT_P0   0x02   /* P1's at 0x03 */
#define AXP2101_I2C_ADDR       0x34
#define AXP2101_REG_DC_OVP_UVP 0x23
#define AXP2101_DC_UVP_OFF     0x1F   /* bits 4:0: power off on a DCDC1-5 under-voltage (all set at power-on) */

static i2c_master_dev_handle_t body_dev(uint8_t addr)
{
    const i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = addr,
        .scl_speed_hz = 400000,
    };
    i2c_master_dev_handle_t dev = NULL;
    return i2c_master_bus_add_device(bsp_i2c_get_handle(), &cfg, &dev) == ESP_OK ? dev : NULL;
}

static esp_err_t body_reg_read(i2c_master_dev_handle_t dev, uint8_t reg, uint8_t *val)
{
    return i2c_master_transmit_receive(dev, &reg, 1, val, 1, 50);
}

/* REG 23H, three reads at most: whether one came back. */
static bool axp2101_uvp_read(i2c_master_dev_handle_t pmu, uint8_t *val)
{
    for (int i = 0; i < 3; i++) {
        if (body_reg_read(pmu, AXP2101_REG_DC_OVP_UVP, val) == ESP_OK) {
            return true;
        }
    }
    return false;
}

/* Sets REG 23H to val, up to three tries, each read back: whether it holds val (a write that reports a failure may
 * still have landed, so the read decides). */
static bool axp2101_uvp_set(i2c_master_dev_handle_t pmu, uint8_t val)
{
    for (int i = 0; i < 3; i++) {
        uint8_t buf[2] = { AXP2101_REG_DC_OVP_UVP, val }, now;
        (void)i2c_master_transmit(pmu, buf, sizeof(buf), 50);
        if (body_reg_read(pmu, AXP2101_REG_DC_OVP_UVP, &now) == ESP_OK && now == val) {
            return true;
        }
    }
    return false;
}

/* Writes pin's level to the chip through the BSP driver's own register writer, from its copy of the outputs: it
 * always writes (esp_io_expander_set_level() skips a write its copy says is done, and a write that landed but
 * reported a failure leaves that copy wrong), and the driver updates its copy when the write succeeds. Every write
 * but the switch's own closing one opens the switch, whatever the copy says, so a stale copy can't close it. */
static esp_err_t body_pin_write(esp_io_expander_handle_t io, uint32_t pin, bool level)
{
    uint32_t out;
    esp_err_t err = io->read_output_reg(io, &out);
    if (err == ESP_OK) {
        out = level ? (out | pin) : (out & ~pin);
        if (pin != BODY_BUS_OUT_EN || !level) {
            out &= ~(uint32_t)BODY_BUS_OUT_EN;
        }
        err = io->write_output_reg(io, out);
    }
    return err;
}

/* Whether the chip's own output latch holds level for pin (a failed read is asked again, three reads at most). */
static bool body_pin_is(i2c_master_dev_handle_t aw, uint32_t pin, bool level)
{
    uint8_t reg = pin < 0x100 ? AW9523_REG_OUTPUT_P0 : AW9523_REG_OUTPUT_P0 + 1;
    uint8_t bit = (uint8_t)(pin < 0x100 ? pin : pin >> 8), latch;
    for (int i = 0; i < 3; i++) {
        if (body_reg_read(aw, reg, &latch) == ESP_OK) {
            return !!(latch & bit) == level;
        }
    }
    return false;
}

/* Sets pin to level and confirms it, up to three tries: done when the write succeeded (the driver's copy holds
 * level) and the chip's latch shows it. It never writes the other level. */
static bool body_pin_set(esp_io_expander_handle_t io, i2c_master_dev_handle_t aw, uint32_t pin, bool level)
{
    for (int i = 0; i < 3; i++) {
        if (body_pin_write(io, pin, level) == ESP_OK && body_pin_is(aw, pin, level)) {
            return true;
        }
    }
    return false;
}

/* The body's 5 V off, the bus switch and then the boost: whether that's confirmed. Confirmed once the boost's
 * write succeeded and its latch reads off (that write opened the switch too, in the driver's copy and on the chip)
 * and the switch's latch reads open. */
static bool body_off(esp_io_expander_handle_t io, i2c_master_dev_handle_t aw)
{
    (void)body_pin_set(io, aw, BODY_BUS_OUT_EN, false);
    return body_pin_set(io, aw, BODY_BOOST_EN, false) && body_pin_is(aw, BODY_BUS_OUT_EN, false);
}

/* One precharge pulse of the switch, written straight to P0 on this board's own handle with a short timeout: the
 * BSP driver's copy never holds the switch closed from a pulse, and a stuck write ends the precharge at once.
 * p0 is P0 as the driver's copy has it, the switch open. Whether both edges went out. */
static bool body_pulse(i2c_master_dev_handle_t aw, uint8_t p0, uint32_t on_us)
{
    uint8_t buf[2] = { AW9523_REG_OUTPUT_P0, (uint8_t)(p0 | BODY_BUS_OUT_EN) };
    bool ok = i2c_master_transmit(aw, buf, sizeof(buf), BODY_PULSE_TIMEOUT_MS) == ESP_OK;
    if (ok) {
        esp_rom_delay_us(on_us);   /* a failed edge opens again at once (it may have landed) */
    }
    buf[1] = p0;
    bool open = i2c_master_transmit(aw, buf, sizeof(buf), BODY_PULSE_TIMEOUT_MS) == ESP_OK;
    return ok && open;
}

typedef enum {
    BODY_POWER_OFF,       /* off: never switched on, or confirmed off again, with the protection on */
    BODY_POWER_ON,        /* on, with the AXP2101's protection confirmed back */
    BODY_POWER_UNKNOWN,   /* not confirmed off, or the protection not confirmed back */
} body_power_t;

/* A roll-back or restore that failed, asked again until it's confirmed or BODY_RECOVER_US is up: the protection
 * first, then the switch-off (io NULL: only the protection). Whether both are confirmed. */
static bool body_recover(esp_io_expander_handle_t io, i2c_master_dev_handle_t aw, i2c_master_dev_handle_t pmu,
                         uint8_t want, bool *off, bool *restored)
{
    int64_t until = esp_timer_get_time() + BODY_RECOVER_US;
    while ((!*off || !*restored) && esp_timer_get_time() < until) {
        vTaskDelay(pdMS_TO_TICKS(BODY_RECOVER_MS));
        *restored = *restored || axp2101_uvp_set(pmu, want);
        *off = *off || (io && body_off(io, aw));
    }
    return *off && *restored;
}

static body_power_t body_power_on_with(i2c_master_dev_handle_t pmu, i2c_master_dev_handle_t aw)
{
    uint8_t uvp = 0;
    if (!pmu || !axp2101_uvp_read(pmu, &uvp)) {
        /* Not known to be on (an interrupted earlier switch-on leaves it off): the bus isn't switched on, and
         * nothing drives the body. */
        ESP_LOGE(TAG, "the AXP2101 can't be read: its DCDC under-voltage power-off isn't known to be on");
        return BODY_POWER_UNKNOWN;
    }
    uint8_t want = (uint8_t)(uvp | AXP2101_DC_UVP_OFF);   /* what goes back: the protection on */
    bool off = true, restored = true;
    if (uvp != want) {
        /* Left off (an interrupted earlier switch-on, or another firmware): back on first, whatever comes next. */
        ESP_LOGW(TAG, "the AXP2101's DCDC under-voltage power-off was off (REG 23H 0x%02x): it goes back on", uvp);
        restored = axp2101_uvp_set(pmu, want);
        if (!restored && !body_recover(NULL, aw, pmu, want, &off, &restored)) {
            ESP_LOGE(TAG, "the AXP2101's DCDC under-voltage power-off not confirmed back (REG 23H 0x%02x)", want);
            return BODY_POWER_UNKNOWN;
        }
    }
    /* The BSP's expander, reset on its first use, only now: the protection is known on. (A failed reset doesn't
     * come back here: the BSP's error check, on in this profile, stops the firmware, as it would at the display's
     * start.) */
    esp_io_expander_handle_t io = bsp_io_expander_init();
    if (!io || !aw) {
        ESP_LOGW(TAG, "IO expander unavailable: the body's 5 V, and its LEDs, stay off");
        return BODY_POWER_OFF;
    }
    bool held = axp2101_uvp_set(pmu, (uint8_t)(want & ~AXP2101_DC_UVP_OFF)), on = false;
    uint32_t out = 0;
    if (!held) {
        /* Without the hold-off a dip as the bus switches on could power the robot off: the bus is left off. */
        ESP_LOGW(TAG, "the AXP2101's under-voltage power-off not held off: the body's 5 V, and its LEDs, stay off");
    } else if (esp_io_expander_set_dir(io, BODY_BOOST_EN | BODY_BUS_OUT_EN, IO_EXPANDER_OUTPUT) == ESP_OK &&
               body_pin_set(io, aw, BODY_BUS_OUT_EN, false) && body_pin_set(io, aw, BODY_BOOST_EN, true) &&
               io->read_output_reg(io, &out) == ESP_OK) {
        /* The switch open and the boost on, both read back: it settles, the pulses precharge the body, and the
         * switch closes only while the boost still reads on (never written low here, so never restarted). */
        vTaskDelay(pdMS_TO_TICKS(50));
        on = true;
        for (int pulse = 0; pulse < 8 && on; pulse++) {
            on = body_pulse(aw, (uint8_t)(out & 0xFF), BODY_PULSE_BASE_US + (uint32_t)pulse * 16);
            if (on) {
                esp_rom_delay_us(1000);
            }
        }
        on = on && body_pin_is(aw, BODY_BOOST_EN, true) && body_pin_set(io, aw, BODY_BUS_OUT_EN, true);
    }
    if (held && !on) {
        off = body_off(io, aw);
    }
    vTaskDelay(pdMS_TO_TICKS(100));   /* the bus settles before the protection comes back */
    restored = axp2101_uvp_set(pmu, want);
    if (on && !restored) {
        /* The body counts as on only with the protection confirmed back: off again. */
        off = body_off(io, aw);
        on = false;
    }
    (void)body_recover(io, aw, pmu, want, &off, &restored);
    if (!off) {
        ESP_LOGE(TAG, "the body's 5 V switch-off not confirmed");
    }
    if (!restored) {
        ESP_LOGE(TAG, "the AXP2101's DCDC under-voltage power-off not confirmed back (REG 23H 0x%02x)", want);
    }
    if (on) {
        ESP_LOGI(TAG, "the body's 5 V on (boost and bus switch read back on; REG 23H back to 0x%02x)", want);
        return BODY_POWER_ON;
    }
    if (held && off) {
        ESP_LOGW(TAG, "the body's 5 V not switched on: the LEDs stay off");
    }
    return off && restored ? BODY_POWER_OFF : BODY_POWER_UNKNOWN;
}

static body_power_t body_power_on(void)
{
    i2c_master_dev_handle_t pmu = body_dev(AXP2101_I2C_ADDR), aw = body_dev(AW9523_I2C_ADDR);
    body_power_t state = body_power_on_with(pmu, aw);
    if (pmu) {
        i2c_master_bus_rm_device(pmu);
    }
    if (aw) {
        i2c_master_bus_rm_device(aw);
    }
    return state;
}

bool muse_body_power_on(void)
{
    return body_power_on() == BODY_POWER_ON;
}

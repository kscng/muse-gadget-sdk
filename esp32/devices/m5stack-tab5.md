# M5Stack Tab5

The P4 runs Muse on the 5" 720×1280 MIPI-DSI panel in landscape
(1280×720), with the ES8388 driving the speaker and the ES7210's two
microphones capturing. Wi-Fi and BLE run on the onboard ESP32-C6-MINI-1U
over SDIO (ESP-Hosted). The console is the P4's USB Serial/JTAG on the
USB-C port.

Tab5 units ship with three display revisions — ILI9881C with a separate
GT911 touch, and the ST7123 and ST7121 TDDI parts with integrated touch.
The BSP probes the touch controller at boot and selects the panel driver,
timings and touch driver to match (the GT911's, or the ST7123's for both
ST712x parts), and Muse reads touch through that driver, so one firmware
serves all three. The boot log names the revision it found. Touch read
through the BSP's driver is built, not yet run on any revision.

Touch is polled on a task of its own, whatever the controller's interrupt
line says (the ST7123's goes high between reports with a finger held), and
a finger counts as lifted once polls have found none for 60 ms, so a tap
is reported at its length.

There is no talk key: the power button belongs to the board's PMS150G
power MCU (single click on, double click off, hold for download mode).
Hold the on-screen microphone to talk, and tap the on-screen Confirm to
pair. BOOT (GPIO35) is the SAFE-mode key: hold it five seconds in SAFE
mode to restart normally.

## Build

Activate ESP-IDF **v6.0.3** with the `esp32p4` tools installed:

```
tools/muse/board.sh build tab5
```

Or directly:

```
idf.py -B build-muse-m5stack-tab5 -DIDF_TARGET=esp32p4 -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;devices/sdkconfig.muse;devices/sdkconfig.muse-m5stack-tab5" build
```

The overlay targets P4 silicon v1.x (Tab5 units measure v1.3): it sets
`CONFIG_ESP32P4_SELECTS_REV_LESS_V3`, `CONFIG_ESP32P4_REV_MIN_100`, a
360 MHz CPU and 200 MHz PSRAM (ESP-IDF offers 250 MHz only from v3). A
v3.x unit would need the Waveshare overlays' `REV_MIN_300` + 400 MHz
instead; the overlay's lines are the only change.

## C6 coprocessor

The host side is ESP-Hosted 2.12, so the C6 must run a 2.12 ESP-Hosted
slave with Wi-Fi and BLE over SDIO. Tab5 units ship with M5Stack's older
slave firmware, so update it once from the P4 with ESP-Hosted's
`host_performs_slave_ota` example and a 2.12 slave image for the C6,
such as Espressif's `esp32c6-v2.12.13.bin`. Flashing Muse does not touch
the C6. Its 3V3 rail is gated by the second IO expander; the board
powers it before `app_main`, so a C6 that never answers points at the
slave firmware version first.

## Battery

The NP-F550 pack (2S, 2000 mAh) charges through the IP2326 when a
battery is in the bay; the board enables charging at boot only when the
INA226 gauge sees one, and turns it off otherwise. Settings shows the
percentage from the gauge's voltage. Charging is read from the gauge's
current, as M5Unified reads it (the IP2326's status line marks only some
charge stages), and USB power from the pack not discharging: on USB the
pack charges or rests. Display > Sleep when charged uses the battery
percentage (charged at 90 %). There is no automatic low-battery shutdown
until the reading is checked against a meter. The power-off pulse goes
through the second IO expander to the PMS150G; the power button turns
the Tab5 back on.

## Not yet

The SC2356 camera (`camera.capture`), the BMI270 IMU, the RX8130 RTC
and the microSD slot are unused. The ES7210's echo-cancellation
reference is not routed, so calls are half-duplex. The display never
light-sleeps (`display_pause` is NULL): the screen goes dark on its
sleep setting, but the CPU stays at full speed.

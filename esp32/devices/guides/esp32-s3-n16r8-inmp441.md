<!--
Copyright (c) Meta Platforms, Inc. and affiliates.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
-->
# Muse voice gadget (ESP32-S3 N16R8 + INMP441)

A microphone-only device for talking to Muse, with no screen and no
speaker: an ESP32-S3-WROOM-1 N16R8 dev board with an INMP441 I2S
microphone module wired on, running the Muse Gadget SDK firmware. Muse
uses it through the commands it lists.

## What it can do

- People talk to Muse from it: holding the BOOT button records a voice
  note, sent on release. Muse answers in the Muse app as text; the gadget
  itself cannot play a spoken reply.
- If it lists `wakeword.disable`, it can listen for "Hey Muse" hands-free;
  a voice note then ends with the speech. Listening starts off: only
  someone at the device turns it on, over USB (the web flasher's Device
  settings). Muse can only turn it off, with `wakeword.disable`.
- If it lists `device.discover`, it's a bridge to the home network. The
  scan runs from the gadget and takes up to about 90 seconds: work from
  the last result rather than starting another. Muse can reach the
  devices it finds through the gadget's network tunnel.
- If it lists `ble.*` commands, it can scan for and talk to nearby
  Bluetooth LE devices: one at a time, and only devices the user means.

## Status light

The single onboard RGB LED.

| Colour | Meaning |
|---|---|
| Green | Connected |
| Faint blue | Connected and listening for "Hey Muse" |
| Blue, amber, purple or green, in turn | A voice note and its reply |
| Yellow, blinking | Reconnecting |
| Red, blinking | Error |
| Orange, purple, or steady or breathing blue | It needs setup in the Muse app |

## Recovery

- Holding BOOT for 5 seconds while it isn't connected to Muse (a press
  can't start a voice note then) forgets its pairing and Wi-Fi; set it up
  again in the Muse app.

## Limits

- It has no screen, no speaker and no shell or files Muse can reach: it
  does only what its listed commands say.
- Commands work only while it's connected (green or faint blue).

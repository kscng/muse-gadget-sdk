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

# Software echo cancellation for ESP32-S3 live calls

`CONFIG_MUSE_VOICE_SOFTWARE_AEC` is an opt-in way to keep a gadget's microphone
available while Muse speaks. It uses Espressif ESP-SR's full-duplex AEC at
16 kHz. The normal half-duplex mic gate remains the fallback if AEC cannot
initialize. This does not change held-button voice notes.

The call loop pairs each 20 ms mono microphone chunk with the PCM most
recently written to the speaker. A configurable delay ring aligns that
reference with the speaker echo, and a frame adapter packs both streams into
the 512-sample blocks expected by ESP-SR. The cleaned microphone stream goes
to the existing Muse live-call transport, which already handles server-side
voice activity and interruption. The watch does not run a second speech
recognizer or send a new kind of request.

## Configure a board

The board needs a microphone, speaker, PSRAM, and enough contiguous internal
memory after its network and audio tasks start. Enable `MUSE_REALTIME_VOICE`
and `MUSE_VOICE_SOFTWARE_AEC` in `idf.py menuconfig`. The latter also moves the
avatar and audio static buffers to PSRAM. Keep it disabled until the board's
speaker reference delay and self-interruption behavior are measured.

The SenseCAP Watcher has its settings in an overlay:
`MUSE_AEC=1 tools/muse/board.sh build|flash watcher`
(`devices/sdkconfig.muse-sensecap-watcher-aec`). A wheel click sleeps the
screen, so a call starts with a slightly longer press: push-to-talk starts
once the wheel is held 300 ms, and letting go within 250 ms of that is the tap
that starts a call. Holding on records a voice note. During the call a click
hangs up, as the call's caption says (so does a 300 ms hold), and the screen
stays on while the call's mic is open. `board.sh` refuses `MUSE_AEC=1` with
`MUSE_WAKEWORD=1`: with the wake word's runner too, a call leaves Link short
of the DMA-capable RAM it needs to send (see Bench results, SenseCAP Watcher).

`MUSE_VOICE_AEC_REF_DELAY_CHUNKS` is the delay in 20 ms chunks between a
speaker write and the corresponding echo arriving in the mic. The Waveshare
ESP32-S3-Touch-AMOLED-2.06 measured about 50 ms; two chunks (40 ms) worked
in testing. Different codecs, DMA
queues, speaker placement, and mic placement can require another value.

During playback, frames whose cleaned level is below -55 dBFS are sent as
silence to the voice detector. Above that level, the cleaned samples are sent
so the user can interrupt Muse without touching the gadget. If the board's
AEC fails to start, the existing half-duplex behavior resumes for that call.

## Validation before enabling by default

1. Record the free internal heap and largest block during a live call. Check
   that AEC starts, the call stays connected, and no watchdog or panic occurs.
2. Ask Muse for a long reply and stay silent. It must finish without hearing
   its own speaker as a new user turn.
3. Speak over Muse twice in the same call. Both interruptions should reach
   Muse, and a full reply should still play afterward.
4. Check Speaker off, reconnect, long idle, battery use, and varying speaker
   volume. Keep the feature opt-in until these pass on that board.

## Bench results (one watch)

The first physical bench was on a Waveshare 2.06 watch using a local
development build before this upstream branch was rebased. Moving its static
avatar/audio buffers to PSRAM raised the largest free internal block from
about 7 KB to 23 KB at idle. The AEC created successfully; after its
dependency linked, it used about 8.5 KB additional internal RAM in the call.
In sampled silent-user playback windows, raw microphone levels of about
-32 to -48 dBFS fell to about -81 to -100 dBFS after cancellation; near-end
speech measured about -29 to -31 dBFS. These sparse samples are not a
controlled ERLE or speech-quality benchmark. A silent-listener call completed
normally, and repeated voice interruptions worked in one call. On the final
local development image, two interruptions in the same call worked without
Muse cutting itself off. The cleaned upstream branch builds but has not been
flashed. Initialization fallback was exercised in the host harness, not forced
on the watch. These results do not establish performance on other ESP32-S3
layouts or long-term battery behavior.

## Bench results (SenseCAP Watcher)

One SenseCAP Watcher (ESP32-S3, 8 MB octal PSRAM, ES8311 speaker codec and
ES7243E mic ADC on one I2S bus), ESP-IDF v6.0.3, Wi-Fi profile with the wake
word built in. A call was started with a tap and a PC's English text-to-speech
asked Muse for a long story, so the only sound the mic heard was the
Watcher's own speaker. The call loop logged, once a pass, the level written to
the speaker, the raw mic level and the canceller's output (a temporary log
line, not in this tree).

- **Reference delay.** The correlation of the speaker's level with the mic's
  level is broad and peaks between 20 and 40 ms in two runs (at 40 ms, two
  chunks, the default, in the cleaner one at 30 dB). A 20 ms chunk is also its
  resolution, so the default was kept.
- **Echo.** At a mic gain of 30 dB the canceller took the echo down by about
  32 dB (median over 1121 frames: -38 to -70 dBFS), and 17% of the frames
  stayed above the -55 dBFS the call loop passes on as speech. At 36 dB the
  mic reached -4 dBFS, close to clipping: the attenuation fell to about 20 dB
  and 58% of the frames stayed above -55 dBFS. Keep the mic gain at the
  board's tuned 30 dB.
- **A reply to the end.** Muse's 53 s story played in full, with nobody
  speaking, without its own voice cutting it off (`response done: completed`).
- **Interrupting.** While the story played, the same PC voice said "Stop.
  Tell me a joke instead." The cleaned mic went from a median of -63 dBFS
  (echo only, max -27) to -19 to -25 dBFS, the story's response ended
  (`response done: cancelled`) about 3 s after the phrase began and the
  speaker fell silent, and Muse then answered the joke (`response done:
  completed`). Only synthetic speech was tried: a person speaking over Muse
  hasn't been measured.
- **Internal RAM.** The canceller takes about 3 KB of DMA-capable RAM at boot
  and about 8 KB more during a call. Link sends nothing while less than 16 KB
  of it is free (`NOISE_TX_DMA_RESERVE_BYTES`, `main/noise_tunnel_internal.h`).
  These runs had the wake word's runner built in too, with Wi-Fi's static TX
  buffers lowered from the board's 8 to 3: 17 KB were free at rest and 9 KB
  during a call. That is 7 KB under the floor for the whole call: Link's
  heartbeats and command results wait, and a tunnel packet that stays queued
  for 30 s ends Link's session (`noise_tunnel.cpp`), which then drops what it
  had pending. The control session stayed up across calls of 77 to 87 s, but
  calls may last 15 minutes (`CONFIG_MUSE_REALTIME_VOICE_MAX_S`), so
  `board.sh` refuses the canceller with the wake word. The canceller's own
  overlay keeps the board's 8 TX buffers and has no runner beside it; its
  free DMA-capable RAM during a call hasn't been logged yet. Record it (step
  1 above) before relying on it.
- **Windows hosts.** Use short source and ESP-IDF paths: the compile of the
  ELF's source with ESP-SR's include paths is over CreateProcess's
  32767-character limit in a deep tree.

Not measured: a longer call, battery use, the CPU share, a person
interrupting, speaker volumes below 100, and the validation list above
(reconnect, long idle). Keep it opt-in.

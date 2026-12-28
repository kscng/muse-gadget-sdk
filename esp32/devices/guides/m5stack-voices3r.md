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
# M5Stack Atom VoiceS3R Muse gadget

A small speaker-and-microphone device for talking to Muse, with no screen:
an M5Stack Atom VoiceS3R running the Muse Gadget SDK firmware. Muse uses
it through the commands it lists.

## What it can do

- People talk to Muse from it. Tapping the front button starts a live
  voice call and Muse answers aloud through the speaker; pressing it
  again ends the call. Holding the button records a voice note instead,
  sent on release, and Muse answers in the Muse app.
- If it lists `device.discover`, it's a bridge to the home network. The
  scan and the other commands it lists run on the device.

## Controls

- Front button: tap to start or end a voice call, hold to record a voice
  note. A short press also confirms pairing when the app asks.
- There is no display, dial or volume control, and no visual status
  indicator; connection and error status are in the Muse app or on the
  USB console. The speaker starts at full volume until a volume is
  saved in settings.

## Limits

- USB powered, no battery. It cannot power itself off in software.
- One microphone, no echo cancellation: in a call the mic is shut while
  Muse is talking, so people take turns.
- Replies to voice notes are text in the Muse app, not spoken.
- No wake word: nothing on it could show that it's listening.

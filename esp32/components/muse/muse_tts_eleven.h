/* ElevenLabs speech for Muse's replies, as a muse_tts.h provider. */
#pragma once

#include <stdint.h>

/* Registers the provider if the build has an API key (CONFIG_MUSE_ELEVENLABS_API_KEY). */
void muse_tts_eleven_register(void);

/* Muse's emotion for the next reply (muse_head_tone.h), 0 for none. */
void muse_tts_eleven_emotion(uint8_t emotion);

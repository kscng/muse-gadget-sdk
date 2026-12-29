#!/bin/zsh
# Writes the StackChan settings, and your secrets, into the CoreS3 build's sdkconfig. Run it from esp32/:
#   ../stackchan/configure.sh [build-dir]        (default build-muse-m5stack-cores3)
# Then build and flash as usual:  tools/muse/board.sh build cores3  &&  tools/muse/board.sh flash cores3
#
# Secrets are read from files outside this repository, one value per file, and are never printed:
#   $STACKCHAN_SECRETS (default ~/.stackchan/secrets)
#     muse-sdk-token        required: from gadgets.muse.ai > Account > SDK tokens (mgst_...)
#     elevenlabs-api-key    optional: spoken replies and Scribe speech-to-text; use a restricted key with a usage limit
#     elevenlabs-voice-id   optional: the voice to speak with (default: a stock ElevenLabs voice)
#     remote-token          optional: any long random string (openssl rand -hex 16); turns on the Wi-Fi trigger
set -e
SECRETS="${STACKCHAN_SECRETS:-$HOME/.stackchan/secrets}"
B="${1:-build-muse-m5stack-cores3}"
S="$B/sdkconfig"

secret() { [ -s "$SECRETS/$1" ] && tr -d '[:space:]' < "$SECRETS/$1"; }
TOKEN="$(secret muse-sdk-token || true)"
[ -n "$TOKEN" ] || { echo "missing $SECRETS/muse-sdk-token (your Muse SDK token)"; exit 1; }
EL_KEY="$(secret elevenlabs-api-key || true)"
VOICE="$(secret elevenlabs-voice-id || true)"
REMOTE="$(secret remote-token || true)"

mkdir -p "$B"
touch "$S"
chmod 600 "$S"
# Drop earlier values of everything written below, then append the current ones.
sed -i '' -E '/^(# )?CONFIG_(GADGET_SDK_TOKEN|SPIRAM_MALLOC_ALWAYSINTERNAL|HOMEHUB_SETUP_TASKS_IN_PSRAM|MUSE_(STACKS_IN_PSRAM|AVATAR_SYNC|AVATAR_CROP|STATIC_BUFFERS_IN_PSRAM|CJK_FONT|STACKCHAN|CORES3_CAMERA|REMOTE|ELEVENLABS_API_KEY|ELEVENLABS_VOICE_ID|ELEVENLABS_GAIN_DB|ELEVENLABS_EMOTION|SCRIBE|MIC_BOOST)|HOMEHUB_(STACKCHAN_IR|IR_)|MBEDTLS_CUSTOM_CERTIFICATE_BUNDLE)/d' "$S"
{
  echo "CONFIG_GADGET_SDK_TOKEN=\"$TOKEN\""
  # The head: servos, gestures and the hand-near trigger. The zero positions are per unit (see README).
  echo 'CONFIG_MUSE_STACKCHAN_HEAD=y'
  echo 'CONFIG_MUSE_STACKCHAN_PROX_DELTA=50'
  echo 'CONFIG_MUSE_STACKCHAN_PETTING=n'       # the head's touch strip fired with nothing on it; y turns petting on
  echo 'CONFIG_MUSE_STACKCHAN_IDLE_GLANCE=n'   # idle means still; y brings back a look-around every 6-12 s
  echo 'CONFIG_MUSE_STACKCHAN_YAW_ZERO=461'
  echo 'CONFIG_MUSE_STACKCHAN_PITCH_ZERO=579'
  # Photos on request. (The experimental IR remote is left out: it never saw a signal on this unit.)
  echo 'CONFIG_MUSE_CORES3_CAMERA=y'
  # Settings > Avatar > My Muse shows the paired Muse's own avatar. The sync wants 48 KB of internal RAM free, so the
  # renderer's and audio's static buffers (about 17 KB) go to PSRAM.
  echo 'CONFIG_MUSE_AVATAR_SYNC=y'
  echo 'CONFIG_MUSE_AVATAR_CROP_PCT=38'       # head and collar of a full-body avatar; 100 shows all of it
  echo 'CONFIG_MUSE_AVATAR_CROP_TOP_PCT=1'
  echo 'CONFIG_MUSE_STATIC_BUFFERS_IN_PSRAM=y'
  # The same, as upstream's Waveshare 2.06 does it: without these the sync sees under 48 KB while it asks Muse.
  echo 'CONFIG_MUSE_STACKS_IN_PSRAM=y'
  echo 'CONFIG_HOMEHUB_SETUP_TASKS_IN_PSRAM=y'
  echo 'CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=1024'
  # Chinese captions: GNU Unifont covers every ideograph, including Cantonese ones outside GB2312 (Noto would not).
  echo 'CONFIG_MUSE_CJK_FONT=y'
  # Speech: the quiet-speech boost always; ElevenLabs voice and transcription when a key is given.
  echo 'CONFIG_MUSE_MIC_BOOST=y'
  if [ -n "$EL_KEY" ]; then
    echo "CONFIG_MUSE_ELEVENLABS_API_KEY=\"$EL_KEY\""
    [ -n "$VOICE" ] && echo "CONFIG_MUSE_ELEVENLABS_VOICE_ID=\"$VOICE\""
    echo 'CONFIG_MUSE_ELEVENLABS_EMOTION=y'
    echo 'CONFIG_MUSE_ELEVENLABS_GAIN_DB=20'   # speech is quiet even at volume 100; 0 turns it off, up to 24; very high values distort
    echo 'CONFIG_MUSE_SCRIBE_STT=y'
    echo 'CONFIG_MUSE_SCRIBE_LANGUAGE="yue"'
  fi
  # ElevenLabs' chain ends at the old GlobalSign Root CA, which ESP-IDF's bundle lacks.
  echo 'CONFIG_MBEDTLS_CUSTOM_CERTIFICATE_BUNDLE=y'
  echo 'CONFIG_MBEDTLS_CUSTOM_CERTIFICATE_BUNDLE_PATH="certs/globalsign-root-ca.pem"'
  # The Wi-Fi trigger (stackchan.sh).
  if [ -n "$REMOTE" ]; then
    echo 'CONFIG_MUSE_REMOTE=y'
    echo "CONFIG_MUSE_REMOTE_TOKEN=\"$REMOTE\""
    echo 'CONFIG_MUSE_REMOTE_PORT=8080'
  fi
} >> "$S"
echo "wrote $S ($(grep -c '^CONFIG_' "$S") settings; secrets not shown)"

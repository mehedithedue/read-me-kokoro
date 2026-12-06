#!/usr/bin/env bash
# test-tts.sh — smoke-test a running Kokoro server.
#
# Checks: health, voice list, a full PCM request, and that streaming really
# streams (audio arrives in several pieces). With --play it also speaks a
# sentence through your speakers. No audio file is ever written to disk.
#
# Usage: ./server/scripts/test-tts.sh [--play] [--url http://127.0.0.1:8880] [--voice af_heart]

set -uo pipefail

URL="http://127.0.0.1:8880"
VOICE="af_heart"
PLAY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --play)  PLAY=1 ;;
    --url)   URL="$2"; shift ;;
    --voice) VOICE="$2"; shift ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
  shift
done

pass() { printf '  \033[32m✔\033[0m %s\n' "$1"; }
fail() { printf '  \033[31m✘\033[0m %s\n' "$1"; FAILED=1; }
FAILED=0

speech_json() { # $1 = text
  printf '{"model":"kokoro","input":"%s","voice":"%s","response_format":"pcm","stream":true}' "$1" "$VOICE"
}

echo "Testing $URL (voice: $VOICE)"

echo "1) Health"
if [[ "$(curl -fsS --max-time 3 "$URL/health" 2>/dev/null)" == *healthy* ]]; then
  pass "server is healthy"
else
  fail "no answer from $URL/health — start it with ./server/kokoro.sh start"
  exit 1
fi

echo "2) Voices"
count=$(curl -fsS --max-time 5 "$URL/v1/audio/voices" | grep -o '"id"' | wc -l)
if (( count > 0 )); then pass "$count voices available"; else fail "voice list is empty"; fi

echo "3) Speech (raw PCM, 24 kHz, 16-bit mono)"
# -o /dev/null: we only need the size and timing, not the audio itself.
read -r code bytes secs < <(curl -sS -o /dev/null -w '%{http_code} %{size_download} %{time_total}\n' \
  -X POST "$URL/v1/audio/speech" -H 'Content-Type: application/json' \
  -d "$(speech_json 'Hello from Kokoro. This is a quick test of the text to speech server.')")
if [[ "$code" == 200 && "$bytes" -gt 0 ]]; then
  audio=$(awk -v b="$bytes" 'BEGIN { printf "%.1f", b / 2 / 24000 }')
  pass "HTTP 200, ${audio} s of audio generated in ${secs} s"
else
  fail "HTTP $code, $bytes bytes"
fi

echo "4) Streaming (audio should arrive in pieces, not all at once)"
pieces=$(curl -sS -N -X POST "$URL/v1/audio/speech" -H 'Content-Type: application/json' \
  -d "$(speech_json 'First sentence of the stream. Second sentence arrives a moment later. And a third one to finish.')" \
  --trace-ascii - 2>/dev/null | grep -c '<= Recv data')
if (( pieces > 1 )); then pass "received the audio in $pieces pieces"; else fail "audio arrived in $pieces piece(s)"; fi

if (( PLAY )); then
  echo "5) Playing through your speakers"
  player=()
  if command -v pw-play >/dev/null; then player=(pw-play --rate 24000 --channels 1 --format s16 -)
  elif command -v aplay >/dev/null; then player=(aplay -q -f S16_LE -r 24000 -c 1)
  fi
  if (( ${#player[@]} )); then
    curl -sS -N -X POST "$URL/v1/audio/speech" -H 'Content-Type: application/json' \
      -d "$(speech_json 'If you can hear this, Kokoro is working. Enjoy listening!')" | "${player[@]}"
    pass "played with ${player[0]}"
  else
    fail "no pw-play or aplay found"
  fi
fi

echo
if (( FAILED )); then echo "❌ Some checks failed."; else echo "✅ Kokoro server works."; fi
exit $FAILED

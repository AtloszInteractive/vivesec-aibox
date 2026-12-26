#!/bin/bash
# The whole V0 measurement, one step after the other so that the times are comparable.
cd "$HOME/e71-video" || exit 1
RUN="bash src/run.sh"
{
  $RUN speech-turbo videos speech /videos/beszed /out --whisper turbo
  $RUN speech-large videos speech /videos/beszed /out --whisper large
  $RUN visual-base videos visual /videos/kepi /out --embedder base --detector small
  $RUN visual-so videos visual /videos/kepi /out --embedder so400m --detector small
  echo "ALL DONE $(date)"
} > logs/all.log 2>&1

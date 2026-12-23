#!/bin/bash
# Runs one V0 command in the measuring container: run.sh <log name> <public|videos> <args...>
# No network except for `fetch`; the weights are read-only except for `fetch`.
set -u
ROOT=$HOME/e71-video
NAME=$1 SET=$2
shift 2
NET=none MODELS=ro
[ "$1" = fetch ] && NET=bridge MODELS=rw
mkdir -p "$ROOT/out/$SET" "$ROOT/logs"
sudo -n docker run --rm --name "e71-$NAME" --network $NET --cpus "${CPUS:-10}" --memory 32g \
  -u "$(id -u):$(id -g)" -e HF_HUB_OFFLINE=$([ $NET = none ] && echo 1 || echo 0) \
  -v "$ROOT/models:/models:$MODELS" -v "$ROOT/$SET:/videos:ro" -v "$ROOT/out/$SET:/out" \
  -v "$ROOT/src:/app:ro" -w /models e71-video-eval:v0 "$@" > "$ROOT/logs/$NAME.log" 2>&1
CODE=$?
tr '\r' '\n' < "$ROOT/logs/$NAME.log" | grep -vE '^\s*$|%\|' | tail -"${LINES_SHOWN:-25}" | cut -c1-900
echo "exit $CODE"
exit $CODE

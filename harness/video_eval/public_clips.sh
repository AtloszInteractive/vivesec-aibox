#!/bin/bash
# Public clips for a dry run of the V0 program: OpenCV's pedestrian clip (Apache-2.0
# repository) and Hungarian FLEURS read speech with transcripts (CC BY 4.0).
set -eu
ROOT=${1:?target folder}
mkdir -p "$ROOT/kepi" "$ROOT/beszed" "$ROOT/tmp"
cd "$ROOT/tmp"
[ -s vtest.avi ] || curl -fsSL -o vtest.avi https://raw.githubusercontent.com/opencv/opencv/4.x/samples/data/vtest.avi
FF="docker run --rm -u $(id -u):$(id -g) --network none -v $ROOT:/w -w /w/tmp --entrypoint ffmpeg e71-video-eval:v0 -v error -y"
sudo -n $FF -i vtest.avi -c:v libx264 -pix_fmt yuv420p -movflags +faststart /w/kepi/vtest.mp4
BASE=https://huggingface.co/datasets/google/fleurs/resolve/main/data/hu_hu
[ -s test.tsv ] || curl -fsSL -o test.tsv $BASE/test.tsv
[ -d test ] || curl -fsSL $BASE/audio/test.tar.gz | tar xz
# Twelve different speakers' sentences joined into one clip, with a still picture.
python3 - <<'PY'
import os
seen, names, texts = set(), [], []
for line in open("test.tsv", encoding="utf-8"):
    cells = line.rstrip("\n").split("\t")
    if cells[0] in seen or not os.path.exists("test/" + cells[1]):
        continue
    seen.add(cells[0])
    names.append(cells[1])
    texts.append(cells[2])
    if len(names) == 12:
        break
open("list.txt", "w").write("".join("file 'test/%s'\n" % n for n in names))
open("../beszed/fleurs_hu.txt", "w", encoding="utf-8").write(" ".join(texts))
PY
sudo -n $FF -f concat -safe 0 -i list.txt -ar 16000 -ac 1 joined.wav
sudo -n $FF -f lavfi -i color=c=gray:s=320x240:r=5 -i joined.wav -shortest -c:v libx264 -c:a aac /w/beszed/fleurs_hu.mp4
# A clip with noise but no speech: the right transcript is empty.
sudo -n $FF -f lavfi -i color=c=gray:s=320x240:r=5 -f lavfi -i anoisesrc=c=pink:a=0.05:r=16000 -t 60 -c:v libx264 -c:a aac /w/beszed/zaj.mp4
: > "$ROOT/beszed/zaj.txt"
ls -la "$ROOT/kepi" "$ROOT/beszed"

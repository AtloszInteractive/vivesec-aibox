#!/bin/bash
# Speech with the language fixed to Hungarian, and the chat latency idle / during analysis.
cd "$HOME/e71-video" || exit 1
GATE=http://127.0.0.1:8094
mkdir -p hu/beszed
cp videos/beszed/03_*.mp4 videos/beszed/S05_*.mp4 videos/beszed/S07_*.mp4 hu/beszed/
python3 src/chat_latency.py $GATE idle
bash src/run.sh speech-hu-turbo hu speech /videos/beszed /out --whisper turbo --language hu | tail -1
bash src/run.sh speech-hu-large hu speech /videos/beszed /out --whisper large --language hu | tail -1 &
sleep 15
python3 src/chat_latency.py $GATE "during speech"
wait
mkdir -p load/kepi && cp videos/kepi/05_*.mp4 load/kepi/
bash src/run.sh visual-load load visual /videos/kepi /out --embedder base --detector small | tail -1 &
sleep 20
python3 src/chat_latency.py $GATE "during visual"
wait
grep realtime logs/visual-load.log | grep -o '"sec".*'
rm -rf load out/load

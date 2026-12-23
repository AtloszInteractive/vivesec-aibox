"""Time-stamped contact sheets for labelling: sheets.py VIDEOS OUT [seconds between frames]"""
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

import video_eval

STEP = float(sys.argv[3]) if len(sys.argv) > 3 else 2.0
COLUMNS, WIDTH = 6, 320
FONT = ImageFont.load_default(size=22)

for path in video_eval.videos_in(sys.argv[1]):
    with tempfile.TemporaryDirectory() as tmp:
        # `round=up` with a zero start keeps frame n at n * STEP seconds.
        subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf",
                        "fps=1/%g:start_time=0:round=up,scale=%d:-2" % (STEP, WIDTH),
                        os.path.join(tmp, "%04d.png")], check=True)
        frames = [Image.open(os.path.join(tmp, n)).convert("RGB") for n in sorted(os.listdir(tmp))]
    height = max(f.height for f in frames)
    rows = -(-len(frames) // COLUMNS)
    sheet = Image.new("RGB", (COLUMNS * WIDTH, rows * height))
    draw = ImageDraw.Draw(sheet)
    for i, frame in enumerate(frames):
        x, y = i % COLUMNS * WIDTH, i // COLUMNS * height
        sheet.paste(frame, (x, y))
        draw.rectangle((x, y, x + 62, y + 26), fill="black")
        draw.text((x + 4, y + 1), "%gs" % (i * STEP), fill="yellow", font=FONT)
    name = os.path.splitext(os.path.basename(path))[0]
    sheet.save(os.path.join(sys.argv[2], name + ".jpg"), quality=82)
    print(name, video_eval.probe(path), len(frames), "frames")

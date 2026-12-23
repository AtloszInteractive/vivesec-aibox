"""Shows where a transcript differs from its reference: wer_diff.py REPORT.json VIDEO REF.txt"""
import difflib
import json
import sys

import video_score as score

with open(sys.argv[1], encoding="utf-8") as f:
    video = next(v for v in json.load(f)["videos"] if v["video"] == sys.argv[2])
with open(sys.argv[3], encoding="utf-8-sig") as f:
    ref = score.words(f.read())
hyp = score.words(" ".join(s["text"] for s in video["segments"]))
for tag, a, b, c, d in difflib.SequenceMatcher(None, ref, hyp, autojunk=False).get_opcodes():
    if tag != "equal":
        print("%-8s %-45s -> %s" % (tag, " ".join(ref[a:b]), " ".join(hyp[c:d])))

import json
import wave
from pathlib import Path

import numpy as np

ROOT = Path(r"E:\桌面\git\npm-video")
AUDIO = ROOT / "audio"
GAP = 0.45
TAIL = 2.60
SR = 48000


def srt_time(sec: float) -> str:
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def main():
    data = json.loads((ROOT / "segments.json").read_text(encoding="utf-8"))
    segs = data["segments"]
    parts = []
    for i, s in enumerate(segs):
        s["start"] = round(sum(x["dur"] + GAP for x in segs[:i]), 4)
        s["end"] = round(s["start"] + s["dur"], 4)
        s["slot"] = round(s["dur"] + (GAP if i < len(segs) - 1 else TAIL), 4)
        with wave.open(str(AUDIO / f"{s['id']}.wav"), "rb") as w:
            assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).copy()
        parts.append((s["start"], pcm))
    total = round(segs[-1]["start"] + segs[-1]["slot"], 4)
    out = np.zeros(int(round(total * SR)), dtype=np.int16)
    for start, pcm in parts:
        a = int(round(start * SR))
        out[a:a + len(pcm)] = pcm
    with wave.open(str(ROOT / "narration.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(out.astype("<i2").tobytes())
    data["gap"] = GAP
    data["tail"] = TAIL
    data["total"] = total
    data["fps"] = 30
    (ROOT / "timeline.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    # SRT captions (display text, split on sentence punctuation for readability)
    lines = []
    n = 1
    for s in segs:
        lines.append(f"{n}\n{srt_time(s['start'])} --> {srt_time(s['end'])}\n{s['display']}\n")
        n += 1
    (ROOT / "npm解说.srt").write_text("\n".join(lines), encoding="utf-8")
    print("total", total, "s =", f"{total/60:.2f} min", "frames", int(round(total * 30)))
    for s in segs:
        print(f"{s['id']:18s} {s['start']:7.2f} -> {s['end']:7.2f}  slot {s['slot']:5.2f}")


if __name__ == "__main__":
    main()

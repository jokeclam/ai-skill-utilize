import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"E:\桌面\git\npm-video")
TL = json.loads((ROOT / "timeline.json").read_text(encoding="utf-8"))


def run_ocr(path):
    p = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        str(ROOT / "ocr.ps1"), str(path)], capture_output=True)
    txt = p.stdout.decode("utf-8", "replace")
    if "---BOXES---" not in txt:
        raise RuntimeError("OCR failed: " + (p.stderr.decode("utf-8", "replace")[:300] + txt[:300]))
    part = txt.split("---BOXES---", 1)[1]
    words = []
    for ln in part.splitlines():
        fields = ln.split("\t")
        if len(fields) == 6:
            try:
                words.append(dict(text=fields[0], x=int(fields[1]), y=int(fields[2]), w=int(fields[3]),
                                  h=int(fields[4]), line=fields[5]))
            except ValueError:
                pass
    blocks = []
    for wd in words:
        same = False
        if blocks:
            b = blocks[-1]
            if b["rawline"] == wd["line"]:
                oy = min(b["y1"], wd["y"] + wd["h"]) - max(b["y0"], wd["y"])
                if oy > 0.45 * min(b["y1"] - b["y0"], wd["h"]):
                    same = True
        if not same:
            blocks.append(dict(rawline=wd["line"], text="", x0=wd["x"], y0=wd["y"],
                               x1=wd["x"] + wd["w"], y1=wd["y"] + wd["h"], words=0))
        b = blocks[-1]
        b["text"] += "".join(wd["text"].split())
        b["x0"] = min(b["x0"], wd["x"]); b["y0"] = min(b["y0"], wd["y"])
        b["x1"] = max(b["x1"], wd["x"] + wd["w"]); b["y1"] = max(b["y1"], wd["y"] + wd["h"])
        b["words"] += 1
    return sorted(blocks, key=lambda b: (b["y0"], b["x0"]))


def overlap(a, b):
    ix = max(0, min(a["x1"], b["x1"]) - max(a["x0"], b["x0"]))
    iy = max(0, min(a["y1"], b["y1"]) - max(a["y0"], b["y0"]))
    if ix * iy <= 0:
        return 0.0
    aa = max(1, (a["x1"] - a["x0"]) * (a["y1"] - a["y0"]))
    bb = max(1, (b["x1"] - b["x0"]) * (b["y1"] - b["y0"]))
    return ix * iy / min(aa, bb)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "late"
    if mode == "late":
        targets = [s["id"] for s in TL["segments"]]
        sel = []
        for s in TL["segments"]:
            t = s["start"] + s["dur"] * 0.92
            sel.append((s["id"], round(t, 2)))
    else:
        sel = []
        # explicit "scene_id:local_time"
        for it in sys.argv[1:]:
            sid, lt = it.split(":")
            s = next(x for x in TL["segments"] if x["id"] == sid)
            sel.append((sid, round(s["start"] + float(lt), 2)))
    report = ["# OCR report"]
    for sid, t in sel:
        path = ROOT / "preview" / f"t{t:06.2f}.png"
        if not path.exists():
            print("missing", path); continue
        blocks = run_ocr(path)
        report.append(f"\n## {sid}  t={t:.2f}")
        for b in blocks:
            report.append(f"  [{b['y0']:4d}-{b['y1']:4d} x {b['x0']:4d}-{b['x1']:4d}] {b['text']}")
        # collisions
        for i in range(len(blocks)):
            for j in range(i + 1, len(blocks)):
                o = overlap(blocks[i], blocks[j])
                if o > 0.22:
                    report.append(f"  !! overlap {o:.2f}: {blocks[i]['text'][:28]} <> {blocks[j]['text'][:28]}")
        # off-screen / too low
        for b in blocks:
            if b["x1"] > 1925 or b["x0"] < -5:
                report.append(f"  !! offscreen: {b['text'][:30]} x={b['x0']}-{b['x1']}")
        print("done", sid, len(blocks))
    out = ROOT / "ocr_report.md"
    out.write_text("\n".join(report), encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    main()

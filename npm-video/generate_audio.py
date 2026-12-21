import asyncio
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import edge_tts

ROOT = Path(r"E:\桌面\git\npm-video")
AUDIO = ROOT / "audio"
AUDIO.mkdir(exist_ok=True)
VOICE = "zh-CN-YunyangNeural"
RATE = "+7%"
PITCH = "-2Hz"
FFMPEG = ROOT / "tools" / "node_modules" / "@ffmpeg-installer" / "win32-x64" / "ffmpeg.exe"

SEGMENTS = [
    dict(id="01_hook", kind="hook", chapter="先看个怪现象",
         display="敲下 npm install express，怎么多出 65 个包？"),
    dict(id="02_task", kind="task", chapter="从需求开始",
         display="你想让程序接住一个网页请求。服务器、网址解析、返回文件，都要自己写？"),
    dict(id="03_packages", kind="packages", chapter="什么是包",
         display="先别急。别人早把这些功能写成了现成的积木，这就叫「包」。"),
    dict(id="04_where", kind="where", chapter="包在哪儿",
         display="你不用重造轮子，只要把包拿来用。可包在哪儿？又怎么到你电脑上？"),
    dict(id="05_npm_role", kind="npm_role", chapter="npm 登场",
         display="这时 npm 出场。它是 Node.js 自带的包管理器，也是你项目的采购员。"),
    dict(id="06_init", kind="init", chapter="01 列清单",
         display="采购前，先列清单。在项目里运行 npm init，就会生成 package.json。"),
    dict(id="07_manifest_intro", kind="manifest_intro", chapter="01 列清单",
         display="打开清单你会看到：项目需要哪些包，以及启动时执行什么命令。"),
    dict(id="08_install_cmd", kind="install_cmd", chapter="02 去采购",
         display="现在，你在终端里写下一行：npm install express。"),
    dict(id="09_install_flow", kind="install_flow", chapter="02 去采购",
         display="npm 立刻去软件源 registry 找到 express，把代码搬进项目的 node_modules 文件夹。",
         speech="npm 立刻去软件源 registry 找到 express，把代码搬进项目的 node modules 文件夹。"),
    dict(id="10_surprise", kind="surprise", chapter="03 依赖真相",
         display="可你回头看，不对啊：我只点了 1 个 express，怎么进来 65 个包？",
         speech="可你回头看，不对啊。我只点了 1 个 express，怎么进来 65 个包？"),
    dict(id="11_express_deps", kind="express_deps", chapter="03 依赖真相",
         display="点开 express 的清单，你会发现，它自己还要用 28 个包。"),
    dict(id="12_tree", kind="tree", chapter="03 依赖真相",
         display="这些包还要再依赖别的包。你要了一个，npm 却把整棵依赖树都搬了回来。"),
    dict(id="13_manifest_deps", kind="manifest_deps", chapter="03 依赖真相",
         display="所以 package.json 里多了一行 dependencies，意思很直白：这个项目依赖 express。"),
    dict(id="14_semver", kind="semver", chapter="03 版本范围",
         display="版本号前面的 ^ 也有讲究：5.3.0 以上、6.0.0 以下的新版本，它都接受。",
         speech="版本号前面的小尖号也有讲究：5.3.0 以上，6.0.0 以下的新版本，它都接受。"),
    dict(id="15_version_drift", kind="version_drift", chapter="04 锁文件",
         display="范围一宽，就有变数：今天装的是 5.3.0，下周会不会换成 5.4.0？"),
    dict(id="16_lockfile", kind="lockfile", chapter="04 锁文件",
         display="于是 npm 还要记一份精确的收货单：package-lock.json。里面锁着每个包的确切版本和内容校验值。"),
    dict(id="17_restore", kind="restore", chapter="04 锁文件",
         display="所以别人拿到项目，删掉 node_modules，再运行 npm install，照样能原样装回 65 个包。",
         speech="所以别人拿到项目，删掉 node modules，再运行 npm install，照样能原样装回 65 个包。"),
    dict(id="18_git", kind="gitignore", chapter="04 锁文件",
         display="记住：node_modules 通常不进 Git；package.json 和 lock 文件，才要跟着项目走。",
         speech="记住：node modules 通常不进 Git；package.json 和 lock 文件，才要跟着项目走。"),
    dict(id="19_scripts", kind="scripts", chapter="05 跑起来",
         display="装完还要用。package.json 的 scripts 里，可以给命令起名字。"),
    dict(id="20_run", kind="run", chapter="05 跑起来",
         display="比如 start 对应的命令是 node app.js。敲下 npm run start，npm 就替你执行它。"),
    dict(id="21_result", kind="result", chapter="05 跑起来",
         display="浏览器再访问 localhost:3000，看到「你好，npm」，你的小服务就真的跑起来了。",
         speech="浏览器再访问本机地址 localhost 的 3000 端口，看到「你好，npm」，你的小服务就真的跑起来了。"),
    dict(id="22_summary", kind="summary", chapter="收个尾",
         display="现在再看那 65 个包，npm 不神秘。照着 package.json 去 registry 采购，放进 node_modules，再用 lock 记下精确的收货单。",
         speech="现在再看那 65 个包，npm 不神秘。照着 package.json 去 registry 采购，放进 node modules，再用 lock 记下精确的收货单。"),
    dict(id="23_outro", kind="outro", chapter="收个尾",
         display="下次再敲 npm install，你看到的就不是魔法：一张清单，一趟采购，一份精确的收货单。"),
]

for s in SEGMENTS:
    s.setdefault("speech", s["display"])


async def synth_one(seg, sem, results):
    mp3 = AUDIO / f"{seg['id']}.mp3"
    boundaries = []
    async with sem:
        for attempt in range(4):
            try:
                t0 = time.time()
                comm = edge_tts.Communicate(seg["speech"], VOICE, rate=RATE, pitch=PITCH,
                                            boundary="WordBoundary")
                with open(mp3, "wb") as f:
                    async for chunk in comm.stream():
                        if chunk["type"] == "audio":
                            f.write(chunk["data"])
                        elif chunk["type"] == "WordBoundary":
                            boundaries.append({
                                "text": chunk["text"],
                                "start": round(chunk["offset"] / 1e7, 4),
                                "dur": round(chunk["duration"] / 1e7, 4),
                            })
                results[seg["id"]] = boundaries
                print(f"OK {seg['id']} bytes={mp3.stat().st_size} boundaries={len(boundaries)} {time.time()-t0:.1f}s", flush=True)
                return
            except Exception as e:
                print(f"retry {seg['id']} attempt={attempt+1} {type(e).__name__}: {e}", flush=True)
                await asyncio.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"TTS failed for {seg['id']}")


async def main():
    sem = asyncio.Semaphore(4)
    results = {}
    await asyncio.gather(*(synth_one(s, sem, results) for s in SEGMENTS))

    # Decode every mp3 to 48 kHz mono PCM so durations are sample-accurate.
    for seg in SEGMENTS:
        wav = AUDIO / f"{seg['id']}.wav"
        subprocess.run([str(FFMPEG), "-y", "-loglevel", "error", "-i", str(AUDIO / f"{seg['id']}.mp3"),
                        "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)], check=True)
        with wave.open(str(wav), "rb") as w:
            seg["dur"] = round(w.getnframes() / w.getframerate(), 4)
        seg["boundaries"] = results[seg["id"]]

    out = {"voice": VOICE, "rate": RATE, "pitch": PITCH, "segments": SEGMENTS}
    (ROOT / "segments.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(s["dur"] for s in SEGMENTS)
    print(f"\nTOTAL speech {total:.1f}s over {len(SEGMENTS)} segments")
    for s in SEGMENTS:
        print(f"{s['id']:18s} {s['dur']:6.2f}s  {len(s['display']):3d} chars  {s['display'][:52]}")


if __name__ == "__main__":
    asyncio.run(main())

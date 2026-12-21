# npm 到底是什么？—— 知识解说动画

零基础、第二人称、中文男声旁白。用一次真实的 `npm install express` 把 npm 拆成「清单 → 采购 → 依赖树 → 锁文件 → 启动」一条线。

## 交付物

| 文件 | 说明 |
|---|---|
| [`npm-explainer.mp4`](./npm-explainer.mp4) | 成片，2 分 43 秒，1920×1080，30 fps，H.264 + AAC |
| [`npm解说.srt`](./npm解说.srt) | 分段时间轴字幕 |
| [`npm-cover.png`](./npm-cover.png) | 成片封面（3.8 秒处画面） |
| [`分镜脚本.md`](./分镜脚本.md) | 23 段口播、时间与画面对照 |
| [`qa/`](./qa/) | 从成片抽出的关键帧 |

## 内容主线

1. **3 秒钩子**：敲下 `npm install express`，怎么多出 65 个包？
2. **从需求开始**：接住网页请求 → 别人写好的「包」→ registry 软件源 → npm 出场。
3. **清单**：`npm init` 生成 `package.json`；找 `scripts` 和 `dependencies` 两个位置。
4. **采购**：`npm install express` → registry 找到 express → 代码进入 `node_modules`。
5. **依赖真相**：1 个直接依赖 → express 自己声明 28 个直接依赖 → 整棵树共 65 个包。
6. **版本与锁**：`^5.3.0` 的范围；`package-lock.json` 锁住确切版本、resolved、integrity。
7. **复原与运行**：删掉 `node_modules` 后 `npm install` 原样装回 65 个；用 `npm run start` 跑起 `localhost:3000`。
8. **收束**：清单 → 采购 → 落地 → 锁定的四步流水线。

## 数字来自实际运行（2026-12-21，本机）

- `npm init -y` + `npm install express`：`added 65 packages`，`node_modules` 顶层 65 个包目录。
- express 为 5.3.0，其 `package.json` 的 `dependencies` 有 28 个；锁文件里 65 个包全部可从 express 到达。
- 删除 `node_modules` 后重新 `npm install`：再次得到 65 个包。
- 实际运行 `npm start`（即 `node app.js`），`http://127.0.0.1:3000/` 返回「你好，npm！」。
- 示例项目在 [`demo/`](./demo/)（`package.json`、`package-lock.json`、`app.js`、已安装的 `node_modules`）。

## 已验证

- `ffprobe`：1 条视频流（h264，yuv420p，1920×1080，30/1 fps，4893 帧，163.10 s）；1 条音频流（AAC，48 kHz，stereo，163.076 s）；共 2 条流。
- 全片解码检查通过（`ffmpeg -v error -i npm-explainer.mp4 -f null -` 退出码 0）。
- 响度：Integrated ≈ **-16.0 LUFS**，True peak ≈ **-2.0 dBFS**，LRA 3.3 LU。
- 23 个场景各抽帧做 OCR 版面检查：无跨行文本碰撞、无文字贴边截断；钩子、采购、锁文件、结果、总结、结尾等关键帧从成片再次抽帧核对。
- 同步：按每段 TTS 实测采样数排时间线；逐段字幕/画面切换使用同一份 `timeline.json`。

## 已知限制

- 只有一条旁白音轨，没有背景音乐或音效。
- 视频为 2026-12-21 的包版本实况；registry 更新后，`express` 的传递依赖数量可能变化。
- 配音为 Edge 神经网络男声 `zh-CN-YunyangNeural`（rate +7%，pitch -2Hz），不是真人录音。

## 重新生成

```powershell
$env:PYTHONPATH='E:\桌面\git\npm-video\pydeps'
$env:PYTHONUTF8='1'
cd E:\桌面\git\npm-video
python generate_audio.py       # 23 段配音 + 词边界
python make_timeline.py        # 15.5 万采样点时间线 + 字幕
python render_video.py render --workers 8   # 并行渲染 + ffmpeg 混流
```

依赖：Python 3.12 + Pillow + numpy，`edge-tts`，npm 包 `@ffmpeg-installer/ffmpeg`、`@ffprobe-installer/ffprobe`（在 [`tools/`](./tools/)）。渲染脚本按 2× 超采样绘制，再降到 1080p。

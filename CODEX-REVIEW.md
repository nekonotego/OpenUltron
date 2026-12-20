# 给 Codex 的敌性审查任务（只读，不改代码）

这个文件夹是 Open Ultron 的多语言 fork（分支 `zh-voice`，GitHub nekonotego/OpenUltron）。
请你做一次**敌性审查**：假设代码里有 bug，主动去找能让它出错、卡死、崩溃或不安全的情况。
**只读代码，不要修改任何文件，不要运行会改动环境的命令（uv sync、npm install、git 写操作都不要）。**
结果写成一份报告给我：每条写清楚「文件:行号 → 什么输入/状态 → 出什么错 → 怎么确认」，按严重程度排序。
找不到证据的猜测请标成「推测」。

## 现在用户遇到的症状（Windows，RTX 5060 Laptop 8 GB，Ryzen）

1. 对它说中文和英文，经常完全没反应，好像没录进去。
2. 窗口里提示「不是你的声音」（声纹锁），即使是本人在说话。
3. 桌面日志出现过 `PortAudioError: Stream is stopped [-9983]` 之后再也没有新日志（耳朵卡死）。
4. 出现过一次 `0xc0000005` 闪退。

日志在 `%USERPROFILE%\.openjarvis\desktop.log`（桌面耳朵）和 `desktop-services.log`（服务器，只显示 WARNING 以上）。

## 重点审查的文件（这些是 fork 新加或大改的）

- `src/ultron/ultron_desktop.py`：桌面耳朵和嘴（`Ears`、`BufferedMic`、`Mouth`、`load_stt`、`transcribe`、`_hear`、`_dictate`、`burst_text`、托盘菜单）
- `src/ultron/wake_kws.py`：sherpa-onnx 唤醒词，`KeywordWakeProcess` 在子进程里跑（为了避开两份 onnxruntime.dll）
- `src/ultron/aec.py`：WebRTC 回声消除（livekit），按时间戳对齐
- `src/ultron/voice_id.py` 和 `src/ultron/server/ultron_brain.py` 里的 `/v1/ultron/voice/check`、`/v1/ultron/addressed`
- `src/ultron/addressed.py`（追问是否在跟 Ultron 说话）、`src/ultron/dictation.py`（全局听写，SendInput）、`src/ultron/samples.py`（录音样本）、`src/ultron/lang.py`
- `frontend/src/pages/UltronPage.tsx`、`frontend/src/lib/voiceCheck.ts`：窗口（HUD）自己的听写和声纹检查
- `scripts/setup-ultron.ps1`、`pyproject.toml`（`gpu` extra）

## 请特别想一想

- **窗口开着时**，桌面耳朵会暂停（`hud_listening`），改由窗口用浏览器语音识别听。一次只能设一种语言（默认 zh-CN），说英文会怎样？这条路径和桌面路径的唤醒、声纹、回声判断是否一致？
- **声纹**：学习时用的录音和检查时的音频来源、采样率、预处理是否一致？阈值 0.3 是否合理？太短的片段怎么处理？
- **线程和锁**：`AUDIO_LOCK`、`BufferedMic` 的读线程、麦克风出错后的重开、`sd._terminate()`，有没有可能死锁或永久阻塞？
- **子进程**：Windows spawn 下 `KeywordWakeProcess` 会不会重复启动主程序、泄漏进程、管道堵塞？
- **GPU**：CUDA DLL 加载、显存不够时的降级、GPU 崩溃后改用 CPU 的标记文件。
- **安全**：危险操作的「是/否」确认在中日西语下会不会被误判为同意；`/v1/ultron/addressed` 是否可能触发工具；听写会不会把文字打进不该打的地方（密码框、终端）。
- **许可**：有没有从 Jarvis（非商用许可）或 Super Agent Party（AGPL）直接拷来的代码。

## 已知、不用再报的

- 测试里 granola、sendblue、部分 connectors 的失败是网络原因，改动前就存在。
- 本地 Ollama 没装，所以「local fallback 连不上」是预期的。


---

## 第二轮（2026-12-21）：声音相关改动的敌性审查

同样只读，不改文件，不跑安装命令；报告格式同上。

### 范围
- `src/ultron/ultron_voice.py`：可选声音（Ultron / Edge / 自己的 TTS / ElevenLabs / Style-Bert-VITS2）、`langs`（只负责部分语言，其他走 Edge）、失败时退回 Edge、按需启动 Style-Bert-VITS2、`stop_servers()`、长文本分段 `_pieces()`
- `src/ultron/sbv2_local_server.py`：用 Style-Bert-VITS2 自己的 Python 跑的小服务（只听 127.0.0.1、要 token、只有 /voice 和 /status）
- `src/ultron/server/ultron_brain.py` 的 `/v1/ultron/voice/settings`（手机不能改 sbv2 文件夹）
- `src/ultron/ultron_desktop.py` 的 `_stop_voice_servers()`（退出、重启、麦克风卡死时）
- `frontend/src/components/UltronVoiceSettings.tsx`

### 请特别想一想
- 会不会弹出任何命令行窗口（pythonw、CREATE_NO_WINDOW、Style-Bert-VITS2 自己起的 pyopenjtalk_worker）。
- 退出 Ultron 后有没有进程留在后台（桌面和服务器两个进程都可能启动它；pid 文件；被强制结束时）。
- 两个进程同时启动、端口被别的程序占用、模型名或风格写错、模型还没训练好时会怎样。
- 本机其他程序或网页能不能利用这个语音服务（token、127.0.0.1、CORS）。
- 声音失败时退回 Edge 是否会掩盖真正的错误；离线时 Edge 也失败会怎样。
- `sbv2_local_server.py` 对 Style-Bert-VITS2 API（TTSModel、TTSModelHolder、infer 参数）的用法是否和 `C:\Users\wenya\code\shengfang\shengfang\sbv2\server_fastapi.py` 一致（云端没法实际跑这个模型，这一点最需要在本机确认）。

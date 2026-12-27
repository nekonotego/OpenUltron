# Ultron 多语言版（fork 说明）

这是 [codeWithNitish01/OpenUltron](https://github.com/codeWithNitish01/OpenUltron) 的 fork（Apache-2.0）。
Ultron 能听、能说 **中文、英文、日文、西班牙语**。换的是「耳朵」和「嘴」，
加了小智（py-xiaozhi）那样的关键词唤醒和回声消除；
「手」现在能在后台操作窗口（见下表）；危险操作先问你，这一点没变。

## 和上游的区别

| 部分 | 上游 | 本 fork |
|---|---|---|
| 听写 | 只有英文模型 `base.en` | 有 NVIDIA 显卡时用 `large-v3-turbo`，否则 `small`；先在你说的几种语言里判断语言，再用那种语言的提示词听写 |
| 听不准时 | 照样执行 | Whisper 没把握时不执行，用你的语言请你再说一遍 |
| 唤醒词 | Whisper 听 "Ultron" | 另加 sherpa-onnx 关键词唤醒（"Ultron""Hey Ultron""奥创""嘿奥创""你好奥创"），两者任一触发都算 |
| 回声 | 只靠比对文字 | WebRTC 回声消除（AEC3）：Ultron 播放的声音作为参考，从麦克风里减掉，不戴耳机也能打断它 |
| 回答语言 | 英文 | 你用什么语言说，就用什么语言答 |
| 声音 | 一个英文音色 | 按语言切换；依次尝试：你自己的语音服务（如声坊）→ ElevenLabs → Edge → Windows 离线语音 |
| 确认危险操作 | 只认英语、印地语 | 也认中文、日文、西语；必须整句匹配，「不好」「sí pero…」都不算同意 |
| 操作别的窗口 | 切到最前面，用真鼠标 | 窗口在后面就在后台做，不动你的鼠标；做不到的借用前台约半秒再还给你 |
| 中途改口 | 旧任务继续做完 | 说「停」就停手，说新指令就改做新的 |
| 操作范围和权限 | 没有清单 | 全部写在 [permissions.zh.md](src/ultron/permissions.zh.md)，窗口设置里也能看 |
| 用哪个 AI | OmniRoute，或手改设置文件里的 8 种 | 窗口设置里选：用 ChatGPT 套餐登录（不用密钥），或填 API 密钥（Claude、OpenAI、Gemini、DeepSeek、GLM、Kimi、Qwen、MiniMax、Grok、Mistral、Groq 等），或用本机的 Ollama；可以列出模型、当场测试 |
| 在后台做什么 | 看不出来 | 右下角图标旁有一条信息条：正在做哪一步、第几步、多少秒、是不是在等你同意 |
| 漏洞赏金侦察 | 默认开启 | 默认关闭，`ULTRON_ENABLE_BUGBOUNTY=1` 才开 |

新增模块：`src/ultron/llm.py`（选 AI）、`src/ultron/chatgpt_plan.py`（ChatGPT 套餐登录）、`src/ultron/activity_bar.py`（信息条）、`src/ultron/lang.py`（语言）、`src/ultron/aec.py`（回声消除）、`src/ultron/wake_kws.py`（关键词唤醒）。
新增依赖（`ultron-desktop` extra）：`sherpa-onnx`、`livekit`，都是 Apache-2.0。
唤醒模型来自 k2-fsa/sherpa-onnx 的 release（Apache-2.0），首次运行时下载到 `~/.openjarvis/kws`。

致谢：关键词唤醒和回声消除的做法参考了 [py-xiaozhi](https://github.com/huangjunsen0406/py-xiaozhi)（MIT）。

## 用法

1. 按上游 README 装好：`uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser`，再 `npm install`。
2. 把 `configs/ultron/cloud-keys.zh.example.env` 复制成
   `%USERPROFILE%\.openjarvis\cloud-keys.env`，填好 API key。
3. 双击 `Start Ultron.cmd`，说「嘿奥创，打开计算器」「Ultron, what time is it?」「Ultrón, ¿qué hora es?」。

想要和上游一样的纯英文行为：`ULTRON_LANG=en`。

# Ultron 中文版（fork 说明）

这是 [codeWithNitish01/OpenUltron](https://github.com/codeWithNitish01/OpenUltron) 的 fork（Apache-2.0）。
只换了 Ultron 的「耳朵」和「嘴」，让它能听、能说中文（和日语）；
「手」——工具、Pilot 模式、浏览器控制、确认机制——一行都没改。

## 和上游的区别

| 部分 | 上游 | 本 fork |
|---|---|---|
| 听写 | 只有英文模型（`base.en`），写死 `language="en"` | 多语言 Whisper（默认 `small`），每句自动识别语言 |
| 唤醒词 | "Ultron" | "Ultron"，也认 "奥创"（换成 `ULTRON_WAKE_MODEL=tiny` 时） |
| 回答语言 | 英文（HUD 里写死） | 你用什么语言说，就用什么语言答 |
| 中文/日文语音 | 被英文音色读成乱码 | 自动换成中文 / 日文音色，仍加 Ultron 金属音效 |
| 边说边读 | 只认 `. ! ?` 后跟空格 | 也认 `。！？；` |
| 确认危险操作 | 只认英语、印地语的 yes / no | 也认「好的、确认、发吧」「不、取消、算了」、「はい」「いいえ」；整句匹配，「不好」「先别发」不算同意 |
| 回声 / 打断 | 按英文单词比对 | 中文按两字一组比对 |
| 漏洞赏金侦察 | 默认开启 | 默认关闭，`ULTRON_ENABLE_BUGBOUNTY=1` 才开 |

改动的文件：`src/ultron/lang.py`（新）、`ultron_desktop.py`、`ultron_voice.py`、
`server/ultron_brain.py`、`frontend/src/pages/UltronPage.tsx`、两个测试文件，
以及示例配置 `configs/ultron/cloud-keys.zh.example.env`。

## 用法

1. 按上游 README 装好（`uv sync` 和 `npm install`）。
2. 把 `configs/ultron/cloud-keys.zh.example.env` 复制成
   `%USERPROFILE%\.openjarvis\cloud-keys.env`，填好 API key。
3. 双击 `Start Ultron.cmd`。说 "Ultron，打开计算器"。

想要上游的纯英文行为：`ULTRON_LANG=en`。

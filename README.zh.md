<div align="center">

<img src="assets/ultron-banner.png" alt="Open Ultron" width="820">

# 奥创（Open Ultron 多语言版）

**用中文、英文、日文、西班牙语跟 Windows 电脑说话，它回答，也替你操作。**

[English](README.md) · 中文

</div>

这是 [codeWithNitish01/OpenUltron](https://github.com/codeWithNitish01/OpenUltron) 的 fork（Apache-2.0）。原项目只懂英文；这里加了四种语言、后台操作、换 AI、信息条等，下面逐项列出。

## 安装：三步

需要：Windows 10 或 11、麦克风、约 12 GB 硬盘空间、网络。没有独立显卡也能用。**不用先装任何东西，也不用先有账号。**

1. **[下载 ZIP](https://github.com/nekonotego/OpenUltron/archive/refs/heads/main.zip)**，右键「全部解压缩」。
2. 打开解压后的文件夹，双击 **`Setup Ultron.cmd`**。
   Windows 若提示「已保护你的电脑」，点「更多信息」→「仍要运行」。
3. 等它装完（看网速，大约 10～30 分钟）。奥创的窗口会自己打开，用你的 Windows 语言带你选 AI、录声音。

之后每次启动，双击 **`Start Ultron.cmd`**。

试着说：「奥创，今天天气怎么样？」「奥创，打开记事本，写你好。」

<details>
<summary>装不上、更新、卸载</summary>

- **装不上**：文件夹里的 `setup-ultron.log` 写着原因。修好后再双击一次 `Setup Ultron.cmd`，会接着装。
- **更新**：下载新的 ZIP，解压后运行里面的 `Setup Ultron.cmd`。设置、声音和记忆在 `%USERPROFILE%\.openjarvis`，不会丢。
- **卸载**：托盘图标右键退出，删掉解压的文件夹和 `%USERPROFILE%\.openjarvis`。Node.js 和 Ollama 在 Windows 的「应用」里卸载。
- **它没听见**：看 `%USERPROFILE%\.openjarvis\desktop.log`，里面写着用的是哪个麦克风。

</details>

## 选哪个 AI

安装后默认用本机的免费小模型（Ollama），马上能用，但比较笨；没有独立显卡时，第一次回答可能要等一分钟以上。在引导页或「设置 → 用哪个 AI」里换：

| 方式 | 要准备什么 | 费用 |
|---|---|---|
| **ChatGPT 套餐** | 点「Continue with ChatGPT」登录，不用密钥 | 用套餐里 ChatGPT Work 和 Codex 的额度，不另收费 |
| **API 密钥** | 粘贴密钥，点「保存并测试」 | 按各家的价格；NVIDIA、OpenRouter 有免费模型 |
| **本机 Ollama** | 不用准备 | 免费，对话不出这台电脑 |

能填密钥的：Claude、OpenAI、Gemini、DeepSeek、GLM、Kimi、Qwen、MiniMax、Grok、Mistral、Groq、OpenRouter、NVIDIA，或任何兼容 OpenAI 的地址。

## 这个 fork 加了什么

### 语言设计

| | 原项目 | 这个 fork |
|---|---|---|
| 听 | 只有英文 | 中、英、日、西；每句话自动判断是哪种，不用切换 |
| 答 | 英文 | 你用什么语言说，就用什么语言答；也可以在设置里固定一种 |
| 名字 | Ultron | 「奥创」「嘿奥创」「你好奥创」「Ultron」「Hey Ultron」 |
| 声音 | 一个英文音色 | 每种语言配一个低沉的男声，同一句话里混着说也能换 |
| 同意 | 英语、印地语 | 四种语言都认，而且必须整句是同意；「不好」「sí, pero…」不算 |
| 危险按钮 | 英文按钮名 | 四种语言的「删除、发送、付款、安装…」都会先问 |
| 听不准 | 照样执行 | 请你再说一遍，不乱猜 |
| 界面 | 英文 | 首次引导和设置有四种语言，跟着 Windows 走 |

### 界面设计

| | 说明 |
|---|---|
| **信息条** | 桌面右下角圆球旁边，写着正在做哪一步、第几步、多少秒。红色在做，黄色等你同意，绿色做完。不抢键盘，不挡点击，不显示打字的内容 |
| **画面上的回答** | 没打开奥创窗口时，把它听到的话和回答显示在右上角：只有文字，没有框，深色背景用白字、浅色背景用黑字。可以换位置或关掉（托盘菜单，或直接跟它说） |
| **光球下的按钮** | 话筒：关掉或打开麦克风。键盘：不说话，直接打字（回车发送，Esc 关闭） |
| **改自己的代码** | 直接跟它说想改什么。它先讲计划和花费，你说「开始」才写，检查通过后你说「应用」才换上，「撤销」就换回去。要用 Claude 密钥，一次最多 0.5 美元 |
| **首次引导** | 七页：选 AI、怎么说话、能做什么、录声音。不用看文档 |
| **选 AI 的面板** | 登录、填密钥、列出模型、当场测试，都在一处；密钥存好后不再显示 |
| **声音面板** | 选奥创、Edge 的各种音色、ElevenLabs、自己的语音服务，当场试听 |
| **权限说明** | 每个动作是直接做、先问，还是拒绝，设置里就能看 |
| **用量** | 今天用了多少 token、花了多少钱 |

<div align="center">
<img src="assets/fork-info-bar.png" alt="信息条的四种状态" width="520">
<br><br>
<img src="assets/fork-guide.png" alt="首次引导：选 AI" width="820">
</div>

### 听和说

- 有 NVIDIA 显卡时用更准的大模型听写，没有就用 CPU。显卡出错会自动改用 CPU。
- 回声消除：不戴耳机也能打断它，它不会听见自己。
- 保留开口前 1 秒的声音，开头几个字不会漏。
- 话没说完会多等一会儿；说完了约 0.6 秒就开始想，第一个逗号就开口答。
- 声纹：录过声音后只听你的，电视和别人不算。
- 麦克风断开会自己恢复。
- 全局听写：在任何输入框里说话变成文字。

### 操作电脑

- **在后台做**：窗口被挡住也能点、能打字、能翻页，不动你的鼠标。做不到的借用前台约半秒再还给你。
- 右键菜单、拖动、快捷键，还有从微软商店装的程序。
- 在 Claude、ChatGPT 的窗口里做事：点进对话、填好内容，每次发送都先问你。
- **边做边答**：干活时问「做到哪了」，它回答你，手不停；说「顺便也查一下 500GB 的」，会并进正在做的事；说「停」或换一件事，才会停下。打断它说话、关掉窗口都不影响，做完会告诉你。
- **表格**：在 Google 表格、Excel、LibreOffice 里整块填写和读取，填完会核对；要覆盖你的内容时先问。
- **自己的眼睛**：只是画出来的字（表格格子、图片、游戏菜单），在本机直接认，窗口被挡住也行。不发图、不存图，只重看变化的地方。只有一个字都没有的图标，才把那个窗口的图发给你选的 AI。
- **后台调研**：先搜索，再一次读最多 6 个网页，没有窗口，不带你的登录。
- **长任务**：分成几部分做，信息条显示「2/3 核对库存」这样的进度。中途问你「可以吗」，你说好，它会接着做完。
- 被挡住或最小化的窗口也能读，由本机模型看图。

### 安全

- 发送、删除、付款、安装先问；密码、验证码、卡号的输入框不碰。
- 在命令行、「运行」框、资源管理器里按 Enter 也先问。
- 问的是哪个窗口，同意后就只动哪个窗口。
- 换 AI、填密钥、登录只能在这台电脑上做；网页和手机不行。
- 漏洞赏金侦察默认关闭（原项目默认开启）。
- 完整清单：[permissions.zh.md](src/ultron/permissions.zh.md)。

### 怎么保证能用

每次改动，GitHub 都会在真的 Windows 上检查：[从零安装](.github/workflows/windows-install.yml)（文件夹名带中文和空格、没有 Node 的电脑）和[后台操作、信息条](.github/workflows/windows-hands.yml)。

### 还不行的

- 锁屏、睡眠时不能操作窗口。以管理员身份运行的程序和多数游戏点不了。
- 在 Ultron 自己的浏览器里按 Enter 不会先问。
- Edge 的声音需要联网；断网时用不了。
- 本机的小模型（qwen3.5:2b）常常选错工具。边做边答时，20 句测试话它只分对 13 句，qwen3.5:4b 全对。复杂的事请换大一点的 AI。

## 作者自己的配置

用自制的语音软件配音、和 3D 软件抢显卡这类个人情况，单独写在 [docs/my-setup.zh.md](docs/my-setup.zh.md)。一般人不用看。

## 致谢

[Open Ultron](https://github.com/codeWithNitish01/OpenUltron)、斯坦福的 [OpenJarvis](https://github.com/open-jarvis/OpenJarvis)（Apache-2.0）；关键词唤醒和回声消除的做法参考了 [py-xiaozhi](https://github.com/huangjunsen0406/py-xiaozhi)（MIT）；唤醒模型来自 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）。

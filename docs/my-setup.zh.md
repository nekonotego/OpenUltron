# 作者自己的配置

这里只记录这个 fork 作者的个人情况。**装 Ultron 不需要这些**，一般人请看 [README.zh.md](../README.zh.md)。
程序里没有任何一处依赖下面这些东西。

## 用「声坊」配音

声坊是作者另一个本机语音合成软件。Ultron 把它当成普通的「自己的 TTS 服务」来用，换成别的同类软件也一样。

1. 打开声坊，存好要用的声音。
2. Ultron 窗口 → 设置 → 语音引擎选「电脑语音」→ 声音选「My own TTS server」。
3. 地址填声坊给出的 `/v1/audio/speech` 地址，声音名填刚才存的名字。
4. 只有某几种语言用它、其余用 Edge，在同一处勾选语言。

声坊没开或出错时，那一句自动改用 Edge 的声音，不会没声音。接口格式见 [voices.md](user-guide/voices.md)。

## 用 Style-Bert-VITS2 的声音

同一个设置里选「Style-Bert-VITS2」，填它的文件夹和模型名。Ultron 需要时才在后台启动它，只有这台电脑能连，退出时一起关掉。

声音模型的授权要自己确认。没有本人同意，不要克隆真人的声音。

## 显卡要留给 3D 软件或游戏

作者的显卡有 8 GB 显存，和虚幻引擎一起用。启动时 Ultron 会看剩余显存，自动挑大小合适的听写模型。想完全让出显卡，在 `%USERPROFILE%\.openjarvis\cloud-keys.env` 写：

```ini
ULTRON_STT_DEVICE=cpu
```

## AI

作者用 ChatGPT 套餐登录，没有另外的 API 密钥。

# FH-PixelMotion · 像素角色绑定与动画

给横版游戏开发者用的 Codex Skill，当前为 `0.2.0-alpha.3` 试用版。

**[下载 FH-PixelMotion 试用版 ZIP](https://raw.githubusercontent.com/FH1123/twosoul-skill/main/downloads/FH-PixelMotion-v0.2.0-alpha.3.zip)** · [安装与试用](#安装与试用)

FH-PixelMotion 帮你把角色插画做成可单独调整的像素图层，绑定骨骼，检查动画里的卡顿和断裂，最后导出游戏用的透明图集。已有分层或动画时，可以直接从需要修改的地方开始。

![小信使左右对照，右侧围巾摆幅更大，两边脚步同步](examples/courier/compare.gif)

小信使的两段跑步动画用的是同一套身体动作。**右侧只加大了围巾的摆幅，脚步和速度保持一致。** 可以下载[透明图集](examples/courier/run.png)和[播放参数](examples/courier/run.json)查看。

## 用自己的素材开始

| 你手上有 | 可以先做什么 |
| --- | --- |
| 一张角色插画 | 确定角色在游戏里的实际高度，制作分层和骨骼绑定，在场景里检查拼好的站姿。 |
| 已经分好的 PNG 图层 | 核对关节和遮挡，按你的动作参考试摆，再导出透明图集或序列帧。 |
| 一段 GIF 或 WebP | 找出停顿、跳帧和循环接缝，标出需要回看的帧。只有成片时，无法单独修改被遮挡的图层。 |
| 配套的 `.pixelmotion.zip` 移动工程 | 重开工程，调整图层、绑定或动作，另存新版并保留原件。 |

## 安装与试用

1. 解压安装包，在 Codex 中打开包含 `plugin.json` 的目录。脚本需要 Python 3.10 或更高版本和 Pillow。
2. 把下面这句话发给 Codex。

   > 请把 `skills/fh-pixel-motion` 安装到我的个人 Codex 技能目录，检查 Python 和 Pillow 依赖。保留我已有的版本和本地修改。

3. 新开对话，附上角色图。可以直接说明想改的地方和想保留的细节。

   > $fh-pixel-motion 把这个角色做成 96 像素高的横版角色。保留左右不一样的耳朵，先让我看看她站在游戏场景里的样子。

手头没有素材，也可以在解压目录试开[侠客示例工程](examples/runner/runner.pixelmotion.zip)。里面有 23 个图层、4 个移动动作，共 54 帧。

> $fh-pixel-motion 打开 examples/runner/runner.pixelmotion.zip，检查四个动作能否还原，保留原包。

## 当前限制

新角色目前只支持**侧身朝右**，从插画制作角色需要 Codex 环境支持参考图生图。复杂服饰的遮挡、手脚衔接和动作节奏仍可能需要手动调整。工程保存目前只覆盖[配套的循环移动动作](skills/fh-pixel-motion/references/project.md)。

接下来我会把重心放回自己的游戏，在实际制作中继续改进拆件、关节衔接和动画播放。遇到问题，可以告诉 Codex「整理这次的问题，先给我看」。只有你确认发送后，问题摘要才会进入[作者的私有反馈箱](skills/fh-pixel-motion/references/feedback.md#私有反馈箱)。反馈不附带原图、工程文件或聊天记录。

<details>
<summary>本地运行示例与图集参数</summary>

在解压后的根目录运行。输出目录请使用新名称。

```sh
python -m pip install -r skills/fh-pixel-motion/requirements.txt
python -B skills/fh-pixel-motion/scripts/run.py --from-wind 1 --wind 9 --out my-run
python -B skills/fh-pixel-motion/scripts/timing.py examples/courier/run.gif --loop
```

小信使的 `run.png` 为 4 列 × 4 行，每格 112 × 88 px，从左上角逐行读取。默认每帧 40 毫秒，定位点相对每格左上角为 (60, 80)。这些数值仅适用于该示例。

[绑定说明](skills/fh-pixel-motion/references/rig.md) · [动画检查](skills/fh-pixel-motion/references/review.md) · [工程格式](skills/fh-pixel-motion/references/project.md)

</details>

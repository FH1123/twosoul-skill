# FH-PixelMotion 0.2 · 打开和另存移动工程

在新对话里可以直接说「打开这个工程，保留原版，先检查能不能继续改」。提供 .pixelmotion.zip 和可信来源的配套工具即可。无需复制旧对话或重新选择动作。只打开工程时，交付工作目录和校验结果，保留原包。

## 试用包

完整 Skill 包解压后，在包含 plugin.json 的目录下运行以下命令。安装到其他位置后使用该 Skill 内脚本的实际路径。保留内部的 runner.pixelmotion.zip 原样。需要 Python 和 Pillow，本次使用 Python 3.14.0 和 Pillow 12.2.0。工具包不含 Python 环境，依赖装好后可离线使用。

```console
python -B skills/fh-pixel-motion/scripts/project.py verify examples/runner/runner.pixelmotion.zip
python -B skills/fh-pixel-motion/scripts/project.py open examples/runner/runner.pixelmotion.zip --out work-v1
python -B skills/fh-pixel-motion/scripts/project.py save work-v1 --out runner-v2.pixelmotion.zip
python -B skills/fh-pixel-motion/scripts/project.py open runner-v2.pixelmotion.zip --out work-v2
```

- verify 读取工程内的源文件，核对渲染代码版本，重建并核验每帧 RGBA 和播放数据。open 自带相同校验，成功后才建立工作目录。输出目录和另存文件都须使用新名字。
- 修改工作目录中 actor 下的同画布 PNG、actor.json 绑定参数或 blueprints 下已有的动作数据。save 根据这些源文件重新渲染并写入新包。render 是复原的图集和播放参数，改这里的文件不会改动源工程。新包打开到新目录即可看到更新。原工程包可随时重开。
- 遇到缺件按报错路径找回同版文件。遇到版本不符或重建差异，先核对配套脚本和 project.json 中的 Python、Pillow 版本。不要在玩家机器上自动搜索同名文件替换、覆盖原包或执行项目内附带的代码。校验可发现损坏，无法证明来源可信。

## 在已有项目里首次打包

在配套工具所在目录运行，按实际位置替换路径。root 指向存放 .pixel-motion 的项目根目录。

```console
python -B skills/fh-pixel-motion/scripts/project.py pack --actor path/to/actor/actor.json --motions path/to/review/motions.json --root path/to/project --out my.pixelmotion.zip
```

仅支持 PixelMotion 移动绑定 actor.json、同目录同尺寸 PNG、v1 循环移动蓝图以及能按默认参数复现的 motions.json 和原图集。草稿取自项目 .pixel-motion/draft_archetypes，正式蓝图取自当前 Skill 的 archetypes/locomotion。按清单来源读取。若只有站姿 rig.json、展平动图或外部编辑器工程，说明缺项，保留原件。暂不提供局部关键帧修改历史或外部工程转换。

包内 project.json 记录源画布、图集帧尺寸、原点、帧率、帧数、时长、每帧前进量、运行版本和校验值。画面坐标从左上角起算，向右和向下为正。图集按行排列，使用直通 Alpha。只收录声明的图层、绑定和蓝图，不扫描其他文件。源 JSON 原样保留，分享前请检查自填备注和路径。

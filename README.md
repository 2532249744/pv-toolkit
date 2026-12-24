# PV Toolkit

可独立使用的剪辑、动作和 Blender 渲染工具。使用自己的素材和工程，按需选择模块。

## 功能演示

![左侧为原始效果，右侧为启用防穿或飘带回摆后的效果](docs/demo/compare.gif)

[观看 1080p 视频](docs/demo/compare.mp4) · [逐帧数据](docs/demo/stats.csv) · [复测方法](docs/demo/README.md)

| 时间 | 演示 | 观察点 |
|---|---|---|
| 0–5 秒 | PV7 布料防穿 | 同一轨迹下，球体从布面后方顶起。关闭避让时有 112 帧相交，开启后为 0 帧。 |
| 5–10 秒 | MotionKit 飘带回摆 | 同一支架带动 7 条飘带。与刚性跟随相比，弹性回摆的最大末端偏移为 93.3 mm。 |

两段使用程序生成的测试网格和骨架，各取 150 帧。KCut 按 [剪辑计划](docs/demo/plan.json) 在第 150 帧切换镜头。结果只描述这组测试。

## 工具入口

| 模块 | 用途 | 入口 |
|---|---|---|
| KCut | 切点、节奏和响度分析，从 JSON 生成 Kdenlive 工程 | [剪辑说明](剪辑工具/使用说明.md) · [示例计划](剪辑工具/demo/plan.json) |
| MotionKit | 骨架动作微调、版本回退、发束模拟和相交检测 | [插件安装与骨架要求](动作工具/README.md) |
| FaceKit | 表情、眨眼与口型通道 | [使用说明](渲染器/FaceKit/使用说明.txt) |
| PV5 / PV6 | 发片 UV 分析、投影和动画导出 | [发片投影](渲染器/PV6/给其他模型加发片投影.md) |
| PV7 / StudioKit | 可编辑高模转印、布料、回摆与场景检查 | [工程准备](渲染器/README.md) |

## 快速检查

在 Windows PowerShell 中进入本目录。以下命令只显示帮助、列出剪辑主题或生成插件安装包。

~~~powershell
python .\剪辑工具\kcut.py tips
python .\pack_motion.py
python .\渲染器\PV6\attach_shadow.py --help
python .\渲染器\PV7\tools\pv7.py --help
~~~

剪辑端使用 Python 3.9 或更新版本，项目编辑依赖本机 Kdenlive、MLT 和 FFmpeg。声音分析另需 NumPy 和 SciPy。动画和渲染模块面向 Blender 5.3。各项依赖需自行安装。

## 源码范围

这里提供可复用的工具逻辑、文档和简短的合成示例。演示使用原创几何体，未包含第三方角色模型、原版工程、商业音视频或第三方软件。特定功能需要匹配的骨骼、形态键、材质槽和单位。请在工程副本上测试。

请使用有权使用的素材，并在分享自己的工程前检查其中的引用文件和嵌入资源。

## 许可证

PV Toolkit 采用 [GNU 通用公共许可证](LICENSE)（`GPL-3.0-or-later`）。你可以选择遵循第 3 版或自由软件基金会发布的任何后续版本。

允许商业使用。分发修改版时，须按 GPL 授权，随附许可证，并按其条款向接收者提供相应的源代码。

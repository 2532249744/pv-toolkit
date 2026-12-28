# PV 导演工具 · 1.24 公开版

用一份 JSON 计划描述镜头、表情、动作区间和剪辑，再对照自己拍出的画面检查。这里的 [10 秒计划](demo/plan.json) 是虚构的表演练习。仓库首页的视频用于测切点和复盘流程，两者没有对应关系。

## 第一次使用

用 Python 3.11 或更新版本，在仓库根目录运行以下命令。建议先创建独立的 Python 环境。编译表演轨和指导需要 NumPy，画面复盘还需要 OpenCV，音频分析和拟音使用 NumPy 和 SciPy。

~~~powershell
python -m pip install numpy scipy opencv-python
python PV导演工具/pv.py coach PV导演工具/demo/plan.json --frame 90 --focus eyes --intent 委屈
python PV导演工具/pv.py trace PV导演工具/demo/plan.json --frame 90 --out outputs/mouth.json
python PV导演工具/pv.py oner PV导演工具/demo/plan.json --style intimate --out outputs/one.json
python PV导演工具/pv.py compile outputs/one.json --out outputs/tracks.json
python PV导演工具/pv.py edit outputs/one.json --out outputs/cut
python PV导演工具/pv.py verify outputs/cut
~~~

先看指导中的 `summary`、`warnings` 和 `coordination.next`。诊断中先看 `issues`，再查 `channels` 里的各层贡献。编译结果 `performance_tracks` 是从第 1 帧开始的逐帧控制值，供自己的角色绑定读取。编辑时回到原计划。生成文件要求新名字，长镜头另存前需要父目录已存在。

这套命令不读取角色模型、搜索动作文件或启动 Blender。动作片段名称和方向由制作者提供。编译结果还需要按自己的骨架、形态键和材质做映射。相机路径是机位参数，使用时需要在自己的场景里实现跟随和对焦。[角色工作室](../渲染器/README.md) 可独立使用。

## 怎样调整一个眼神

示例的第 90 帧有悲伤提示、基础嘴角和左嘴角手调。把计划复制到自己的工作目录，保留其它通道，先只改左嘴角。

1. 用 `coach` 加 `--out outputs/before.json` 保存原来的诊断。对白镜头加 `--dialogue`，机位已经确认时加 `--locked`。
2. 在副本中把 `face.tracks.corner_L` 第 90 帧从 -0.16 调到 0。用相同源帧、意图和关注点重跑，加 `--before outputs/before.json`。比较左右嘴角和眉眼的配合。
3. 用 `trace` 区分 `expressions` 中的基础控制和自由轨，两者在目标绑定上可能共同作用。不要把两组数直接相加当成嘴角的位移。未提供的基础轨按未知处理。
4. 看第 141–171 帧。眼睛先转向，观察肩颈动作和机位有无抢在眼睛前面。需要调整时一次只改一项。判断唇缝和眼神是否自然，仍需对照实际画面。

`python PV导演工具/pv.py cards` 列出 32 种表演意图。用 `--focus eyes`、`mouth`、`body` 或 `camera` 切换关注点。`schema` 返回通道范围、预设、机位和剪辑选项。自由轨含 43 个面部通道，开启 `optics.enabled` 后增加 `pupil` 和 `spark` 两条倍率轨，中性值均为 1。材质端的折射、反光等参数需由接收端实现。

## 计划约定

| 字段 | 用法 |
|---|---|
| `format`、`fps`、`size` | 使用 `pv-film-1`，帧率为整数，画幅为偶数宽高。最后一个镜头的末帧决定计划长度。 |
| `shots` | 每镜有唯一的 `name` 以及含首尾的 `start` 和 `end`。从第 1 帧连续排起。相机轨的时间是镜头内 0 到 1 的相位。 |
| `segments` | 提供 `clip`、`start`、`end`，可选 `kind` 和 `mood`。按起始帧排列，混合段可重叠。没有对应动作就留空。 |
| `kind` | 支持 idle、walk、run、stop、turn、turn_in_place、other。只有已核对完整片段才标 `complete: true`，确认方向完全反转才标 `reverse: true`。 |
| `root_mode` | 用 travel 标明有世界位移，in_place 表示原地。工具不会修改根骨。 |
| `performance`、`face` | 提示的峰值按源帧指定，起落时长用秒。手调轨按源帧严格递增。样例同时演示两层。 |
| `accents` | 可选的视觉强调区间，填写 id、type、anchor、start、end，提示检查眼神遮挡。 |
| `assembly`、`soundtrack`、`post` | 剪辑、声音与调色。媒体入点、精剪时间和拍点从 0 算起。 |

### 一镜到底

`oner` 省略 `--out` 时只给提案。选 `intimate` 观察凝视到回望，`journey` 用于侧跟和收步，`world` 用于从环境推到表情。检查 `pending` 中未确认的动作、`holds` 中的相对停顿和 `warnings`。原始时长和手调轨保持不变，切点变化可能改变自动眨眼。若旧剪辑或分镜调色绑定了多个镜头，先另做一份可合并的计划。

~~~powershell
python PV导演工具/pv.py sight --guide
python PV导演工具/pv.py sight --guide side_run
python PV导演工具/pv.py oner PV导演工具/demo/plan.json --style journey
~~~

### 看实拍结果

~~~powershell
python PV导演工具/pv.py sight docs/demo/compare.mp4 --start 133 --end 162 --out outputs/review
~~~

打开输出目录中的“打开复盘.html”，可以切换源帧、检查运动变化、查看运镜卡。示例的切换从源帧 151 开始，对应剪辑端从 0 计数的第 150 帧。只想粗看长片可用 `--step 6`。比较切点或 A/B 时使用默认逐帧模式，在第二次运行时加 `--before outputs/review` 并换输出目录。

自己的画面可以加 `--plan`、`--intent` 和 `--take intimate`。只截取一段时，用 `--source-start` 对齐第一帧的源帧号。只对同一计划、速度、画幅与裁切做表演对照。用 `--regions boxes.json` 提供取样框，示例坐标需要按实际位置修改。

~~~json
{
  "boxes": {"head":[0.3,0.1,0.7,0.68], "mouth":[0.45,0.53,0.55,0.61]},
  "frames": {"90":{"eye_l":[0.37,0.27,0.46,0.36],"eye_r":[0.54,0.27,0.63,0.36]}}
}
~~~

坐标以左上角为原点，依次为左、上、右、下，范围 0–1。逐帧项仅覆盖当前帧，不做插值。也支持 body、brow_l、brow_r、iris_l、iris_r。不提供框时只评估画面整体。眼唇亮度与局部运动会受遮挡、光照和压缩影响，需结合报告中的选帧复核。

## 接到剪辑和交付

`edit` 生成的 `edit.kdenlive` 可在本机 Kdenlive 中继续编辑。它预留同目录下的完整无声 `film.mp4`。先看 `check.json` 和 `assembly.json` 中的源帧、精剪长度及切点。生成后如手动改过工程，`verify` 会报告与原计划的差异。回验仅核对 XML 结构和参数。

- `assembly.clips` 可按镜头名编排，`trim` 依次为头尾去掉的帧数。显式编排且有裁剪余量时，可用 `soundtrack.beats` 在允许范围内移动剪辑点。未显式编排时保留原片镜头边界。
- 自有音频文件用相对计划的路径。自动测拍依赖 FFmpeg 和 ffprobe。内置 air、cloth、impact、shutter 四种拟音默认仅列计划，给 `edit` 加 `--foley` 才写入对应 WAV。未生成的音频需在剪辑前补齐。
- `post.grade` 设置全局调色，`post.shots` 按镜头名叠加。亮度相加，其余项相乘，最后统一限幅。用 [KCut](../剪辑工具/使用说明.md) 检查最终媒体和响度。

已有完整成片可直接按规格放到工程旁。若有自己输出的 16 位 RGBA PNG 序列，按 `outputs/cut/frames/pv_000001.png` 连续编号。下列命令检查序列并打印编码方案。给第二条加 `--execute` 才会调用 FFmpeg 编码及 ffprobe 回验。输出为黑底合成的 BT.709 SDR H.264 无声视频，不覆盖已有文件。

~~~powershell
python PV导演工具/pv.py frames outputs/one.json outputs/cut
python PV导演工具/pv.py encode outputs/one.json outputs/cut
~~~

报告可能包含绝对路径、画面选帧和制作参数。请留在本机的输出目录中。指导卡提供项目编写的试拍建议及外部阅读链接，参考编号在各自的 JSON 文件内查询。工具不会自动访问外部材料。

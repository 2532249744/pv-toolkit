# Blender 渲染工具

## PV 角色工作室 1.2

从仓库根目录执行 `python pack_studio.py`，在 Blender 5.3 的偏好设置里选“从磁盘安装”，选择 `dist/pv_character_studio.zip`。需要重新打包时可用 `--out dist/v2` 指定新目录。

1. 在工程副本中进入物体模式，选中角色骨架或网格。按 N 打开侧栏，在“PV 角色”里选择“识别所选角色”。
2. 核对头部、双眼、面部、头发与服装的识别结果。材质分区允许手动覆盖。“保留原样”用于跳过材质，“仅跟随光照”用于希望保留贴图风格的自发光附片。
3. 选择取景与补充灯光，点“应用效果”。先用“暂时关闭场景布光”检查光照贡献，再独立比较精修。可以更新效果或恢复原样。

缺少眼骨、适用的纹理坐标或可识别的节点结构时，需核对提示并手动调整。已用时间线标记切换摄影机的场景不适用自动接管。插件不含角色、贴图或渲染引擎，不会自动把导演计划写到模型上。

## 场景工具

在本目录运行命令，使用 Blender 5.3。若不在默认安装路径，可将 BLENDER_BIN 指向 blender.exe。下列示例使用自备工程和示意物体名，请先替换。处理前另存副本。

## 场景和表情

~~~powershell
python StudioKit/run.py StudioKit/inspect.json --source local.blend
~~~

该检查只导出物体、材质和分类报告。报告放在 StudioKit/runs 下，默认忽略。FaceKit 支持相匹配的表情形态键，见[表情工具说明](FaceKit/使用说明.txt)。[表情示例](FaceKit/示例.json)不依赖音频或外部动作数据。

## 发片和投影

[PV5 的 fit_strands](PV5/flow.py) 依据网格自己的 UVMap 与指定槽位生成发丝方向属性。PV6 的[发片投影](PV6/给其他模型加发片投影.md)需要太阳灯和明确的材质槽。动画序列导出器保留在 [sequence.py](PV6/sequence.py)，仅在用户明确执行时输出文件。透明选项只控制场景胶片，合成器的背景仍由自己的工程决定。

## PV7

下列命令各自生成一份新工程，不执行渲染。请替换路径、网格名和从 0 起算的材质槽编号，输出文件不能已存在。

~~~powershell
python PV7/tools/pv7.py local.blend sculpt.blend --mesh Body --sculpt 0 1
python PV7/tools/pv7.py local.blend guard.blend --mesh Body --panels 1 --body 0
python PV7/tools/pv7.py local.blend cloth.blend --mesh Body --wind 0.9
~~~

- **高模**从所选材质区域生成可编辑的细分源，第一个槽在转印时额外加密。主网格需处于物体模式且不共享网格数据。雕刻源默认隐藏，显示后可编辑“自由雕刻”形态键，保留顶点顺序和属性。主网格的高模转印默认关闭视口预览。
- **避让**从自备网格分别选择衣料和接触表面，两组槽位不可重叠。假定模型以米为单位、Z 轴向上、向前为负 Y。不同体型需检查 [guard.py](PV7/tools/guard.py) 的中心和偏移参数。
- **布料**依赖已有主动作与可写入的 NLA 轨道。求解器读取 Dress_行_列 等骨骼链，用身体关节生成碰撞代理。所需命名见 [fabric.py](PV7/tools/fabric.py) 的 chain_id 和 sample。求解结果只适用于匹配的骨架。
- **头饰回摆**可用 --chains 传入自备 JSON，格式如 `[{"bones":["Chain01","Chain02"]}]`。按根至梢填写连续的未占用变形骨，参考头骨名为 頭。请先检查自身的动作、驱动和约束。

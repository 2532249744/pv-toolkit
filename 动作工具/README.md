# MotionKit

在仓库根目录运行 `python pack_motion.py`，再在 Blender 5.3 的偏好设置中选择“从磁盘安装”，载入 `dist/MotionKit.zip`。若已有同名安装包，可指定新的输出目录，例如 `python pack_motion.py --out dist/v2`。

## 从自己的工程开始

1. 另存测试副本，选中骨架或绑定的网格。按 N 打开 3D 视图侧栏，找到 MotionKit。先用“导出模型报告”检查识别到的骨骼和链条。报告会写入本机目录。
2. 编辑动作需使用米制单位、世界矩阵为单位矩阵的骨架、单槽单层 FK 动作。目标通道需为四元数旋转，不能有活动约束、驱动或冲突的 NLA 轨道。
3. 将[示例](示例.json)导入 Blender 文本编辑器，将 Joint 改为自己的骨骼名。面板中填写该文本块的实际名称，设好帧段并应用修正。动作会创建新版本，可退回上一级。
4. 检查接触时选中绑定网格，两组材质槽编号分别填写，例如衣料 1、身体 0。多项用英文逗号分隔，编号从 0 开始。报告记录相交面组合数。

## 适配范围

- 直接指定骨骼名的动作层可用于自建 FK 骨架。裙片操作按 Dress_行_列 命名识别，例如 Dress_0_0。列编号依环绕顺序递增，从前方开始。
- 发束按 Hair_组_序号 或 BHair_组_序号 分组，可加 .L 或 .R 后缀。每组至少两根连续父子骨。肩颈避让依赖上半身、首、腕和肘等 MMD 风格骨名。材质和关节约定不匹配时需适配。
- 自然度扫描与全身动捕映射另需匹配的 MMD 骨骼和指节命名，见 [natural.py](motionkit/natural.py) 和 [performance.py](motionkit/performance.py)。可选 [read_flow.py](read_flow.py) 仅用于把已有的兼容 FBX 转成 NPZ，依赖自备的 FBX Python 模块与 NumPy。

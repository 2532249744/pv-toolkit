# 如何复测

两个镜头均在 30 fps 下计算，单镜头 5 秒。左右分别显示原始状态和启用工具后的状态。演示使用原创程序几何体，使用 OpenGL 对求值后的网格与骨骼位置进行可视化，界面文字和曲线是演示叠层。

## 计算方式

- 布面和球体位于同一个网格的两个材质槽。按相同球心轨迹对比输入曲面与 PV7 动态防穿的输出曲面。使用三角面包围体层次结构逐帧求交。曲线记录相交三角面对数，正文统计至少一对相交的帧数。
- 7 条链使用相同支架和初始姿态。左侧为刚性跟随，右侧应用 MotionKit 的发束求解器。每帧记录 7 个末端相对于基准位置的三维距离最大值，换算为毫米。圈标连接当前偏移最大的端点和对应基准位置。偏移量用来显示回摆幅度，不是精度得分。
- CSV 的每行对应两个镜头中相同的局部帧序号，从 1 开始。KCut 计划中的时间线起点从 0 开始。

## 生成原始数据

在仓库根目录的 PowerShell 运行以下命令。需要本机安装 Blender 5.3。使用一个新的工作目录，避免覆盖之前的结果。

~~~powershell
$repo = (Get-Location).Path
$folder = Join-Path $repo ('local_assets/trial-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $folder | Out-Null
Push-Location $folder
try {
    & 'C:/Program Files/Blender Foundation/Blender 5.3/blender.exe' -b --factory-startup --disable-autoexec --python-exit-code 1 -P "$repo/docs/demo/sample.py" -- $repo
} finally {
    Pop-Location
}
~~~

该命令仅生成 samples.npz 和 stats.csv，不输出图片或视频。视频可视化的排版、着色与编码属于单独制作步骤。不同环境的浮点结果可能略有差异。

## 重新剪辑

计划文件按相对路径读取 guard.mp4 和 motion.mp4。可自备两段至少 5 秒的 30 fps 视频，与 plan.json 放在同一目录。在仓库根目录运行以下命令并使用新工程文件名。

~~~powershell
python 剪辑工具/kcut.py project docs/demo/plan.json local.kdenlive
~~~

公开示例只包含最终动图、合成视频、计划和复测数据。原始两段视频单独打包给本地剪辑使用。

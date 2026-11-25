# 战斗陀螺 · CadQuery 重建

6 个零件已用独立的 CadQuery 建模程序重新构造，单位为 **mm**。可直接查看 `STEP/` 中的实体；修改尺寸时编辑 `parameters.json` 与 `models.py` 后重新运行。先阅读 [几何校验报告](几何校验报告.md)，其中说明了 1 号凸轮平台与原 STL 的局部差异。

本目录可单独复制使用。`reference/STL/` 保存了原始网格的副本，校验过程不依赖工作区中以前生成的图册或 STEP。建模本身不读取这些网格副本。

需要在 SolidWorks 中重新建立原生特征树时，可使用新增的 [SolidWorks 建议建构顺序](SolidWorks_建议建构顺序.md)。文档逐件列出草图、尺寸、操作顺序及依赖；它是基于已验证几何推导的实施方案，尚未在 SolidWorks 内运行。

## 快速运行

本次使用 Python 3.12、CadQuery 2.8.0 和 OCCT 7.9.3。工作区中已经配置好 `.cad-venv`，从本目录运行：

```bash
../../../.cad-venv/bin/python build.py
../../../.cad-venv/bin/python validate.py
../../../.cad-venv/bin/python make_report.py
```

也可以只构建和校验指定零件，例如：

```bash
../../../.cad-venv/bin/python build.py 2 6
../../../.cad-venv/bin/python validate.py 2 6
```

在其他电脑上建立环境：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python build.py
python validate.py
python make_report.py
```

Windows 的环境激活命令为 `.venv\Scripts\activate`。实际运行路径请使用系统对应的 Python。上述依赖需有对应平台的二进制安装包；本次只在当前 macOS 环境验证运行。

重新构建会覆盖对应 `STEP/`、`STL/` 和 `validation/part_XX_build.json`；验证会更新数值结果；生成报告会更新图表与报告。因此修改参数前可先复制整个目录保留基准版本。原 STL 副本无需修改。

## 修改参数

`parameters.json` 的 `part_01` 到 `part_05` 分别对应各件。

```json
"bore_radius": 7.25
```

例如，把 2 号的 `bore_radius` 从 7.25 改为 7.45，孔径会从 14.5 变成 14.9 mm。运行 `build.py 2` 后即可得到修改后的 STEP。`validate.py 2` 仍然与原 STL 比较，因此此时报告会反映有意修改后的差别。

6 号采用 5 号的基础尺寸并关于 XZ 平面镜像。需要单独修改 6 号时，在 `part_06.overrides` 中写入覆盖参数，例如：

```json
"part_06": {
  "mirror_of": "part_05",
  "mirror_plane": "XZ",
  "overrides": {
    "window_width": 5.0
  }
}
```

3、4 号的 `base_rz` 是主体的回转截面，点的格式为 `[半径, 高度]`，按轮廓顺序连接后闭合。改动点列时应保持轮廓不自交。`models.py` 中可以修改特征的增加、删除和建模顺序。

参数用于尺寸驱动的重建，不是带完整约束求解器的任意形状配置系统。改变半径、槽宽、高度时需同时满足壁厚、相邻台阶及布尔交叠关系；部分相互依赖的高度仍在 `models.py` 中明确写出。大幅改变比例或特征数量，需要相应调整脚本，不能保证所有数值组合都可生成。已对增大 2 号孔半径、独立修改 6 号窗宽完成重新生成和几何探针检查，结果见 `validation/parameter_edit_check.json`。

## 各件的重建步骤

| 零件 | 建模程序中的主要步骤 |
|---|---|
| 1 | 外壳旋转体 → 四凸耳外轮廓与 R1 圆角 → 顶部凹槽、套筒 → 分级孔 → 周向凸轮放样与卡口斜顶 → 上部主内唇、低位止挡及 R0.4 圆角 |
| 2 | 环形主体与锥形顶凹槽旋转 → 底部四瓣凹槽与 R1 平面圆角 → 底口 C0.4 → 四凸耳 → 重切中心孔 |
| 3 | 台阶主体旋转 → 上轴和双耳分别倒角后合并 → 四个带 R0.4 转角的底部弧形盲槽 |
| 4 | 底锥、台阶、中心凸台与底部盲孔旋转 → 两侧缺口 → 两根卡臂和斜钩 |
| 5 | 带锥面及内台阶的主体旋转 → 四向键形孔 → 底口倒角 → 四个带方向性斜边的窗口 |
| 6 | 5 号同构实体关于 XZ 平面镜像；允许独立覆盖尺寸 |

2 号底部四瓣凹槽有一处内转角在原网格中没有 R1 圆角，程序保留该不对称处，参数为 `pocket.preserve_missing_corner=true`。5、6 号斜窗的方向相反，不能仅复制同一实体代替两件。

## 在 SolidWorks 中使用

1. 打开 `STEP/part_XX_rebuilt.step`，按 mm 导入实体。
2. 如 SolidWorks 提示，可运行导入诊断，检查实体与曲面。
3. 可以继续添加孔、切除、凸台、移动面等特征；要按本项目的重建逻辑改变基础尺寸，建议在 CadQuery 修改后重新导出。

STEP 保存解析 BRep 几何。本项目没有生成含原生草图和特征树的 `.SLDPRT`，也没有恢复原作者的特征顺序、草图关系和尺寸约束。CadQuery 源码是本次**新建立的可编辑建模步骤**。本机没有 SolidWorks，交付结果已经用 OCCT 重新读取验证，但没有在 SolidWorks 内部做导入测试。

如果安装了 CQ-editor，可打开 `cq_editor.py`，将 `PART` 改为 1–6 并运行，以查看模型；参数仍由 JSON 和 Python 源码控制。CQ-editor 不属于本次必需依赖，本机未安装或验证其界面。

## 坐标与数据

每件模型采用自己的拟合几何轴作为 XY 原点，底面 Z=0，保持源 STL 的 XYZ 朝向。原坐标中的拟合原点及 SHA-256 见 `reference/source_manifest.json`。需要回到原 STL 位置时，对新模型加上该表的 `original_origin_mm` 平移向量。

STL 没有单位、解析曲面、原始草图和公差信息。本次按用户确认的 mm 反推名义尺寸。重新构造的圆柱和圆锥通常比原 STL 的内接多边形略大，因此体积存在很小的正差，不能将这类差别解释为制造公差。

## 文件目录

- `STEP/`：6 个重建的实体 STEP。
- `STL/`：从新 CAD 生成的细化 STL，用于独立几何比较。
- `models.py`、`parameters.json`：模型定义与参数。
- `build.py`：构建、导出、STEP 重新读取检查。
- `validate.py`：双向表面距离、体积尺寸及截面比较。
- `make_report.py`：重建模型图、截面对比及中文报告。
- `check_edits.py`：参数修改的独立检查，不改动交付参数与实体。
- `cq_editor.py`：可选的 CQ-editor 入口。
- `validation/summary.json`：汇总结果；逐件 JSON、NPZ 保存完整记录。
- `reference/`：源网格副本、名称、哈希、坐标及特征高度清单。
- `preview/`：可直接查看的静态 PNG。

所有最大表面偏差均为有限采样估计，不是严格的连续曲面 Hausdorff 上界。1 号局部差异、比较设置和数值含义以 [几何校验报告](几何校验报告.md) 为准。

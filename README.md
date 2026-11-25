# SPIN LAB · 战斗陀螺实验室

**35 份 STEP 零件模型，以及用于预览、组合装配和三维战斗模拟的本地程序。** 模型按 part1–part6 分类，包含中心主体、A–I 战斗环、烈风天翼 S、锁轴／顶盖、上侧配合件和一体陀尖底座，单位为毫米。

[下载可直接运行的发行包](https://github.com/line-ar-line/beyblade-lab/releases/latest) · [查看零件目录](STEP零件库/零件目录.md) · [详细使用说明](docs/使用说明.md)

- **零件预览**：查看三维外形、尺寸、体积和估算物性，下载 STEP，导入本地 STEP 检查模型。
- **五槽装配**：为 A/B 两套陀螺替换中心主体、战斗环、上侧配合件、锁轴／顶盖和底座，使用爆炸视图检查配合。陀尖与 part4 底座为一体，占用同一个槽位。
- **三维模拟**：由本机 MuJoCo 后端计算单陀螺自转和双陀螺碰撞，网页显示倾倒、章动、离地和碰撞过程；支持有限平面和带围墙的浅碗场地。
- **继续建模**：提供覆盖全部 35 件模型的 11 类生成器入口，在独立副本中输出 STEP 和验证数据。

## 下载使用

从 [Releases](https://github.com/line-ar-line/beyblade-lab/releases/latest) 下载独立 ZIP 并完整解压。发行包已包含构建后的网页，预览和装配需要 Python **3.12 或以上**及支持 WebGL 的桌面浏览器，无需 Node.js 或 CAD 环境。

在解压目录运行：

```sh
python3.12 启动实验室.py --preview-only
```

首次使用三维模拟时，安装物理依赖，再启动完整程序：

```sh
python3.12 启动实验室.py --setup
python3.12 启动实验室.py
```

`--setup` 创建本地 `.runtime-venv` 并安装 MuJoCo 等依赖，需要联网。以后启动现有模型预览和交互模拟可离线运行。Windows 可将 `python3.12` 替换为 `py -3.12`；发行包也提供 `.bat` 和 macOS `.command` 快捷入口。

## 从源码运行

源码仓库保留模型、网页与后端源码、建模脚本和必要资源。`dist/` 和 STEP 解析器的 `public/vendor/` 由构建生成，因此首次克隆需要 **Node.js 22+、pnpm 和 Python 3.12+**。

```sh
git clone https://github.com/line-ar-line/beyblade-lab.git
cd beyblade-lab/陀螺实验室
pnpm install --frozen-lockfile
pnpm build
cd ..
python3.12 启动实验室.py --preview-only
```

浏览器默认打开 <http://127.0.0.1:5186/>。模拟环境的安装与启动沿用上一节的 `--setup` 和无参数启动命令；完整程序还会在 `127.0.0.1:5187` 启动物理服务。

## 当前模拟范围

当前零件请选择“计算方式”中的 **“快速预览”**，该模式使用凸包接触，会简化战斗环的凹口和弯钩。当前 35 件缺少经过验收的 CAD-loft 外缘描述，无法启用“CAD 外缘细分”。

质量和惯量按 PLA／PLA+ 的均匀密度情景估算，实际打印质量、填充结构和接触参数仍需测量标定。现有模拟适合观察运动和比较参数变化，尚不能给出可靠的实物胜率排名。

## 目录与建模

| 路径 | 内容 |
|---|---|
| `STEP零件库/` | 35 份模型与零件目录，标明当前件和历史版本 |
| `陀螺实验室/` | 网页、MuJoCo 后端、已发布模型资源和测试 |
| `过程资料/` | 保留各生成器所需的源码、参数、STL、元数据和缩略图 |
| `建模资源/` | 基准缩略图和烈风最终环接触分块 |
| `建模工具.py` | 家族列表、输入检查和隔离建模入口 |
| `docs/使用说明.md` | 环境安装、装配、模拟、开发与建模操作 |

预览和装配直接使用模型资源；修改几何时再安装 `requirements-cad.txt` 中的可选依赖。输入检查仅使用 Python 标准库：

```sh
python3.12 建模工具.py --list
python3.12 建模工具.py --check-inputs
```

STEP 可由 SolidWorks 打开后另存为 SLDPRT 并编辑导入实体；文件包含实体几何，未附带 SolidWorks 原生参数特征树。

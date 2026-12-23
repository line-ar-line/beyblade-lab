# SPIN LAB · 战斗陀螺实验室

**在本机用 STEP 零件组装陀螺，观察平地自转和双陀螺碰撞。** Spin Lab 提供 45 份模型，包括 40 份当前配件和 5 份历史版本。网页负责三维显示，Python 和 MuJoCo 在本机计算刚体运动。

[下载可直接运行的发行包](https://github.com/line-ar-line/beyblade-lab/releases/latest) · [查看零件目录](STEP零件库/零件目录.md) · [详细使用说明](docs/使用说明.md)

- **零件库与装配台**　导入 STEP、STP 或 STL，保存 A、B 两套装配。12 款战斗环均有原版和双片槽版，SKF AS3047 钢片按两片成组装卸。
- **设计评估**　输入打印件和配重的实测质量，查看整机质量、高度与绕轴转动惯量。
- **自转测试**　搭配 4 款主体和 3 种陀尖，回放三维姿态和转速、倾角曲线，记录实测时间并导出 CSV。
- **对战模拟**　设置发射条件、场地、摩擦与回弹，慢放查看倾倒和碰撞。暂停后可选取一次接触，逐步缩小计算步长复核能量收支。
- **参数化建模**　通过 13 个建模入口生成 STEP，包含 J 三翼抬升环、双片槽环和配重总成。

## 下载使用

下载 [独立运行包](https://github.com/line-ar-line/beyblade-lab/releases/latest) 中的 `spin-lab-standalone-v1.0.0.zip` 并完整解压。使用支持 WebGL 的桌面浏览器。Python 3.9 及以上可预览、装配和播放内置的 4800 转/分自转示例。

在解压后的项目根目录启动预览。

```sh
python3 启动实验室.py --preview-only
```

自行运行自转测试和对战模拟需要 Python 3.12 及以上。第一次运行时用 `--setup` 联网安装物理依赖。之后只需执行第二行命令。

```sh
python3.12 启动实验室.py --setup
python3.12 启动实验室.py
```

Windows 可将 `python3.12` 换成 `py -3.12`。安装完成后也可双击 macOS 的 `.command` 或 Windows 的 `.bat` 启动。运行时保持终端开启。

## 从源码运行

源码仓库保留模型、网页与后端源码、建模脚本和必要资源。`dist/` 和 STEP 解析器的 `public/vendor/` 由构建生成，因此首次克隆需要 **Node.js 22.13+、pnpm 和 Python 3.12+**。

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

内置战斗环请使用「快速预览」。它用凸包近似接触外形，遇到凹口、弯钩时可能改变接触位置。「CAD 外缘细分」需要另行提供经过校验的外缘数据。

软件默认按均匀材料估算质量与惯量。打印后可分别称量环体和两片钢片，录入装配台。模拟中摩擦与回弹取决于所设参数，实物表现还需用实测数据校准。

## 目录与建模

| 路径 | 内容 |
|---|---|
| `STEP零件库/` | 45 份模型与零件目录，按配件和版本索引 |
| `陀螺实验室/` | 网页、MuJoCo 后端、已发布模型资源和测试 |
| `过程资料/` | 保留各生成器所需的源码、参数、STL、元数据和缩略图 |
| `建模资源/` | 基准缩略图和烈风最终环接触分块 |
| `建模工具.py` | 家族列表、输入检查和隔离建模入口 |
| `docs/使用说明.md` | 环境安装、装配、模拟、开发与建模操作 |

修改几何时安装 `requirements-cad.txt` 中的 CAD 依赖。列出生成器和检查输入只需 Python 标准库。

```sh
python3.12 建模工具.py --list
python3.12 建模工具.py --check-inputs
```

SolidWorks 可打开 STEP 并另存为 SLDPRT。若要按原始参数调整形状，可修改对应的建模脚本后重新生成。

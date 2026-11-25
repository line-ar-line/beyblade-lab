# SPIN LAB · 战斗陀螺项目

本地运行的战斗陀螺设计与预览项目：STEP 零件库、可替换的 A/B 组合装配，以及由本机 MuJoCo 后端计算的三维刚体实验。网页负责模型与运动画面的渲染。

当前主库包含 **35 份不同 STEP**。四款新 part1 为 **P1-LC、P1-MC、P1-HC、P1-TW**，总高均为 **17.10 mm**，保留原安装接口，使用不同腹部曲面与质量分布。B01–B05、R01–R08、T01–T06 已撤下。

## 快速入口

| 入口 | 内容 |
|---|---|
| [陀螺实验室使用说明](陀螺实验室/README.md) | STEP 预览、组合装配、三维实验、质量校准 |
| [STEP 零件目录](STEP零件库/零件目录.md) | 按 part1–part6 分类的 35 件模型 |
| [四款光顺 part1](汇报/2026-11-24_四款光顺part1.md) | 曲面、接口、重心与物性说明 |
| [今日打印清单](打包归档/今日打印_2026-11-25_part1与盖子/00_今日打印清单.md) | 新 part1 与 P3/P5 盖类件，建议数量与打印朝向 |
| [今日打印包](打包归档/今日打印_2026-11-25_part1与盖子.zip) | STEP、细分 STL、预览与打印记录表 |
| [战斗环 A–I 与烈风天翼 S 最终版](打包归档/战斗环_A-I_烈风天翼S最终版_STEP.zip) | 战斗环 STEP 打印包 |
| [项目进展汇报](汇报/项目进展汇报.md) | 初版打印反馈与战斗环设计 |
| [演说版 HTML](汇报/战斗陀螺_演说版.html) | 下载后在本地浏览器打开 |

## 启动

需要 **Node.js 22 或以上、Python 3.12**。网页与后端均只监听本机 `127.0.0.1`。

macOS 可以双击 [启动陀螺实验室.command](陀螺实验室/启动陀螺实验室.command)。已安装 Node.js 和 Python 3.12 时，脚本会按需安装依赖、启动两个服务并打开浏览器。保持该启动终端运行。

也可以手动启动。在仓库根目录创建 Python 环境：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r 陀螺实验室/requirements-native.txt
```

终端一，启动物理后端：

```sh
cd 陀螺实验室
../.venv/bin/python -m backend
```

终端二，安装网页依赖并启动：

```sh
cd 陀螺实验室
pnpm install --frozen-lockfile
pnpm dev
```

浏览器打开 **http://127.0.0.1:5186/**；后端健康检查为 **http://127.0.0.1:5187/health**。Windows 的 Python 环境命令使用 `.venv\Scripts\python.exe`。未安装 pnpm 时，也可用 `npm install` 和 `npm run dev`。

在“零件库”筛选“中心主体”，选择 LC / MC / HC / TW 可单件预览；在“装配台”替换中心主体，可查看完整陀螺。窄窗口下，三维视口位于零件列表上方。

## 构建与检查

在 `陀螺实验室` 目录执行：

```sh
pnpm build
pnpm test
../.venv/bin/python -m unittest backend.test_physics -v
```

模型已经预生成，正常预览与模拟无需安装 CAD 生成依赖。若需要重建显示网格、校验曲面或运行模型发布回归，在仓库根目录另外安装：

```sh
.venv/bin/python -m pip install -r requirements-cad.txt
.venv/bin/python -m unittest discover -s 陀螺实验室/tests -p test_publisher_normals.py -v
.venv/bin/python 陀螺实验室/scripts/build_library.py
```

生成器从 `STEP零件库`、配套过程资料及预览图重建网页资源。它遵守 `陀螺实验室/library-policy.json`，不会把已撤下的 B/R/T 系列重新加入当前目录。不同日期的验收脚本检查对应历史版本；不要将旧快照的验收条件当作当前版本要求。

## 仓库内容

```text
陀螺实验室/       React + Three.js 网站、MuJoCo 后端、测试与已发布模型
STEP零件库/       当前 35 件 STEP，按配件与版本分类
过程资料/         建模脚本、当前发布所需 STL、预览及校验记录
汇报/             Markdown、HTML 汇报与制作资料
打包归档/         当前选定的打印交付包
原始与参考模型/   原始 STL 与外环参考
requirements-cad.txt  可选 CAD 生成与校验依赖
```

本仓库保存当前可用版本。几 GB 的旧实验轨迹、冻结引擎、弃用件归档、安装依赖、缓存及部分重复图纸导出仅保留在原本地工作区，未纳入 Git。部分历史报告中的链接指向这些本地归档；当前网站、模型下载与上述测试不依赖它们。详细上传范围见 [上传说明](过程资料/GitHub上传准备_20261125/上传说明.md)。

## 模型与实验状态

单位为 **mm**，用户打印材料为 **PLA / PLA+**。初版已获部分配合关系的实物适配反馈，新主体和新战斗环仍需打印验证。质量与惯量目前按 CAD 实体和均匀密度估算，可在网站中输入实测质量校准。

每套陀螺在后端作为一个六自由度刚体，零件共享同一姿态。有墙时可以碰撞围墙；越过墙顶并飞到外侧后结束实验。当前战斗环使用凸包快速预览，浅碗接触法向和完整战斗准确性仍需验证；尚无足以证明某个组合胜率更高的结论。详见 [三维物理说明](陀螺实验室/docs/physics3d.md)。

STEP 可导入 SolidWorks 后保存为 SLDPRT 并继续编辑实体，不含 SolidWorks 原生特征树。建模脚本与当前光顺曲面验证保留在过程资料中。

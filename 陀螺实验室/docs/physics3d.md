# 本机三维陀螺动力学

> 2026-11-24 当前库状态：B、R、T 研究系列已全部撤下。本文中涉及这些系列的接触描述和验证是历史研究记录；当前 31 件目录没有已验证 CAD-loft 外环，网页不会据此提供其配件或对战排名。


当前对战由本机 **MuJoCo 3.17.0 的原生 C 求解器**计算，Python 负责装配物性、会话和 WebSocket，网页接收姿态后绘制。每枚完整陀螺是一个带自由关节的三维刚体：3 个平移自由度、3 个旋转自由度，使用四元数表示姿态。

倾斜、章动、重力进动、离地、翻倒和环触地都来自刚体运动方程与三维接触。程序没有指定倾倒动画、保持竖直约束或预设的向心加速度。旧 `src/lib/physics.ts` 的 2.5D 模型保留作历史资料，当前 native 对战不调用它。

## 运行与验证

在 `陀螺实验室` 目录运行：

```sh
/Users/linearline/工学创新实践/.cad-venv/bin/python -m backend
```

服务只绑定 `127.0.0.1:5187`。`GET /health` 返回引擎版本及协议；`/ws` 提供每个连接独立的物理会话。Python 环境已经安装依赖；需要重新安装时可在工作区根目录运行：

```sh
uv pip install --python .cad-venv/bin/python -r 战斗陀螺项目/陀螺实验室/requirements-native.txt
```

物理与协议测试在 app 目录执行：

```sh
/Users/linearline/工学创新实践/.cad-venv/bin/python -m unittest backend.test_physics backend.test_models backend.test_experiments -v
```

测试覆盖无力矩主轴稳定、完整非对角惯量的世界角动量、重力接触进动、低自旋倒伏触环、碰撞与耗散、真实高度场下坡滚动、30,000 RPM 时间步、场内初始位置、物性变换和 WebSocket 重置隔离。

测试还验证有限平盘外真实下落、滑动/扭转/滚动损耗、零摩擦无隐藏损耗、地面与环间接触独立、越墙冻结、称重缩放完整惯量、孔隙分解与实际缓存快照、任意非对角惯量下空气阻力耗能、半步与薄翼高速接触、复合尖的分层跃变、几何飞行判别、采集开关不改变轨迹、共同随机发射、三种公平资源、无效计划、日志恢复及种子聚类统计。

测试直接加载已发布的三款真实陀尖、两款新中心主体和两款不同战斗环，并检查宽球冠在 60° 倾角时关闭完整解析球、恢复截断球冠接触。三款陀尖与烈风天翼最终环的额外 2 秒跑测记录在 `backend/real_asset_validation.json`：当前默认参数下，构建约 71–91 ms，2 秒物理计算约 181–204 ms；这些数据来自本机单会话，实际耗时随碰撞和接触数量变化。

## 物性与坐标

输入零件及装配位置使用 mm，Euler XYZ 旋转使用度，与 Three.js 的 `Euler(..., 'XYZ')` 一致。求解器内部采用 m、kg、s。密度单位为 g/cm³。

每个零件的体积、源坐标质心和绕自身质心的完整 3×3 惯量张量经过装配旋转。总质心由质量加权得到，再用平行轴定理将各零件惯量移至该总质心：

`I_total = Σ(R_i I_i R_iᵀ + m_i (|r_i|² E − r_i r_iᵀ))`

MuJoCo 的显式惯量放在总质心处。相互连接的五类零件合并为一个刚体；同一陀螺内部没有零件间接触，也没有卡扣松脱。隐藏某个零件仅影响网页显示，所选零件仍参与装配质量和碰撞。

输出 `position` 是**装配源坐标原点的世界位置**，不是总质心。输出 `quaternion` 顺序为 **[w, x, y, z]**；Three.js 应转换为 `(x, y, z, w)` 后应用到整组装配。`linearVelocity`、`angularVelocity` 是世界坐标速度，`omega` 是世界角速度在当前轴线上的投影，`rpm` 是该投影换算的有符号 RPM。`tilt` 是轴线与世界竖直方向夹角，单位度。

缺少完整惯量的旧导入件采用均匀外包盒估算，并在 `diagnostics` 显示；无效的质量或惯量会阻止启动。

`AssemblyConfig.massOverridesG` 以 **part.id** 为键，允许单件称重 0.05–1000 g；完整中心惯量按质量同比缩放，CAD 质心不变。这仍假设质量按原 CAD 均匀分布，不能据此声称已经测得打印填充的真实质量分布。原始 CAD 质量、选用质量、质心和张量都记录在帧的 `assemblies[].components`。

## 三维碰撞与陀尖

交互默认使用每个零件一个三维凸碰撞体，每个凸包最多 160 顶点；这会填平孔和凹翼，只能用于快速预览/初筛。原外观与 CAD 物性保持独立。

`collisionGeometry={"method":"coacd","quality":"study","roles":["ring"]}` 启用 CoACD 1.0.14 的闭合有向源网格分解。preview 默认 32 块、凹度阈值 .04，study 默认 64 块、阈值 .02，最多 128 块；块预算可能先耗尽，因此请求阈值不等于已保证的接触误差。源网格、策略、软件版本确定缓存键，实际凸数组另记 `geometryHash`。轴孔探针被虚填会拒绝该策略；质量、质心和惯量始终来自原 CAD/称重，绝不由这些近似凸块计算。

`useCadPartitions:true` 可为具有 `nativeContactMeshes` 的环试验中心与外扇区分区预算。当前 Gale 的 32/64/128 总块分区都没有优于同预算全件分解，**默认关闭**。不能因“做了更多分体”便宣称几何更准。

离线 `python -m backend.collision_audit mesh.json --quality study --samples 30000 --surface-samples 12000 --output audit.json` 分别测联合体虚填/漏料与向外法线可达表面的距离。各凸块体积之和包含重叠，不能当成联合体填充误差。30,000 点 Gale 全件审计的攻击带虚填，32/64 块分别约 24.7%/14.25%；可达外面 p95 距离约 1.10/.80 mm。128 块也仍有约 .70 mm 的 p95 偏差。这些设置明确仍属近似，复杂翘尾的胜负需做碰撞代理敏感性，不能直接给出可靠排名。审计统计是采样结果，不是全局 Hausdorff 保证。

新陀尖使用目录中的 `tipContact` 源坐标参数：

- 平尖：在接地柱顶截断上部网格，以解析圆柱计算平底和圆周接触。
- 小球尖、大球尖：按球冠上界将网格分成上部与真实球冠，避免把整个底座的凸包连到底尖，产生错误的斜锥外壳。
- 当浅碗局部法线对应的球切点仍落在真实球冠范围内，地面接触使用解析球；此时球冠网格的地面碰撞关闭，避免重复约束。超出范围时关闭解析球，改用真实球冠网格与地面接触。切换只改变接触几何，不改位置、姿态或速度。
- 解析球仅能接触地面；陀螺之间和墙面始终使用截断后的实际球冠网格，因此完整球的上半部不会制造不存在的撞击。

原始 `part4` 是底座结构，本身没有新设计中的突出陀尖；选用它时以实际底座网格接触，后端不会附加一个虚构尖点。

研究 T01/T02/T03/T05 的复合足使用 `nativeContactRadialProfile` 的真实实心 r(z) 剖面，每对相邻高度形成独立 64 边短截锥；同高度的半径跃变不会跨层连凸包。足部只到真实封孔面 Z=.65 mm，以上原轴孔与接口在独立闭合 upper 网格中，双方均从受限 `/meshes/` 路径读取并核验 SHA-256。T05 的球极比外环底低 .25 mm，CAD 支撑切换约 6.5602°，没有用一个完整球覆盖外环或把球极斜连到外缘。

4 种复合足×244 姿态的独立检查重建了 MuJoCo 编译后的实际 `mesh_vert` 和 `geom_xmat/xpos`，0–15° 支承误差最大 .002073 mm；upper 在这些姿态下至少高于足部最低点 2.751 mm。当前 mesh 接触 margin 为 .01 mm，另列为接触参数，没有混进几何误差。

## 场地、摩擦与损耗

`surface` 可选 `bowl` 或 `flat`。默认是 129×129 采样的三维浅碗高度场，`h(x,y) = bowlDepth × min((x²+y²)/radius², 1)`。`flat` 使用半径为 R 的有限解析圆柱盘，顶面 Z=0；此时储存的 `bowlDepth` 不参与几何或地面法线。深度为 0 的碗也使用该有限圆盘。平盘外没有无限平面支撑。

围墙由 64 段实体构成，内沿半径为 R，厚度 8 mm，顶面位于场地边缘高度加 `wallHeight`。默认半径 **330 mm**、围墙高度 **120 mm**。重力作用于真实三维质心，地面法线与接触冲量产生平移、转动和进动。

MuJoCo 原生高度场具有矩形边界，因此碗形在圆 R 外保留数值背景延伸。这部分不作为可继续模拟的外场：质心出场后立即结束并冻结，不模拟外部落地或重新入场。若后续需要完整的飞出后运动，需要另行生成真正有限的圆形碗碰撞体。

初始位置按倾斜后的几何 XY 包络径向限制在场内；初始高度由真实旋转几何相对于场地表面的最低间隙计算。网页应使用初始帧同步发射位置标记。

地面与撞击接触分别设置参数。地面采用独立临界阻尼接触，`restitution` 只控制陀螺之间及围墙撞击。MuJoCo 的几何优先级保证地面接触不会混入战斗环的恢复或摩擦设置。

| 参数 | 含义 | 默认值 | 后端范围 |
|---|---|---:|---:|
| `surface` | 场地形状 | `bowl` | `bowl` / `flat` |
| `radius` | 场地内沿半径 | 0.33 m | 0.06–2 m |
| `wallHeight` | 边缘地表以上围墙高度 | 0.12 m | 0–1 m |
| `bowlDepth` | 碗底至边缘的高度差 | 0.025 m | 0–0.25 m |
| `friction` | 地面滑动摩擦系数 μ | 0.20 | 0–2 |
| `collisionFriction` | 环间/围墙切向摩擦系数 | 0.18 | 0–2 |
| `torsionalFriction` | 地面扭转摩擦长度 | 0.00003 m（0.03 mm） | 0–0.01 m |
| `rollingFriction` | 地面滚动摩擦长度 | 0.00001 m（0.01 mm） | 0–0.01 m |
| `restitution` | 环间/围墙名义法向恢复参数 | 0.60 | 0–1 |
| `spinDrag` | 旋转粘性阻尼的标度 | 0.04 s⁻¹ | 0–10 s⁻¹ |

扭转与滚动摩擦长度独立于滑动 μ。其单独约束上界近似为 `|Ft| ≤ μ Fn`、`|τtorsion| ≤ torsionalFriction × Fn`、`|τroll| ≤ rollingFriction × Fn`；椭圆摩擦锥还会耦合各方向约束。后两项带长度单位，不能当作 0–1 的无量纲系数。

地面接触维数按启用项选择：全部摩擦为 0 时 `condim=1`，仅滑动为 3，加扭转为 4，加滚动为 6。环间/围墙在 `collisionFriction=0` 时使用纯法向 `condim=1`，否则为 3。这样关闭全部摩擦时不会残留扭转或滚动耗散。

原生 MuJoCo 会将已启用接触维度的摩擦参数夹到至少 **1e-5**。后端显式将低于该值的正设置归一化，并通过帧中的 `arena` 返回有效值、`diagnostics` 解释变化。启用滚动必须使用 6 维接触，因此 `rollingFriction>0` 时扭转长度至少为 1e-5 m；启用扭转/滚动而滑动 μ=0 时，原生滑动维度也至少为 1e-5。要真正关闭某类维度，应选择前述维数允许的组合。

## 恢复参数与能量

名义恢复参数 e 采用线性阻尼振子的近似关系：`ζ = −ln(e) / sqrt(π² + ln(e)²)`，e=0 时采用临界阻尼 ζ=1。当前固定自然频率 `ωn=2000 rad/s`，用 MuJoCo 直接刚度/阻尼格式 `solref=[−ωn², −2ζωn]`。这一方式使接触刚度随 e 保持固定，避免旧的正时间常数格式在 e 接近 1 时隐含刚度急剧增大。

软约束、接触阻抗、单边法向力和积分步长都会影响实际反弹，因此输入 e 并不是精确的材料恢复系数。下表是在无重力、无切向摩擦下，两颗 30 g、R30 mm 球各以 0.5 m/s 正面对撞的本机回归测量：

| 输入 e | 实测法向分离/接近速度比 | 碰后/碰前动能 |
|---:|---:|---:|
| 0.10 | 约 0.230 | 约 0.053 |
| 0.60 | 约 0.623 | 约 0.389 |
| 0.80 | 约 0.804 | 约 0.647 |
| 1.00 | 约 1.0004 | 约 1.0008 |

低 e 的环间与墙面反弹都在测试中实际损失动能。e=1 工况约 0.08% 的增能属于该软接触与时间步下的数值误差；测试容差为 0.3%。地面的临界阻尼响应独立于 e，改变环间 e 不会将地面变为高弹跳表面。

`spinDrag` 兼容旧各向同性阻尼。新的 `arena.airDrag` 可分别设置 `axialLinear`、`transverseLinear`（s⁻¹）与 `axialQuadratic`、`transverseQuadratic`（rad⁻¹），缺省二次项为 0：

`D⊥ = Izz(a⊥ + b⊥|ωxy|), Dz = Izz(az + bz|ωz|), τbody = −diag(D⊥,D⊥,Dz)ωbody`

三个非负对角系数保证任意姿态、完整非对角惯量下 `τ·ω≤0`；C 求解器每个原生步用当前速度施加阻尼。这里共同用 Izz 作为参考，默认精确兼容旧力矩。不同形状使用相同归一化系数时，轴向衰减率相同，不能由此声称已模拟形状气流。需要从实测或离线表面 proxy 得到实际 `τ=−βω|ω|` 时，将 `β/Izz` 写到对应 `AssemblyConfig.airDragOverride`，只覆盖所提供字段，其他字段继承场地设置；`airDragMetadata` 标明 measured-spin-down/surface-proxy/manual 来源与哈希。每个装配输出实际选用系数。

材料、接触柔度、摩擦及空气损耗尚未用实物标定。表面 proxy 不等于 CFD。

实物标定可以先用单陀螺在平地自由衰减估计损耗，再用直线滑动/滚动估计地面摩擦，最后用录像中接触前后的法向相对速度估计撞击恢复与切向耦合。单枚陀螺的平移动能可能来自自旋交换；评估耗散时应同时观察完整三维动能与重力势能。

后续用户提供场地文件时，还需要将实际几何转换为静态碰撞体；仅替换网页外观不会自动改变当前场地碰撞。

## 出场与自动结束

出场标准使用整枚陀螺的**世界质心**：其水平半径超过 `R + 8 mm 围墙厚度 + 2 mm 容差` 时判负。因此正常撞内墙、局部翼片或环边越过 R 不会直接判负。靠近边界时按单个原生物理步检查，在首个跨界子步固定结果：

```json
{"reason":"ring-out","time":0.0200833,"loserIndices":[0],"message":"陀螺 A 的质心越过围墙外边界，对战结束。"}
```

未结束的 `snapshot.result` 为 null；出场后所有后续 `advance` 都返回冻结状态，结果时间和输家列表保持固定。帧中的 `body.outOfBounds` 标记输家。服务器将 `running` 设为 false，并拒绝 `start` 或 `step`，必须 reset 才能开始新一轮。这是比赛状态的终止，不会额外归零物理速度或修改姿态。

## 时间步与状态

`simulationPrecision` 可选 preview/study。基本步长 **1/12,000 s**；按完整角速度模长限制每步转角，preview 默认 3°、study 默认 1°，并用当前质心速度上界将平移限制到 `minContactScaleMm/2`。允许显式减半 `baseTimestep`、`maxAngleStepDegrees`、`minContactScaleMm` 做敏感性比较。预步速度限制不能保证所有冲击后的加速都已被时间连续检测；MuJoCo 的 `multiccd` 是接触流形功能，**不是 swept temporal CCD**。薄翼仍需用更细时间步验证。

v6 将积分器与碰撞流形开关显式记录：`integrator` 可为 `RK4` 或 `implicitfast`，study 与 preview 均默认 `RK4`；`implicitfast` 仅供显式复现旧模型。`nativeCCD` 默认 `true`，`multiCCD` 默认 `false`。在锁定 MuJoCo 3.17.0 的原生诊断中，6000 RPM、初始横向 5 rad/s 的无外力对称刚体经 implicitfast 1 秒仅剩约 .305 rad/s 横向模态；同步长 RK4 保留约 4.999999995 rad/s。小于 .004% 的总能量差无法代表横向模态精度。RK4 另与线性、二次空气阻力解析衰减交叉验证。

同一版本的 nativeCCD + MULTICCD 对小层脚/大平顶实体接触可产生约 .01085 的错误水平法线分量；cylinder、box、闭合多边形 prism 都复现，收紧 CCD 容差未消除。保留原有限 cylinder 地板、关闭 MULTICCD 后，该基准的水平法线分量低于 4.5e-8。此选项控制多个接触点生成，不是时间连续碰撞开关。冻结 v5 与此前计算仍采用旧模型，作为旧数值模型敏感性资料保存，不能与 v6 混成同一条件。

`stats.simulationPrecision.integrator/nativeCCD/multiCCD` 从实际模型的积分器与 disable flags 反读；`/health.capabilities` 列出支持值，MuJoCo 版本仍直接读取运行库。接口回显不能代替数值验收：有限盘面与浅碗上的 T04/T05/T06 支承、真实法线、短碰撞恢复/能量需要分别核对。地面始终使用临界法向阻尼（solref 的 damping=-4000）；`arena.restitution` 控制陀螺互撞/墙，设置为 1 也不会把地面变成无耗能接触。

preview 最多 8 步一批，靠近出场边界时缩为单步；study 始终一次一个原生步，逐步刷新速度界限并捕捉短接触。网页每秒约 30 个快照，后台线程求解。`stats.realTimeFactor` 是模拟秒/计算秒，播放速度由 `timeScale` 控制。

`contactState` 为 `tip`、`upper-body` 或 `airborne`。宽矮陀螺可以在约 25–40° 时由尖和战斗环共同支撑，已经倒伏但没有达到 90°。`toppled` 因此定义为轴线超过 60°，或超过 15°且检测到主体、战斗环或上部底座真实触地。这一字段只描述结果，不施加任何力。

`airborne` 在这里仅表示该帧没有地面接触点，不能当成物理离地率。`diagnosticsLevel` 默认 `none`；显式 study 下可选 `contacts`（逐真实步时长/法切冲量/首次撞击前后能量）或 `full`（再加原 CAD 几何净空）。`contacts` 的飞行字段为 null，未采集不是零飞行；`full` 以净空>.5 mm 才累计 `geometricFlightSeconds`，近面无载接触单列。原源凸包顶点的邻接支持搜索保留线性极值；碗面用曲率上下界，跨 .5 mm 阈值或到有限边缘时精算全源顶点。峰值净空上下界分别报告。

T01 的 5 秒微接触病例中，无有效地面力约 90.5%，但几何净空最大仅 .03998 mm，>.5 mm 飞行为 0；法向冲量与 Mg·t 相符。采集会增加计算耗时，回归检查 none/contacts/full 的 qpos/qvel 位级一致，采集开关不改变积分或终止规则。

`energy` 是 MuJoCo 的重力势能与完整三维动能之和，单位 J。接触采用软约束，不能保证任意瞬间严格不增能；回归测试在规定工况下检查其边界与耗散。出现求解警告或非有限状态时会停止并发送错误，不切换到旧模型。

## WebSocket 协议

加载装配：

```json
{
  "command": "reset",
  "requestId": 12,
  "assemblies": ["AssemblyConfig A", "AssemblyConfig B"],
  "launches": [{"rpm": 4800, "direction": 1, "speed": 0.45, "angle": 0, "x": -0.1, "y": 0, "tilt": 8, "tiltAzimuth": 0, "nutation": 0.5}],
  "arena": {"surface":"bowl","radius":0.33,"wallHeight":0.12,"bowlDepth":0.025,"friction":0.2,"collisionFriction":0.18,"torsionalFriction":0.00003,"rollingFriction":0.00001,"restitution":0.6,"spinDrag":0.04},
  "timeScale": 0.25
}
```

`assemblies` 的每项为网页实际 `AssemblyConfig` 对象，上例名称是占位说明。内置网格由后端从 `public/catalog.json` 和 `public/meshes` 读取。自定义件需附 `customParts: [{definition, mesh}]`。`tilt` 与 `tiltAzimuth` 单位度，`nutation` 是沿初始局部 X 轴的角速度扰动，单位 rad/s，用于激发真实章动。

reset 成功后回复 `{type:"ready",requestId,running:false,...snapshot}`。控制命令为 `start`、`pause`、`stop`、`speed`（含 `value`），以及暂停时的 `step`（含 `seconds`，最多 0.1 s）。后续快照为 `{type:"frame",requestId,running,timeScale,...snapshot}`。错误为 `{type:"error",requestId,message}`。

每个连接有独立模型；连接断开即停止对应会话。新 reset 会取消旧帧发送，每个帧都携带 requestId，客户端可丢弃过期请求结果。

## 可恢复的比较实验

`python -m backend.experiments plan plan.json` 检查严格 JSON Schema、正式统一 16 mm 一体陀尖和 32.9 mm 装配总高。`run plan.json --output runs/name` 逐局 fsync JSONL，崩溃后恢复；完整末行缺换行与损坏末行分别修复，文件中部损坏会拒绝。计划、引擎源、载入目录/物性/接触剖面/网格及实际 CoACD 凸数组均有哈希；变化不能混入原输出目录。

初始相位和 `launchJitter` 由 seed 确定；同 seed 跨候选共享抽样，交换左右时扰动随身份移动。`same-rpm`、`same-spin-energy`、`same-angular-momentum` 使用固定参考装配，后两项包含完整张量与章动交叉项，不静默截断超限 RPM。只按同 RPM 比较会给高惯量件更多初始能量，因此需并列资源模式。

正式停转默认完整角速度模长换 RPM，低于 30 RPM 连续 1 秒；侧滚/LAD 继续算转动。倾倒默认不判负。超时为 draw，不按剩余 RPM 判胜；求解或设置错误为 invalid/error，不算对手赢。summary 分对手、训练/holdout pool、资源模式报告；左右和资源变体共用 seed，区间按 seed 聚类，少量 seed 的完美分数仍有宽不确定性。

```sh
python -m backend.experiments.convergence experiments/plans/native-v3-convergence-smoke.json --levels 3 --output experiments/runs/convergence-smoke
```

收敛命令保留相同发射、相位、侧、方向和碰撞形状，study 开始逐级同时减半步长、转角与接触移动尺度。比较胜者与原因，只有终止时间相同才比较连续末态；单局混沌轨迹一致不能当成广泛胜率收敛。

`source_snapshot.zip` 与 `asset_snapshot.zip` 解压到同一新目录；后者包含实际使用的 `experiments/cache/collision/<cacheKey>.npz`，恢复这些缓存后无需靠 CoACD seed 重新生成同一近似形状。普通 run 另含 `plans/frozen-plan.json`，可用 `--public-root public` 重跑。原 STEP 工程和打印填充测量仍属于外部 CAD/实物来源；快照冻结的是仿真实际读取的输入。

## 精细外环与显式混合策略（v5）

`collisionGeometry.method="cad-loft"` 是显式研究选项：R01/R02/R03 使用真实光滑 CAD Loft 的 49 个 Z 截面、96 个角分片，另加最多 32 块中心 CoACD，总预算 128。质量、COM 和完整惯量始终来自每个零件自己的完整 CAD。三个环的 R24 中心已用双向 CAD 零差集证明等价，使用同一组实际中心碰撞数组，避免中心近似差异成为外环比较的混杂因素。缺少可信 `nativeOuterLoftProfile` 的零件会报错，不会自动改用其他方法。

独立 CAD 外可达法线采样的 p95/p99 最大约 .0185/.0249 mm，采样最大约 .0301 mm；实际 MuJoCo 编译后支撑值与输入分片误差约 .0000021 mm。这些是采样诊断，不能当作全局 Hausdorff 保证。中心与外带接缝另发现最大 .00728 mm 径向微缝；原生角缝球探针可产生两个近并行约束。原生 .01 mm 接触 margin 不证明几何闭合，约束计数也不直接代表实际恢复系数；几何接缝和动态撞击敏感性应单独报告。

批量计划可在 `collisionModels` 的每个方案中使用完整映射，例如：

```json
{
  "collisionByAssembly": {
    "candidate": {"method":"cad-loft","quality":"study","maxPieces":128,"roles":["ring"]},
    "original-opponent": {"method":"coacd","quality":"study","maxPieces":64,"roles":["ring"]}
  }
}
```

映射键必须与计划的全部 `assemblies` 完全一致，包括固定资源参考装配；缺 ID、未知 ID、隐式空策略、与统一策略混用均在接触模型建立前拒绝。交换左右时策略随整机身份移动。scenario 保留完整逐整机策略与实际接触几何哈希，asset manifest 同时保存策略、实际凸数组哈希及其 NPZ 字节。也可继续使用统一的 `{"method":"coacd",...}` 方案。实验不会推断 `prefer` 或静默回退。

细分候选对旧对手 whole-CoACD64/128 只能作为明确条件化的混合近似敏感性。必须保持预注册 C0/C1/C3 训练与 C2/C5 留出对手身份，列明旧对手的外形近似误差；严格 R01/R02/R03 机制池不能替代这些对手并声称广泛胜率。

v5 快照动能直接由当前 `qpos/qvel`、每个自由刚体的偏心 COM 和完整中心张量计算，势能使用同步后的原生位置。此前 `mj_energyVel` 使用前一位置评估的质量矩阵，在一项带偏心 COM/非对角张量的 study 自由旋转诊断中显示动能差最大 .0270%、平均 .0113%。修正不刷新动力学质量矩阵，不改变积分位置或速度；解析能量和重复 snapshot 不改变轨迹均有测试。冻结 v3/v4 和旧批次保持原始能量口径，不追改。


## v6 无外加功对局能量门槛

正式 battle runner 在每个判定快照检查 `E(t)-E(0) > energyGrowthAbsoluteJ + energyGrowthFraction × K(0)`，默认绝对容差 1e-8 J、比例容差 .01。K(0) 由当前 COM 线速度和完整三维惯量张量计算，为正动能基准；总能量包含重力势能，因此 E(0) 为零或负时仍可使用。规则在 schema、scenario、run manifest 和每局 energyValidation 中显式保存；后者同时保存实际最大快照间隔。门槛覆盖所采样的快照，不能宣称覆盖每个原生积分步的能量峰值。

超过门槛立即记 `status:error`、原因 `numerical-energy-growth`，无赢家、无输家且不是平局，不进入有效胜率。旧 v5 记录保持原样；有外加角动量脉冲的独立机制脚本需单独核算外功，不能直接套用此无外功门槛。原未过滤的高转速近弹性压力用例出现约 7–8% 增能，属于失败工况；此保护避免将其结果当成有效胜负。下述可选内部面过滤使同一压力夹具不再增能，但尚未完成一般接触与轨迹验收。

## 可选的内部角切面过滤

WebSocket reset、Python `NativeBattle(..., internal_ring_contact_filter=...)` 和实验计划均可显式提供：

```json
{"internalRingContactFilter":{"enabled":true,"probeDistanceM":0.000001}}
```

缺失或 `enabled:false` 默认关闭。探距固定为 1 µm；其余几何容差属于固定策略，不接受用户输入。启用需要 RK4，以及每枚陀螺中带可信验证记录的 CAD-loft 同源 ring 描述；非 CAD-loft、缺失 native 凸壳、缺失完整凸块映射、自定义环借用公共 CAD 验证均明确拒绝。质量、COM 和惯量仍来自各件原始 CAD。

过滤器从实际 MuJoCo `mesh_graph` 子集建立 body 局部半空间，在每个 RK 阶段使用同阶段 `pos/frame/dist/xpos/xmat` 重建两个 witness。仅对不同陀螺的 ring–ring 接触，任一侧满足支持面、法向对齐和严格邻块内部判据才剔除；未知、真实外缘、非 ring、地面和墙接触保留。保留候选复制到独立 `MjContact` 后，按 makeConstraint、island、projectConstraint、referenceConstraint 顺序重建。本功能只删除已确认内部的候选，不补充漏掉的外表面接触或合并重合候选。

`health.capabilities.internalRingContactFilter=true` 表示服务支持此 API。每个 ready/frame 的 `stats.internalRingContactFilter` 回显实际 `requested/enabled/active`、`policyHash`、`implementationHash`、`unionDescriptorHash`、固定探距、`callbackCalls/classified/culled/rebuilds` 及 `closed/invalid/error`。尚未推进但已正确注册数据路由时 `active:true`；关闭或回调失败后为 false。不要以计数不同当成策略不同；条件分层应使用策略、实现和启用状态。

MuJoCo 的 Python 控制回调是进程全局状态，且安装 Python 回调后直接编译新模型会在编译器内部触发包装错误。后端通过进程 RLock 串行化自己的原生编译、推进和快照调用；编译阶段仅暂时摘除本模块拥有的 dispatcher，并在 finally 恢复。因此多会话可交错或由多线程调用，原生推进以串行方式执行。dispatcher 按实际 model/data 内存身份弱引用路由；关闭和 GC 只移除相应路由。其他库的回调不会被覆盖，冲突明确报错。其他库在此进程里直接编译/推进 MuJoCo 模型须协同使用本模块的门；不支持任意外部线程并发替换全局回调。

控制回调内捕获所有 Python 异常并设置 sticky invalid，避免异常跨 C 回调导致进程终止；原生调用返回后才抛错并作废该批次。推进前后同时检查全局回调及本 model/data 路由所有权，外部替换后不发送有效帧。`close()` 等待在途推进完成、幂等注销；WebSocket reset、取消、断开和实验 runner 的所有退出路径均关闭旧实例。直接 Python 使用可通过 `with NativeBattle(...) as battle:` 管理生命周期。

移植验收在同一原夹具逐步比较：默认关闭的 18,322 步与旧 v6、启用的 20,473 步与研究过滤版的 qpos/qvel/时间/dt/ncon 均逐值相同。该夹具 e=1、0.25° 的峰动能比约 1、末动能比 .996785；e=.6 的 .25°→.125° 末 COM 差仍为 1.427 mm，超过预登记 1 mm 屏幕。固定接触频率 2000→8000 rad/s 的单格本构敏感性将选中源交叠球半径从约 .628 降至 .153 mm，同时末 COM 改变 51.4 mm。因此本开关是可选研究功能，不能据此宣称一般碰撞、材料参数或对战排名已验证。旧冻结 v6、旧记录和资产保持原样。

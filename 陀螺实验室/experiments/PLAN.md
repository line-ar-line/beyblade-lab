# 原生批量计划 v1

正式 JSON Schema 为 `plan.schema.json`，可运行样例为 `plans/user-baseline-pilot.json`。此版本为小型先导比较入口，尚不把先导胜负当作跨对手结论。

```sh
/Users/linearline/工学创新实践/.cad-venv/bin/python -m backend.experiments plan experiments/plans/user-baseline-pilot.json
/Users/linearline/工学创新实践/.cad-venv/bin/python -m backend.experiments run experiments/plans/user-baseline-pilot.json --output experiments/runs/user-baseline-v1
```

`--limit 1` 可做烟雾检查。完整示例为两个固定 seed × 左右交换，共 4 局；同一 seed 的装配初相位按装配身份保持，交换左右后相位随该装配移动。

`pairings` 指定固定对手，不会动态挑选有利对手。`pool` 可标记 pilot / screening / holdout。`resourceModes` 可选同 RPM、同初始旋转能量、同轴向角动量；后两种必须指定固定 `resourceReference`。资源计算包含初始局部 X 章动扰动对完整惯量的交叉项，不静默截断超出 30,000 RPM 的条件。

正式停转默认使用总角速度 norm 换算 RPM，连续低于 30 RPM 一秒才判停转，侧面滚转/章动仍计入旋转。`spinMetric:'axial'` 仅供敏感性对照。倾倒默认不直接判负；可显式启用持续倾倒作为附加规则。超时为平局，求解或准备失败单列 invalid/error，不归给对方胜利。

每局日志包括完整初值/末态、两方质量与完整惯量、接触几何源 hash/分解策略、精度、能量边界、求解耗时和结果。输出 `run.json`、`results.jsonl`、`summary.json`、`source_snapshot.zip`。每局后 flush/fsync；恢复时跳过已有 matchId，截断崩溃留下的最后半行。代码或计划 hash 改变时需要新输出目录，防止混合不同物理模型。

`winRate` 分母包含平局；另给平局半分 `halfDrawScore`。错误不进入胜率分母。后续跨对手筛选还需独立 holdout seeds/对手、摩擦和发射不确定性以及成对置信区间，不能从四局先导概括普遍胜率。


## 成组发射扰动与严格计划检查

可选 `launchJitter` 接受 rpm/speed/tilt/tiltAzimuth/nutation/heightMm 的 `[下限,上限]`。例如：

```json
{"launchJitter":{"rpm":[4500,6500],"speed":[0.2,0.65],"tilt":[2,10],"tiltAzimuth":[-180,180],"nutation":[-1,1],"heightMm":[0,5]}}
```

同一 seed 先抽双方相位，随后只抽一个共同 RPM 资源值；再按固定字段顺序给两个身份抽其他扰动。相同 seed 跨候选、资源规则和旋向保持相同随机输入；左右交换时，倾角/方位/速度/章动/相位都随装配身份移动，位置和指向场内的发射角才按左右重新确定。不能把交换两局当成两个独立 seed。

同能量目标由抽到的参考 RPM 与固定 reference 的 Izz 定义，实际各方 RPM 以完整张量和该方实际章动扰动求根；同角动量也包含 Ixz 交叉项。日志记录最终 launches、launchJitter 和 resourceReferenceRpm。没有 jitter 的旧计划继续使用固定发射数值。

计划在构建CAD碰撞模型前用 Draft 2020-12 JSON Schema 验证，拒绝未知字段、非法类型、范围和非有限数；区间下限不能超过上限。`researchManifests` 为相对计划文件目录的研究清单路径，仅由本地CLI读取，不接受网页任意路径。`arena.airDrag` 四参数缺省继承引擎兼容规则；显式0保持为0，不与spinDrag叠加。jsonschema依赖已加入requirements-native。Schema随源码快照保存，参与代码hash，避免计划校验版本无声改变。


## v6 无外加功对局能量门槛

正式 battle runner 在每个判定快照检查 `E(t)-E(0) > energyGrowthAbsoluteJ + energyGrowthFraction × K(0)`，默认绝对容差 1e-8 J、比例容差 .01。K(0) 由当前 COM 线速度和完整三维惯量张量计算，为正动能基准；总能量包含重力势能，因此 E(0) 为零或负时仍可使用。规则在 schema、scenario、run manifest 和每局 energyValidation 中显式保存；后者同时保存实际最大快照间隔。门槛覆盖所采样的快照，不能宣称覆盖每个原生积分步的能量峰值。

超过门槛立即记 `status:error`、原因 `numerical-energy-growth`，无赢家、无输家且不是平局，不进入有效胜率。旧 v5 记录保持原样；有外加角动量脉冲的独立机制脚本需单独核算外功，不能直接套用此无外功门槛。高转速近弹性碰撞压力用例仍出现约 7–8% 增能，属于失败工况；此保护避免将其产生的结果当成有效胜负，并不声称修复接触能量误差。

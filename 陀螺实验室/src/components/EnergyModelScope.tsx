interface Props { surface: 'bowl' | 'flat'; contactFidelity: 'fast' | 'verified' }

/** These describe the implemented laws, not a validation of resin properties. */
export default function EnergyModelScope({ surface, contactFidelity }: Props) {
  return <section className="energy-model-scope" aria-labelledby="energy-model-title">
    <h3 id="energy-model-title">这些损耗模拟得有多细？</h3>
    <p>当前求解三维刚体运动与接触力，耗能规律采用简化模型。计算时间步很小，并不等于树脂的材料损耗已得到准确模拟。</p>
    <div className="energy-table-scroll"><table><thead><tr><th scope="col">机制</th><th scope="col">当前实现</th><th scope="col">尚未解析或标定</th></tr></thead><tbody>
      <tr><th scope="row">环 / 墙法向接触</th><td>软接触约束；固定名义刚度，恢复参数通过阻尼振子关系近似设定阻尼。</td><td>未按实际树脂标定；没有独立求解黏弹形变、应变率、内部振动和塑性。法向净功还含压入与回弹。</td></tr>
      <tr><th scope="row">环间切向接触</th><td>常数库仑摩擦与接触力臂；环间未单独启用扭转、滚动阻力。</td><td>没有速度、温度或磨损依赖；表面纹理和微小接触区未解析。</td></tr>
      <tr><th scope="row">陀尖 / 地面</th><td>所选球冠、平面等接触几何，含滑动、扭转与滚动阻力参数。</td><td>阻力参数是等效规律，没有求解真实接触斑压力、局部树脂变形或滞回。</td></tr>
      <tr><th scope="row">空气 / 角阻尼</th><td>沿整机局部轴的线性与二次旋转阻尼，以惯量归一。</td><td>没有计算外形周围的流场；“空气功”是该阻尼模型的功，需自转实验标定。</td></tr>
      <tr><th scope="row">接触外形</th><td>{contactFidelity === 'fast' ? '本局使用快速凸包近似。' : '本局请求 CAD 外缘分片，须以后端实际确认的几何为准。'}{surface === 'bowl' ? '碗面使用离散高度场。' : '场地为有限平面与围边。'}</td><td>{contactFidelity === 'fast' ? '凸包会填平凹槽，可能改变碰撞法线与力臂。' : '外缘分片不代表所有细槽都已解析。'}{surface === 'bowl' ? '碗面接触法向仍待数值验收。' : ''}</td></tr>
      <tr><th scope="row">结构 / 材料</th><td>整套陀螺是一个刚体，CAD 给出质心与惯量；称重可同比校准质量和惯量。</td><td>无部件松动、弹性连接、断裂、磨损或温度场。声音与热没有独立通道，也不能再额外扣一次能量。</td></tr>
    </tbody></table></div>
    <p className="energy-next-step">如果法向接触的净移出功较大，先核对对手得到的功与接触外形、力臂，再决定是否需要标定同批树脂的回弹与速度依赖。如果地面摩擦占主导，先测同一陀尖和场地的衰减与倾斜运动。空气阻尼可用多档转速衰减曲线约束。模型细化应跟随测量证据。</p>
  </section>;
}

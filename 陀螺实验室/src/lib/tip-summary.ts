import type { PartDefinition } from '../types.ts';

const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const mm = (value: number | undefined) => finite(value) ? value.toFixed(2) : '—';

export function tipSummary(part: PartDefinition | undefined) {
  const contact = part?.tipContact;
  if (part?.id === 'p4-baseline' || part?.id === 'p4-cadquery') return { title: '无陀尖 · 原始平底底座', detail: '原 part4 仅为底座。建议选择一体陀尖来观察陀螺的进动与章动；也可保留平底试验。', missing: true };
  if (contact?.profile === 'sphere') return { title: `球面陀尖 · R ${mm(contact.radiusMm)} mm`, detail: contact.description || 'R 表示末端球面的曲率半径。半径改变接触几何；运动结果还取决于重心、初始姿态与摩擦。', missing: false };
  if (contact?.profile === 'flat') return { title: `平面陀尖 · 接触半径 ${mm(contact.flatRadiusMm ?? contact.radiusMm)} mm`, detail: contact.description || '末端为平面接触，可与球面陀尖对比运动和支撑表现。', missing: false };
  if (contact && finite(contact.ringPlaneZMm) && finite(contact.lowestZMm) && finite(contact.ringOuterRadiusMm)) {
    const protrusion = contact.centralProtrusionMm ?? contact.ringPlaneZMm - contact.lowestZMm;
    const rounded = finite(contact.ringCornerRadiusMm) ? `，环缘圆角 ${mm(contact.ringCornerRadiusMm)} mm` : '';
    return { title: `球点 + 外平环 · 中心突出 ${mm(protrusion)} mm`,
      detail: contact.description || `中心球面 R ${mm(contact.radiusMm)} mm，外环内 / 外半径 ${mm(contact.ringInnerRadiusMm)} / ${mm(contact.ringOuterRadiusMm)} mm${rounded}。倾斜时球点与外环可在不同位置接触场地。`, missing: false };
  }
  if (contact && finite(contact.flatRadiusMm)) {
    if (finite(contact.sphereRadiusMm)) return { title: `半平球冠 · 平面半径 ${mm(contact.flatRadiusMm)} mm`, detail: contact.description || `中心保留小平面，向外过渡至 R ${mm(contact.sphereRadiusMm)} mm 的球冠。`, missing: false };
    if (finite(contact.coneShoulderRadiusMm)) return { title: `截锥复合曲率 · 平面半径 ${mm(contact.flatRadiusMm)} mm`, detail: contact.description || `平面边缘采用 R ${mm(contact.cornerRadiusMm)} mm 圆角，锥肩半径 ${mm(contact.coneShoulderRadiusMm)} mm。`, missing: false };
    return { title: `圆边平头 · 平面半径 ${mm(contact.flatRadiusMm)} mm`, detail: contact.description || `接触平面周围采用 R ${mm(contact.cornerRadiusMm)} mm 的圆边过渡。`, missing: false };
  }
  if (contact && ['mesh', 'radial-profile', 'compound'].includes(contact.profile)) return { title: '复合曲面陀尖', detail: contact.description || '按零件的径向剖面与曲面几何表示接触，可在零件库查看完整形状。', missing: false };
  return { title: part ? part.custom ? '接触形状按导入模型计算' : '接触形状按零件网格计算' : '请选择底座 / 一体陀尖', detail: '接触端与底座使用同一个装配槽，可在此替换整体零件。', missing: false };
}

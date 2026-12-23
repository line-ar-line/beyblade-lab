import { useEffect, useId, useState } from 'react';
import { ChevronDown, RotateCcw, Scale } from 'lucide-react';

interface MassCalibrationProps {
  cadMassG: number;
  cadVolumeMm3: number;
  geometryEstimated?: boolean;
  isWeight?: boolean;
  measuredMassG?: number;
  partName: string;
  pilot: 'A' | 'B';
  onChange: (massG: number | undefined) => void;
}

export default function MassCalibration({ cadMassG, cadVolumeMm3, geometryEstimated, isWeight, measuredMassG, partName, pilot, onChange }: MassCalibrationProps) {
  const inputId = useId();
  const [draft, setDraft] = useState(() => measuredMassG === undefined ? '' : String(measuredMassG));
  const [error, setError] = useState('');
  const effectiveDensity = measuredMassG !== undefined && cadVolumeMm3 > 0
    ? measuredMassG * 1000 / cadVolumeMm3 : undefined;

  useEffect(() => {
    setDraft(measuredMassG === undefined ? '' : String(measuredMassG));
    setError('');
  }, [measuredMassG]);

  function apply() {
    if (!draft.trim()) { onChange(undefined); setError(''); return; }
    const next = Number(draft);
    if (!Number.isFinite(next) || next < .05 || next > 1000) {
      setError('请输入 0.05–1000 g，或留空恢复 CAD 估算。');
      return;
    }
    onChange(next); setError('');
  }

  return <details className="mass-calibration">
    <summary><Scale size={13} /><span>质量与密度校准</span><b>{measuredMassG === undefined ? '未称重' : `${measuredMassG.toLocaleString('zh-CN', { maximumFractionDigits: 3 })} g`}</b><ChevronDown size={12} /></summary>
    <div className="mass-calibration-content">
      <dl><div><dt>CAD 估算</dt><dd>{cadMassG.toFixed(3)} <small>g</small></dd></div><div><dt>当前使用</dt><dd>{(measuredMassG ?? cadMassG).toFixed(3)} <small>g</small><span>{measuredMassG === undefined ? '估算' : '实测'}</span></dd></div></dl>
      <dl><div><dt>{geometryEstimated ? '估算体积' : 'CAD 实体体积'}</dt><dd>{(cadVolumeMm3 / 1000).toFixed(3)} <small>cm³</small></dd></div><div><dt>等效密度 m / V</dt><dd>{effectiveDensity === undefined ? '称重后计算' : <>{effectiveDensity.toFixed(3)} <small>g/cm³</small></>}</dd></div></dl>
      <form onSubmit={event => { event.preventDefault(); apply(); }}>
        <label className="number-field" htmlFor={inputId}><span>{isWeight ? '两片实测总质量' : '实测质量'}</span><div><input id={inputId} type="number" inputMode="decimal" min={.05} max={1000} step="any" value={draft} placeholder="留空使用 CAD 估算" aria-label={`陀螺${pilot} ${partName}实测质量`} aria-invalid={Boolean(error)} aria-describedby={`${inputId}-help${error ? ` ${inputId}-error` : ''}`} onChange={event => { setDraft(event.currentTarget.value); setError(''); }} onBlur={event => { if (event.currentTarget.validity.badInput) setError('请输入有效数字，或清空恢复估算。'); else apply(); }} /><small>g</small></div></label>
        {error && <p className="mass-calibration-error" id={`${inputId}-error`} role="alert">{error}</p>}
        <div className="mass-calibration-actions"><button type="submit" className="quiet-button">应用实测</button><button type="button" className="quiet-button" disabled={measuredMassG === undefined && draft === ''} onClick={() => { setDraft(''); setError(''); onChange(undefined); }}><RotateCcw size={11} />恢复估算</button></div>
      </form>
      <p className="micro-copy" id={`${inputId}-help`}>{isWeight ? '将两片 AS3047 一起称重，录入总质量。未称重时采用钢的密度 7.85 g/cm³。' : '请单独称量打印件，开槽环体需先取出钢片。等效密度使用当前模型体积，填充率和尺寸偏差都会影响结果。'}{geometryEstimated ? '当前体积为几何估算，密度仅供参考。' : ''}</p>
      <p className="micro-copy">实测质量优先于组合密度；惯量随质量同比缩放，质心和内部质量分布仍按 CAD 假设。留空恢复估算。</p>
    </div>
  </details>;
}

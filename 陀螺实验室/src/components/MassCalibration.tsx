import { useEffect, useId, useState } from 'react';
import { ChevronDown, RotateCcw, Scale } from 'lucide-react';

interface MassCalibrationProps {
  cadMassG: number;
  measuredMassG?: number;
  partName: string;
  pilot: 'A' | 'B';
  onChange: (massG: number | undefined) => void;
}

export default function MassCalibration({ cadMassG, measuredMassG, partName, pilot, onChange }: MassCalibrationProps) {
  const inputId = useId();
  const [draft, setDraft] = useState(() => measuredMassG === undefined ? '' : String(measuredMassG));
  const [error, setError] = useState('');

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
    <summary><Scale size={13} /><span>实测质量校准</span><b>{measuredMassG === undefined ? '未校准' : `${measuredMassG.toLocaleString('zh-CN', { maximumFractionDigits: 3 })} g`}</b><ChevronDown size={12} /></summary>
    <div className="mass-calibration-content">
      <dl><div><dt>CAD 估算</dt><dd>{cadMassG.toFixed(3)} <small>g</small></dd></div><div><dt>当前使用</dt><dd>{(measuredMassG ?? cadMassG).toFixed(3)} <small>g</small><span>{measuredMassG === undefined ? '估算' : '实测'}</span></dd></div></dl>
      <form onSubmit={event => { event.preventDefault(); apply(); }}>
        <label className="number-field" htmlFor={inputId}><span>实测质量</span><div><input id={inputId} type="number" inputMode="decimal" min={.05} max={1000} step="any" value={draft} placeholder="留空使用 CAD 估算" aria-label={`陀螺${pilot} ${partName}实测质量`} aria-invalid={Boolean(error)} aria-describedby={`${inputId}-help${error ? ` ${inputId}-error` : ''}`} onChange={event => { setDraft(event.currentTarget.value); setError(''); }} onBlur={event => { if (event.currentTarget.validity.badInput) setError('请输入有效数字，或清空恢复估算。'); else apply(); }} /><small>g</small></div></label>
        {error && <p className="mass-calibration-error" id={`${inputId}-error`} role="alert">{error}</p>}
        <div className="mass-calibration-actions"><button type="submit" className="quiet-button">应用实测</button><button type="button" className="quiet-button" disabled={measuredMassG === undefined && draft === ''} onClick={() => { setDraft(''); setError(''); onChange(undefined); }}><RotateCcw size={11} />恢复估算</button></div>
      </form>
      <p className="micro-copy" id={`${inputId}-help`}>按实测质量同比缩放惯量；质心和内部填充分布仍按 CAD 假设。留空恢复估算。</p>
    </div>
  </details>;
}

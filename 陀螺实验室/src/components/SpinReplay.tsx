import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Expand, Pause, Play, RotateCcw, SkipForward } from 'lucide-react';
import { createConfig, installPart } from '../lib/library';
import { formatSeconds, frameAt } from '../lib/spin-trials';
import type { Combination, Frame, Trial } from '../lib/spin-trials';
import type { PartDefinition } from '../types';
import type { BattleOptions, ViewportHandle } from '../viewport-types';
import type { DisplayPose } from '../viewer/pose-playback';
import LabViewport from './LabViewport';

const upright: DisplayPose = { position: [0, 0, .009], quaternion: [0, 0, 0, 1] };
const emptyFrames: Frame[] = [];
const ignore = () => {};

function Curves({ frames, time, end, rpm }: { frames: Frame[]; time: number; end: number; rpm: number }) {
  const paths = useMemo(() => {
    function line(column: 1 | 2, scale: number) {
      return frames.map((frame, index) => {
        const x = (600 * frame[0] / end).toFixed(2);
        const y = (100 - 100 * frame[column] / scale).toFixed(2);
        return (index === 0 ? 'M' : 'L') + x + ' ' + y;
      }).join('');
    }
    return { speed: line(1, rpm), angle: line(2, 90) };
  }, [frames, end, rpm]);

  return <div className="spin-plot" role="img" aria-label="自转转速和倾角随时间的变化">
    <div className="spin-axis"><span>{rpm}</span><span>{Math.round(rpm / 2)}</span><span>0</span></div>
    <div className="spin-lines">
      <svg viewBox="0 0 600 100" preserveAspectRatio="none" aria-hidden="true">
        <path className="spin-guides" d="M0 0H600 M0 50H600 M0 100H600 M150 0V100 M300 0V100 M450 0V100" />
        <path className="spin-speed-line" d={paths.speed} />
        <path className="spin-angle-line" d={paths.angle} />
        <path className="spin-cursor" d={'M' + (600 * time / end) + ' 0v100'} />
      </svg>
      <div className="spin-ticks">{[0, .25, .5, .75, 1].map(tick =>
        <span key={tick} style={{ left: tick * 100 + '%' }}>{tick ? formatSeconds(tick * end) : '0'}s</span>)}</div>
    </div>
    <div className="spin-axis"><span>90°</span><span>45°</span><span>0°</span></div>
  </div>;
}

interface ReplayProps {
  parts: PartDefinition[];
  battle: BattleOptions;
  item: Combination;
  trial?: Trial;
  live?: Frame[];
  rpm: number;
  reference: boolean;
}

export default function SpinReplay({ parts, battle, item, trial, live, rpm, reference }: ReplayProps) {
  const viewer = useRef<ViewportHandle>(null);
  const pose = useRef(upright);
  const playhead = useRef(0);
  const [playing, setPlaying] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [rate, setRate] = useState(1);
  const [error, setError] = useState('');
  const frames = live ?? trial?.frames ?? emptyFrames;
  const end = frames.at(-1)?.[0] ?? 0;
  const ready = Boolean(!live && trial && end > 0);
  const reading = frames.length ? frameAt(frames, seconds) : { rpm, tilt: 0 };

  const viewport = useMemo(() => {
    const config = createConfig(parts, '平地自转测试');
    for (const choice of [item.body, item.tip]) {
      installPart(config, parts.find(part => part.id === choice.id)!, parts);
    }
    return <LabViewport ref={viewer} mode="assembly" configs={[config, config]} parts={parts}
      activeConfig={0} selectedPartId="" previewWeight={false} highlightRole={null}
      explode={0} wireframe={false} xray={false} showGrid spinRpm={0} battle={battle}
      trialPose={pose} onSelectRole={ignore} onSnapshot={ignore} onBackendStatus={ignore} onError={setError} />;
  }, [item, parts, battle]);

  useLayoutEffect(() => {
    const time = live ? end : 0;
    setPlaying(false);
    setSeconds(time);
    playhead.current = time;
    pose.current = frames.length ? frameAt(frames, time).pose : upright;
  }, [frames, live, end]);

  useEffect(() => {
    if (!playing || !ready) return;
    const start = performance.now();
    const offset = playhead.current;
    let frame: number;
    let updated = 0;
    const animate = (now: number) => {
      const time = Math.min(end, offset + (now - start) * rate / 1000);
      playhead.current = time;
      pose.current = frameAt(frames, time).pose;
      if (now - updated > 50 || time >= end) {
        setSeconds(time);
        updated = now;
      }
      if (time >= end) setPlaying(false);
      else frame = requestAnimationFrame(animate);
    };
    frame = requestAnimationFrame(animate);
    return () => cancelAnimationFrame(frame);
  }, [playing, rate, ready, end, frames]);

  function seek(time: number) {
    setPlaying(false);
    playhead.current = time;
    setSeconds(time);
    pose.current = frameAt(frames, time).pose;
  }

  function togglePlay() {
    if (playing) seek(playhead.current);
    else {
      if (seconds >= end) seek(0);
      setPlaying(true);
    }
  }

  return <section className="spin-card spin-replay" aria-label="所选组合的三维回放">
    <div className="spin-card-title">
      <h2>{item.body.name} <span>×</span> {item.tip.name}</h2>
      <span className="spin-source">{live ? '本机计算中' : trial ? reference ? '预计算回放' : '本次模拟回放' : '装配预览'}</span>
    </div>
    <div className="spin-model">
      {viewport}
      <div className="spin-readings">
        <b>{Math.round(reading.rpm)} <small>转/分</small></b>
        <span>倾角 {reading.tilt.toFixed(1)}°</span>
      </div>
      <button type="button" className="icon-button spin-fit" aria-label="适应视口" title="适应视口" onClick={() => viewer.current?.fit()}><Expand size={16} /></button>
      {error && <div className="spin-alert" role="alert">{error}</div>}
      <div className="spin-mass">{trial && !live && <>整机 {trial.massG.toFixed(2)} g <span>·</span> 重心离地 {trial.centerMm.toFixed(2)} mm</>}</div>
    </div>
    <div className="spin-transport">
      <button type="button" aria-label={playing ? '暂停回放' : '播放回放'} onClick={togglePlay} disabled={!ready}>
        {playing ? <Pause size={15} /> : ready && seconds >= end ? <RotateCcw size={15} /> : <Play size={15} fill="currentColor" />}
      </button>
      <span>{formatSeconds(seconds)} s</span>
      <input aria-label="回放时间（秒）" type="range" min={0} max={end || 1} step="any" value={seconds} disabled={!ready} onChange={e => seek(e.target.valueAsNumber)} />
      <span>{live ? '计算中' : ready ? formatSeconds(end) + ' s' : '待运行'}</span>
      <select aria-label="回放速度" disabled={!ready} value={rate} onChange={e => setRate(Number(e.target.value))}>
        {[.05, .25, 1, 2, 5].map(value => <option value={value} key={value}>{value}×</option>)}
      </select>
    </div>
    <div className="spin-chart">
      <div className="spin-legend">
        <span>转速 <small>转/分</small></span><span>倾角</span>
        {ready && trial?.firstTilt != null && <button type="button" title="跳至首次倾斜 15° 前一秒" onClick={() => seek(Math.max(0, trial.firstTilt! - 1))}>
          <SkipForward size={13} /> 首次倾斜 15° · {formatSeconds(trial.firstTilt)} s
        </button>}
      </div>
      {end > 0 ? <Curves frames={frames} time={seconds} end={end} rpm={rpm} />
        : <div className="spin-no-data">{live ? '正在准备刚体模型…' : '运行本组后可查看转速与倾角曲线'}</div>}
    </div>
  </section>;
}

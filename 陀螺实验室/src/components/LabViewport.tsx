import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react';
import { LabScene } from '../viewer/LabScene';
import type { LabViewportProps, ViewportHandle } from '../viewport-types';

const LabViewport = forwardRef<ViewportHandle, LabViewportProps>(function LabViewport(props, ref) {
  const host = useRef<HTMLDivElement>(null);
  const scene = useRef<LabScene | null>(null);
  const [busy, setBusy] = useState(true);
  const latest = useRef(props);
  latest.current = props;
  useImperativeHandle(ref, () => ({
    fit: () => scene.current?.fit(),
    setView: view => scene.current?.setView(view),
    screenshot: () => scene.current?.screenshot(),
    analyzeEnergy: (query, options) => scene.current ? scene.current.analyzeEnergy(query, options) : Promise.reject(new Error('三维视口尚未就绪。')),
  }), []);
  useLayoutEffect(() => {
    if (!host.current) return;
    try {
      const instance = new LabScene(host.current, setBusy);
      scene.current = instance;
      instance.update(latest.current);
      return () => { scene.current = null; instance.dispose(); };
    } catch (error) { latest.current.onError(error instanceof Error ? error.message : '当前浏览器无法启动三维视口。'); }
  }, []);
  useEffect(() => { scene.current?.update(props); }, [props]);
  return <div className="lab-viewport" style={{ width: '100%', height: '100%', minHeight: 320 }}>
    <div ref={host} style={{ position: 'absolute', inset: 0 }} />
    {busy && <div role="status" style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', color: '#c3d2df', pointerEvents: 'none', background: '#111e2b88', fontSize: 13 }}>正在装载真实 CAD 几何…</div>}
  </div>;
});
export default LabViewport;

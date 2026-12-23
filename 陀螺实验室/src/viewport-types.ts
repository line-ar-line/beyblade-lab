import type { AssemblyConfig, PartDefinition, Role, WorkspaceMode, ArenaSettings, LaunchSettings, BattleSnapshot, BackendStatus, ExperimentMode } from './types';
import type { ContactFidelity } from './lib/contact-fidelity';
import type { EnergyAuditOptions, EnergyAuditQuery, EnergyAuditReport } from './lib/energy-audit';
import type { DisplayPose } from './viewer/pose-playback';
export interface BattleOptions {
  arena: ArenaSettings; launches: [LaunchSettings, LaunchSettings]; running: boolean;
  generation: number; timeScale: number; arenaPart?: PartDefinition;
  experiment: ExperimentMode;
  contactFidelity: ContactFidelity;
  filterInternalRingFaces: boolean;
}
export interface LabViewportProps {
  mode: WorkspaceMode; parts: PartDefinition[]; configs: [AssemblyConfig, AssemblyConfig];
  activeConfig: 0 | 1; selectedPartId: string; previewWeight: boolean; highlightRole: Role | null;
  explode: number; wireframe: boolean; xray: boolean; showGrid: boolean;
  spinRpm: number; battle: BattleOptions;
  trialPose?: { current: DisplayPose };
  onSelectRole: (role: Role) => void; onSnapshot: (snapshot: BattleSnapshot) => void;
  onError: (message: string) => void;
  onBackendStatus: (status: BackendStatus) => void;
}
export interface ViewportHandle {
  analyzeEnergy: (query: EnergyAuditQuery, options?: EnergyAuditOptions) => Promise<EnergyAuditReport>;
  fit: () => void;
  setView: (view: 'iso' | 'top' | 'front' | 'bottom') => void;
  screenshot: () => void;
}

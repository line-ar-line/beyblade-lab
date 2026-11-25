import type { AssemblyConfig, PartDefinition, Role, WorkspaceMode, ArenaSettings, LaunchSettings, BattleSnapshot, BackendStatus, ExperimentMode } from './types';
import type { ContactFidelity } from './lib/contact-fidelity';
export interface BattleOptions {
  arena: ArenaSettings; launches: [LaunchSettings, LaunchSettings]; running: boolean;
  generation: number; timeScale: number; arenaPart?: PartDefinition;
  experiment: ExperimentMode;
  contactFidelity: ContactFidelity;
  filterInternalRingFaces: boolean;
}
export interface LabViewportProps {
  mode: WorkspaceMode; parts: PartDefinition[]; configs: [AssemblyConfig, AssemblyConfig];
  activeConfig: 0 | 1; selectedPartId: string; highlightRole: Role | null;
  explode: number; wireframe: boolean; xray: boolean; showGrid: boolean;
  spinRpm: number; battle: BattleOptions;
  onSelectRole: (role: Role) => void; onSnapshot: (snapshot: BattleSnapshot) => void;
  onError: (message: string) => void;
  onBackendStatus: (status: BackendStatus) => void;
}
export interface ViewportHandle {
  fit: () => void;
  setView: (view: 'iso' | 'top' | 'front' | 'bottom') => void;
  screenshot: () => void;
}

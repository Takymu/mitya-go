import { createContext, useContext } from 'react'

import type { PlanVariant } from '../api'
import type { PlanParamsUi } from '../components/PlanControl'
import type { ChangePlan } from '../components/Stage2Details'
import type { AssignResult } from '../components/useJobCandidates'
import type { EventReview } from '../derive'
import type { Plan as KernelPlan, Selection } from '../kernel/types'
import type { Kernel } from '../kernel/useKernel'
import type { DayTags } from '../lists/use-day-tags'
import type { CursorStates } from '../map/useCursorStates'
import type { Simulation } from '../sim'
import type { Workspace } from '../slots/types'
import type { MineVariant, Plan, RunningJob, SavedPlan, Scenario, ScenarioBrief, UploadProgress, Variant } from '../types'
import type { Compute } from '../data/useCompute'
import type { RecomputeMode } from '../data/useKernelPlanning'
import type { useComparedPlans } from '../useComparedPlans'
import type { useLiveRun } from '../useLiveRun'
import type { useMapInteraction } from '../useMapInteraction'
import type { useEventApply } from '../useEventApply'
import type { usePlanChanges } from '../usePlanChanges'
import type { WorkspaceView } from '../useWorkspaceView'
import type { PanelLayout } from './usePanelLayout'

export type { Workspace }

export const WORKSPACES: readonly Workspace[] = ['planning', 'day', 'analysis']

export interface PlanPreset {
  params: PlanParamsUi
  variant?: PlanVariant
  variants?: NamedPlanPreset[]
}

export interface NamedPlanPreset {
  name: string
  params: PlanParamsUi
  variant?: PlanVariant
}

export type DialogName = 'settings' | 'plan-settings' | 'projects' | 'palette'

export interface OpenDialog {
  name: DialogName
  arg?: unknown
}

export interface Dialogs {
  open: OpenDialog | null
  openDialog: (name: DialogName, arg?: unknown) => void
  close: () => void
}


export interface AnalysisPair {
  a: string | null
  b: string | null
}

export interface Upload {
  progress: UploadProgress | null
  cancel: () => void
}

export interface EditorActions {
  planDay: (preset?: PlanPreset) => Promise<void>
  recomputePlan: (source: KernelPlan, mode: RecomputeMode) => Promise<boolean>
  continueDay: () => Promise<void>
  cancelRun: () => void
  openPlan: (id: string) => Promise<void>
  requestVariant: (id: string) => void
  closePlan: () => void
  selectForExecution: (id: string) => Promise<boolean>
  assign: (orderId: string, engineerId: string | null, position: number | 'best') => Promise<AssignResult>
  unassign: (orderId: string) => Promise<AssignResult>
  togglePinned: (orderId: string) => void
  changeSettings: ChangePlan
  undo: () => Promise<void>
  save: (name?: string) => Promise<string | void>
  saveCopy: (name: string) => Promise<string | void>
  listSaved: () => Promise<SavedPlan[]>
  openSaved: (item: SavedPlan) => Promise<void>
  removeSaved: (id: string) => Promise<void>
  exportReport: () => Promise<void>
  compare: (a: string, b: string, dayId?: string) => void
}

export interface EditorContextValue {
  workspace: Workspace
  setWorkspace: (workspace: Workspace) => void

  days: ScenarioBrief[]
  dayId: string
  setDay: (id: string) => void
  upload: (file: File, folder?: string) => void
  uploading: Upload | null

  plan: Plan | null
  scenario: Scenario | null
  preview: Scenario | null
  busy: boolean
  job: RunningJob | null
  now: number | null
  variants: Variant[]
  mine: MineVariant | null
  hoverPlan: string | null
  setHoverPlan: (id: string | null) => void
  params: PlanParamsUi
  setParams: (params: PlanParamsUi) => void
  canUndo: boolean

  selection: Selection
  selectOrder: (id: string | null) => void
  selectEngineer: (id: string | null) => void
  focusOrder: (id: string) => void

  at: number | null
  setAt: (minute: number | null) => void
  cursor: CursorStates | null

  sim: Simulation
  simTouched: boolean
  applyEvent: ReturnType<typeof useEventApply>
  review: EventReview | null
  openReviewDetails: () => void
  openRecovery: (() => void) | null
  recoveryPlanId: string | null

  actions: EditorActions
  dialogs: Dialogs
  analysisPair: AnalysisPair
  setAnalysisPair: (pair: AnalysisPair) => void

  kernel: Kernel
  tags: DayTags
  panels: PanelLayout

  view: WorkspaceView
  map: ReturnType<typeof useMapInteraction>
  changes: ReturnType<typeof usePlanChanges>
  live: ReturnType<typeof useLiveRun>
  compared: ReturnType<typeof useComparedPlans>
  required: Set<string>
  compute: Compute
  activePlanId: string | null
  kernelPlanId: string | null
  kernelDayId: string | null
  kernelDay: boolean
}

export const EditorContext = createContext<EditorContextValue | null>(null)

export function useEditor(): EditorContextValue {
  const editor = useContext(EditorContext)
  if (editor === null) {
    throw new Error('useEditor needs EditorContext.Provider from App')
  }

  return editor
}

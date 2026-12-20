import type { ComponentType } from 'react'
import type { Selection, UrlState } from '../kernel/types'
import type { Tool } from '../tools/registry'

export type SlotName = 'map-layer' | 'kpi-card' | 'settings' | 'engineer-card' | 'analysis'

export type Workspace = 'planning' | 'day' | 'analysis'

export interface SlotProps {
  dayId: string | null
  planId: string | null
  planVersion: number | null
  selection: Selection
  at: number | null
  workspace: Workspace
}

export interface PluginPanel {
  id: string
  title: string
  Component: ComponentType<SlotProps>
  workspaces?: Workspace[]
}

export interface FrontendPlugin {
  id: string
  slots?: Partial<Record<SlotName, ComponentType<SlotProps>>>
  panels?: PluginPanel[]
  pages?: Record<string, ComponentType<{ url: UrlState }>>
  tools?: Tool[]
}

import { DEFAULT_PARAMS, type PlanParamsUi } from '../components/PlanControl'
import type { PlanPreset } from '../shell/editor-context'
import type { Objective } from '../types'
import { browserStore, isRecord, readJson, storedValue, type KeyStore } from './stored-value'

export interface TreeFolder {
  id: string
  name: string | null
  zone: string | null
  preset: PlanPreset | null
}

export interface FolderState {
  folders: TreeFolder[]
  placement: Record<string, string>
  order?: string[]
}

export interface Placeable {
  id: string
  zone: string | null
  zoneTitle: string | null
}

export const FOLDERS_KEY = 'tree-folders'
export const EMPTY_FOLDERS: FolderState = { folders: [], placement: {} }

const ZONE_PREFIX = 'zone:'
const OBJECTIVES: readonly Objective[] = ['auto', 'min_engineers', 'min_distance', 'balanced', 'rating_priority']
const START_MODES: readonly PlanParamsUi['startMode'][] = ['existing', 'office', 'home']
const FLAGS = ['lunch', 'allowReschedule', 'variableDuration'] as const
const TIME_LIMIT_S = { min: 5, max: 120 }
const ENGINEER_COUNT = { min: 1, max: 20 }

const stored = storedValue(FOLDERS_KEY, parseFolders)

export function useFolders(): FolderState {
  return stored.use()
}

export function updateFolders(change: (state: FolderState) => FolderState): void {
  stored.write(change(stored.read()))
}

export function folderPreset(folderId: string): PlanPreset | null {
  return stored.read().folders.find((folder) => folder.id === folderId)?.preset ?? null
}

export function setFolderPreset(folderId: string, preset: PlanPreset | null): void {
  updateFolders((state) => withPreset(state, folderId, preset))
}

export function zoneFolderId(zone: string | null): string {
  return `${ZONE_PREFIX}${zone ?? ''}`
}

export function isZoneFolder(id: string): boolean {
  return id.startsWith(ZONE_PREFIX)
}

export function foldersFor(state: FolderState, projects: Placeable[]): TreeFolder[] {
  const folders = state.folders.map((folder) => ({ ...folder, name: folder.name ?? zoneTitle(projects, folder.zone) }))
  for (const project of projects) {
    const id = zoneFolderId(project.zone)
    if (!folders.some((folder) => folder.id === id)) {
      folders.push({ id, name: project.zoneTitle, zone: project.zone, preset: null })
    }
  }

  return folders
}

export function folderOf(state: FolderState, project: Pick<Placeable, 'id' | 'zone'>): string {
  const placed = state.placement[project.id]
  if (placed !== undefined && state.folders.some((folder) => folder.id === placed && folder.zone === project.zone)) {
    return placed
  }

  return zoneFolderId(project.zone)
}

export function createFolder(state: FolderState, name: string, id: string): FolderState {
  return { ...state, folders: [...state.folders, { id, name, zone: null, preset: null }] }
}

export function renameFolder(state: FolderState, id: string, name: string): FolderState {
  return withFolder(state, id, (folder) => ({ ...folder, name }))
}

export function moveProject(state: FolderState, project: Pick<Placeable, 'id' | 'zone'>, folderId: string): FolderState {
  const target = state.folders.find((folder) => folder.id === folderId)
  const occupied = Object.values(state.placement).includes(folderId)
  const zone = target?.zone ?? zoneOf(folderId)
  if (zone !== project.zone && (isZoneFolder(folderId) || occupied || target?.zone !== null)) {
    return state
  }
  const known = withFolder(state, folderId, (folder) => folder)
  return {
    ...known,
    folders: known.folders.map((folder) => folder.id === folderId ? { ...folder, zone: project.zone } : folder),
    placement: { ...known.placement, [project.id]: folderId },
  }
}

export function orderedProjects<T extends Pick<Placeable, 'id'>>(state: FolderState, projects: T[]): T[] {
  const order = state.order ?? []
  const position = (id: string) => {
    const index = order.indexOf(id)
    return index === -1 ? order.length : index
  }

  return [...projects].sort((a, b) => position(a.id) - position(b.id))
}

export function reorderProject(state: FolderState, source: Placeable, target: Placeable, projects: Placeable[]): FolderState {
  if (source.id === target.id || source.zone !== target.zone || folderOf(state, source) !== folderOf(state, target)) {
    return state
  }
  const original = orderedProjects(state, projects).map((project) => project.id)
  const targetIndex = original.indexOf(target.id)
  const order = original.filter((id) => id !== source.id)
  if (targetIndex === -1 || !projects.some((project) => project.id === source.id)) {
    return state
  }
  order.splice(targetIndex, 0, source.id)

  const members = new Set(projects.map((project) => project.id))

  return { ...state, order: [...(state.order ?? []).filter((id) => !members.has(id)), ...order] }
}

export function withPreset(state: FolderState, folderId: string, preset: PlanPreset | null): FolderState {
  return withFolder(state, folderId, (folder) => ({ ...folder, preset }))
}

export function newFolderId(): string {
  return `f-${Date.now().toString(36)}`
}

export function readFolders(store: KeyStore | null = browserStore()): FolderState {
  return parseFolders(readJson(store, FOLDERS_KEY))
}

export function parseFolders(raw: unknown): FolderState {
  if (!isRecord(raw)) {
    return EMPTY_FOLDERS
  }

  const folders: TreeFolder[] = []
  for (const item of Array.isArray(raw.folders) ? raw.folders : []) {
    const folder = parseFolder(item)
    if (folder !== null && !folders.some((known) => known.id === folder.id)) {
      folders.push(folder)
    }
  }

  const order = Array.isArray(raw.order) ? raw.order.filter((id): id is string => typeof id === 'string') : []

  return { folders, placement: parsePlacement(raw.placement), ...(order.length > 0 ? { order } : {}) }
}

function withFolder(state: FolderState, id: string, change: (folder: TreeFolder) => TreeFolder): FolderState {
  if (state.folders.some((folder) => folder.id === id)) {
    return { ...state, folders: state.folders.map((folder) => (folder.id === id ? change(folder) : folder)) }
  }
  const fresh: TreeFolder = { id, name: null, zone: zoneOf(id), preset: null }

  return { ...state, folders: [...state.folders, change(fresh)] }
}

function zoneTitle(projects: Placeable[], zone: string | null): string | null {
  return projects.find((project) => project.zone === zone)?.zoneTitle ?? null
}

function zoneOf(id: string): string | null {
  if (!id.startsWith(ZONE_PREFIX) || id === ZONE_PREFIX) {
    return null
  }

  return id.slice(ZONE_PREFIX.length)
}

function parseFolder(raw: unknown): TreeFolder | null {
  if (!isRecord(raw) || typeof raw.id !== 'string' || raw.id === '') {
    return null
  }

  return {
    id: raw.id,
    name: typeof raw.name === 'string' ? raw.name : null,
    zone: typeof raw.zone === 'string' ? raw.zone : null,
    preset: parsePreset(raw.preset),
  }
}

function parsePlacement(raw: unknown): Record<string, string> {
  const placement: Record<string, string> = {}
  if (!isRecord(raw)) {
    return placement
  }

  for (const [project, folder] of Object.entries(raw)) {
    if (typeof folder === 'string') {
      placement[project] = folder
    }
  }

  return placement
}

function parsePreset(raw: unknown): PlanPreset | null {
  if (!isRecord(raw) || !isRecord(raw.params)) {
    return null
  }
  const params = parseParams(raw.params)
  const variant = parseVariant(raw.variant)

  return variant === null ? { params } : { params, variant }
}

function parseParams(raw: Record<string, unknown>): PlanParamsUi {
  const params: PlanParamsUi = { ...DEFAULT_PARAMS }
  params.objective = OBJECTIVES.find((objective) => objective === raw.objective) ?? DEFAULT_PARAMS.objective
  params.startMode = START_MODES.find((mode) => mode === raw.startMode) ?? DEFAULT_PARAMS.startMode
  if (isPositive(raw.timeLimit) && Number.isInteger(raw.timeLimit)) {
    params.timeLimit = clamp(raw.timeLimit, TIME_LIMIT_S)
  }
  if (isPositive(raw.engineerCount) && Number.isInteger(raw.engineerCount)) {
    params.engineerCount = clamp(raw.engineerCount, ENGINEER_COUNT)
  }

  for (const flag of FLAGS) {
    const value = raw[flag]
    if (typeof value === 'boolean') {
      params[flag] = value
    }
  }

  return params
}

function parseVariant(raw: unknown): PlanPreset['variant'] | null {
  if (!isRecord(raw) || !Array.isArray(raw.plugins) || !raw.plugins.every((id) => typeof id === 'string')) {
    return null
  }
  if (!isRecord(raw.settings) || !Object.values(raw.settings).every(isRecord)) {
    return null
  }

  return { plugins: raw.plugins, settings: raw.settings as Record<string, Record<string, unknown>> }
}

function clamp(value: number, limits: { min: number; max: number }): number {
  return Math.min(limits.max, Math.max(limits.min, value))
}

function isPositive(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value > 0
}

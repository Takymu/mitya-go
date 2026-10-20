import { describe, expect, it } from 'vitest'

import { DEFAULT_PARAMS } from '../src/components/PlanControl'
import {
  createFolder,
  EMPTY_FOLDERS,
  folderOf,
  foldersFor,
  FOLDERS_KEY,
  moveProject,
  parseFolders,
  readFolders,
  renameFolder,
  withPreset,
  zoneFolderId,
} from '../src/tree/folders'

const EAST = { id: 'demo', zone: 'east', zoneTitle: 'Восток' }
const SOUTH = { id: 'south-day', zone: 'south', zoneTitle: 'Юг' }
const LOOSE = { id: 'upload', zone: null, zoneTitle: null }

function memoryStore(text: string) {
  return { getItem: (key: string) => (key === FOLDERS_KEY ? text : null), setItem: () => undefined }
}

describe('default folders', () => {
  it('gives every zone its own folder and puts each project there', () => {
    const folders = foldersFor(EMPTY_FOLDERS, [EAST, SOUTH, LOOSE])

    expect(folders.map((folder) => [folder.id, folder.name, folder.zone])).toEqual([
      [zoneFolderId('east'), 'Восток', 'east'],
      [zoneFolderId('south'), 'Юг', 'south'],
      [zoneFolderId(null), null, null],
    ])
    expect(folderOf(EMPTY_FOLDERS, EAST)).toBe(zoneFolderId('east'))
    expect(folderOf(EMPTY_FOLDERS, LOOSE)).toBe(zoneFolderId(null))
  })
})

describe('folder edits', () => {
  it('moves a project into a new folder and keeps it there after a rename', () => {
    const created = createFolder(EMPTY_FOLDERS, 'Срочные', 'f-1')
    const moved = moveProject(created, EAST.id, 'f-1')
    const renamed = renameFolder(moved, 'f-1', 'Аварии')

    expect(folderOf(renamed, EAST)).toBe('f-1')
    expect(foldersFor(renamed, [EAST]).map((folder) => [folder.id, folder.name])).toEqual([['f-1', 'Аварии'], [zoneFolderId('east'), 'Восток']])
  })

  it('returns a project to its zone folder when its folder is gone', () => {
    const state = { folders: [], placement: { [EAST.id]: 'missing' } }

    expect(folderOf(state, EAST)).toBe(zoneFolderId('east'))
  })

  it('renames a zone folder by storing it', () => {
    const renamed = renameFolder(EMPTY_FOLDERS, zoneFolderId('east'), 'Мой участок')

    expect(foldersFor(renamed, [EAST]).map((folder) => folder.name)).toEqual(['Мой участок'])
  })

  it('keeps a preset per folder and clears it with null', () => {
    const preset = { params: { ...DEFAULT_PARAMS, timeLimit: 40 } }
    const stored = withPreset(EMPTY_FOLDERS, zoneFolderId('east'), preset)

    expect(stored.folders.find((folder) => folder.id === zoneFolderId('east'))?.preset).toEqual(preset)
    expect(foldersFor(stored, [EAST]).map((folder) => [folder.name, folder.zone])).toEqual([['Восток', 'east']])
    expect(withPreset(stored, zoneFolderId('east'), null).folders[0].preset).toBeNull()
  })
})

describe('stored folders', () => {
  it('gives the defaults for broken or foreign values without throwing', () => {
    expect(readFolders(memoryStore('{not json'))).toEqual(EMPTY_FOLDERS)
    expect(readFolders(memoryStore('[1, 2]'))).toEqual(EMPTY_FOLDERS)
    expect(readFolders(memoryStore('null'))).toEqual(EMPTY_FOLDERS)
    expect(readFolders(null)).toEqual(EMPTY_FOLDERS)
  })

  it('drops malformed folders, placements and presets but keeps the valid ones', () => {
    const state = parseFolders({
      folders: [
        { id: 'f-1', name: 'Срочные', zone: null, preset: { params: { timeLimit: 'fast', lunch: true, extra: 1 } } },
        { id: 7, name: 'bad' },
        { id: 'f-2', name: '<b>x</b>', zone: 3, preset: { params: 'nope' } },
        { id: 'f-1', name: 'Повтор' },
      ],
      placement: { demo: 'f-1', other: 9 },
    })

    expect(state.folders).toEqual([
      { id: 'f-1', name: 'Срочные', zone: null, preset: { params: { ...DEFAULT_PARAMS, lunch: true } } },
      { id: 'f-2', name: '<b>x</b>', zone: null, preset: null },
    ])
    expect(state.placement).toEqual({ demo: 'f-1' })
  })

  it('drops a fractional time limit and clamps stored numbers to the planning range', () => {
    const preset = (params: Record<string, unknown>) => parseFolders({ folders: [{ id: 'f-1', name: 'a', zone: null, preset: { params } }] }).folders[0].preset?.params

    expect(preset({ timeLimit: 7.5 })?.timeLimit).toBe(DEFAULT_PARAMS.timeLimit)
    expect(preset({ timeLimit: 100000, engineerCount: 500 })).toMatchObject({ timeLimit: 120, engineerCount: 20 })
    expect(preset({ timeLimit: 1 })?.timeLimit).toBe(5)
  })

  it('keeps variant plugins and settings of a preset only when they have the right shape', () => {
    const variant = { plugins: ['stability'], settings: { stability: { per_change_m: 3000 } } }
    const good = parseFolders({ folders: [{ id: 'f-1', name: 'a', zone: null, preset: { params: {}, variant } }] })
    const bad = parseFolders({ folders: [{ id: 'f-1', name: 'a', zone: null, preset: { params: {}, variant: { plugins: [1] } } }] })

    expect(good.folders[0].preset?.variant).toEqual(variant)
    expect(bad.folders[0].preset).toEqual({ params: DEFAULT_PARAMS })
  })
})

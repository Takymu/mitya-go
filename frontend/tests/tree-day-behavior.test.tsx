// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { DayItem } from '../src/tree/DayItem'
import { EXPANSION_KEY } from '../src/tree/expansion'
import { createFolder, EMPTY_FOLDERS, folderOf, moveProject, parseFolders, readFolders } from '../src/tree/folders'
import { groupProjects, type TreeProject } from '../src/tree/project-tree'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const days: TreeProject[] = [
  { id: 'east-a', title: 'Первый день', date: '2026-10-20', zone: 'east', zoneTitle: 'Восток', plans: [] },
  { id: 'east-b', title: 'Второй день', date: '2026-10-20', zone: 'east', zoneTitle: 'Восток', plans: [] },
  { id: 'south', title: 'Юг', date: '2026-10-20', zone: 'south', zoneTitle: 'Юг', plans: [] },
  { id: 'east-new', title: 'Новый день', date: '2026-10-21', zone: 'east', zoneTitle: 'Восток', plans: [] },
]

let host: HTMLElement
let root: Root

function Tree() {
  const projects = groupProjects(days, '2026-10-20', false)[0].projects
  return <ul>{projects.map((day) => (
    <DayItem key={day.id} project={day} current disabled={false} title={day.title} date={null} onOpen={() => undefined}>
      <span data-plan={day.id}>План</span>
    </DayItem>
  ))}</ul>
}

async function render() {
  await act(async () => { root.render(<Tree />) })
}

beforeEach(() => {
  localStorage.clear()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => { root.unmount() })
  host.remove()
})

describe('day expansion', () => {
  it('shows distinct open and closed folders and restores a collapsed day after remount and reload', async () => {
    await render()
    const toggle = host.querySelector<HTMLButtonElement>('.tr-project-open[title="Первый день"]')!
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(toggle.querySelector('.tr-day-folder')?.getAttribute('data-state')).toBe('open')
    act(() => { toggle.click() })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(toggle.querySelector('.tr-day-folder')?.getAttribute('data-state')).toBe('closed')
    expect(host.querySelector('[data-plan="east-a"]')).toBeNull()
    expect(JSON.parse(localStorage.getItem(EXPANSION_KEY)!)).toEqual({ 'east-a': false })
    act(() => { root.unmount() })
    root = createRoot(host)
    await render()
    expect(host.querySelector('.tr-project-open[title="Первый день"]')?.getAttribute('aria-expanded')).toBe('false')
  })
})

describe('day ordering', () => {
  it('sorts newest first and keeps same-date days together by Russian name', async () => {
    await render()
    expect([...host.querySelectorAll('.tr-project-open')].map((row) => row.getAttribute('title'))).toEqual(['Новый день', 'Второй день', 'Первый день', 'Юг'])
  })

  it('ignores an old manual order in storage', async () => {
    localStorage.setItem('tree-folders', JSON.stringify({ folders: [], placement: {}, order: ['south', 'east-a', 'east-new', 'east-b'] }))
    await render()
    expect([...host.querySelectorAll('.tr-project-open')].map((row) => row.getAttribute('title'))).toEqual(['Новый день', 'Второй день', 'Первый день', 'Юг'])
    expect(parseFolders(JSON.parse(localStorage.getItem('tree-folders')!))).toEqual(EMPTY_FOLDERS)
    expect(readFolders()).toEqual(EMPTY_FOLDERS)
  })

  it('does not offer day dragging or accept day drops', async () => {
    await render()
    const row = host.querySelector('.tr-row')!
    expect(row.hasAttribute('draggable')).toBe(false)
    expect(row.dispatchEvent(new Event('dragover', { bubbles: true, cancelable: true }))).toBe(true)
    expect(host.querySelector('.is-drop-target')).toBeNull()
    expect(readFolders()).toEqual(EMPTY_FOLDERS)
  })

  it('rejects cross-zone placements and stored placements from an older tree', () => {
    const eastFolder = moveProject(createFolder(EMPTY_FOLDERS, 'Мои дни', 'f-1'), days[0], 'f-1')
    expect(moveProject(eastFolder, days[2], 'f-1')).toBe(eastFolder)
    expect(folderOf({ ...eastFolder, placement: { south: 'f-1' } }, days[2])).toBe('zone:south')
  })
})

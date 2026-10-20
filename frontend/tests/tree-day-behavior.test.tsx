// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { DayItem } from '../src/tree/DayItem'
import { EXPANSION_KEY } from '../src/tree/expansion'
import { createFolder, EMPTY_FOLDERS, folderOf, moveProject, orderedProjects, parseFolders, readFolders, reorderProject, useFolders } from '../src/tree/folders'
import type { TreeProject } from '../src/tree/project-tree'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const days: TreeProject[] = [
  { id: 'east-a', title: 'Первый день', date: '2026-10-20', zone: 'east', zoneTitle: 'Восток', plans: [] },
  { id: 'east-b', title: 'Второй день', date: '2026-10-20', zone: 'east', zoneTitle: 'Восток', plans: [] },
  { id: 'south', title: 'Юг', date: '2026-10-20', zone: 'south', zoneTitle: 'Юг', plans: [] },
]

let host: HTMLElement
let root: Root

function Tree() {
  const state = useFolders()
  return <ul>{orderedProjects(state, days).map((day) => (
    <DayItem key={day.id} project={day} projects={days} current disabled={false} title={day.title} date={null} onOpen={() => undefined}>
      <span data-plan={day.id}>План</span>
    </DayItem>
  ))}</ul>
}

async function render() {
  await act(async () => { root.render(<Tree />) })
}

function transfer() {
  const data: Record<string, string> = {}
  return { types: [] as string[], effectAllowed: '', dropEffect: '', setData(type: string, value: string) { data[type] = value; this.types.push(type) }, getData(type: string) { return data[type] ?? '' } }
}

function drag(element: Element, type: string, dataTransfer: ReturnType<typeof transfer>) {
  const event = new Event(type, { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'dataTransfer', { value: dataTransfer })
  act(() => { element.dispatchEvent(event) })
  return event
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
    const toggle = host.querySelector<HTMLButtonElement>('.tr-project-open')!
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    expect(host.querySelector('.tr-day-folder')?.getAttribute('data-state')).toBe('open')
    act(() => { toggle.click() })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(host.querySelector('.tr-day-folder')?.getAttribute('data-state')).toBe('closed')
    expect(host.querySelector('[data-plan="east-a"]')).toBeNull()
    expect(JSON.parse(localStorage.getItem(EXPANSION_KEY)!)).toEqual({ 'east-a': false })
    act(() => { root.unmount() })
    root = createRoot(host)
    await render()
    expect(host.querySelector('.tr-project-open')?.getAttribute('aria-expanded')).toBe('false')
  })
})

describe('day drag and drop', () => {
  it('reorders days in the same zone and restores the order from storage', async () => {
    await render()
    const rows = host.querySelectorAll('.tr-row')
    const data = transfer()
    drag(rows[0], 'dragstart', data)
    expect(drag(rows[1], 'dragover', data).defaultPrevented).toBe(true)
    expect(rows[1].parentElement?.classList.contains('is-drop-target')).toBe(true)
    drag(rows[1], 'drop', data)
    expect(orderedProjects(readFolders(), days).map((day) => day.id)).toEqual(['east-b', 'east-a', 'south'])
    expect(orderedProjects(parseFolders(JSON.parse(localStorage.getItem('tree-folders')!)), days).map((day) => day.id)).toEqual(['east-b', 'east-a', 'south'])
  })

  it('clears the allowed target when a drag is cancelled', async () => {
    await render()
    const rows = host.querySelectorAll('.tr-row')
    const data = transfer()
    drag(rows[0], 'dragstart', data)
    drag(rows[1], 'dragover', data)
    drag(rows[0], 'dragend', data)
    expect(host.querySelector('.is-drop-target')).toBeNull()
    expect(readFolders()).toEqual(EMPTY_FOLDERS)
  })

  it('refuses another zone and a plan payload without showing a drop target', async () => {
    await render()
    const rows = host.querySelectorAll('.tr-row')
    const data = transfer()
    drag(rows[0], 'dragstart', data)
    expect(drag(rows[2], 'dragover', data).defaultPrevented).toBe(false)
    drag(rows[2], 'drop', data)
    expect(rows[2].parentElement?.classList.contains('is-drop-target')).toBe(false)
    const plan = transfer()
    plan.setData('application/x-planner-plan', 'plan-a')
    expect(drag(rows[1], 'dragover', plan).defaultPrevented).toBe(false)
    expect(host.querySelector('.is-drop-target')).toBeNull()
    expect(readFolders()).toEqual(EMPTY_FOLDERS)
  })

  it('rejects cross-zone placements and stored placements from an older tree', () => {
    const eastFolder = moveProject(createFolder(EMPTY_FOLDERS, 'Мои дни', 'f-1'), days[0], 'f-1')
    expect(moveProject(eastFolder, days[2], 'f-1')).toBe(eastFolder)
    expect(reorderProject(EMPTY_FOLDERS, days[0], days[2], days)).toBe(EMPTY_FOLDERS)
    expect(folderOf({ ...eastFolder, placement: { south: 'f-1' } }, days[2])).toBe('zone:south')
  })
})

// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { fixture } from '../src/data/fixture-transport'
import { setServerDictionaries } from '../src/i18n/i18n'
import { PlanRow } from '../src/tree/PlanRow'
import { fromKernelTree } from '../src/tree/project-tree'

afterEach(() => {
  vi.restoreAllMocks()
  document.body.replaceChildren()
  setServerDictionaries({ ru: {}, en: {} })
})

it('opens notes beside the left panel and closes by Escape or outside click', async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  document.documentElement.style.setProperty('--popover-gap', '10px')
  setServerDictionaries({ ru: { kernel: { 'search.limited': 'Поиск ограничен временем' }, 'travel-basic': { estimate: 'Время пешком оценено по средней скорости и расстоянию по прямой' } } })
  const plan = fromKernelTree(fixture('kernel.tree')).flatMap((project) => project.plans).find((item) => item.id === 'p-0101')!
  const host = document.createElement('div')
  host.className = 'tr-left'
  document.body.append(host)
  const panelRect = vi.spyOn(host, 'getBoundingClientRect').mockReturnValue({ left: 0, right: 240, top: 0, bottom: 768, width: 240, height: 768 } as DOMRect)
  const root = createRoot(host)
  await act(async () => root.render(<PlanRow plan={{ ...plan, notes: [{ key: 'kernel.search.limited' }, { key: 'travel-basic.estimate', params: { mode: 'foot' } }] }} current={false} locked={false} openTotal={null} onOpen={() => undefined} onHover={() => undefined} onCompare={null} onSelect={null} />))
  const chip = host.querySelector<HTMLButtonElement>('.tr-notes-mark')!
  await act(async () => chip.click())
  expect(chip.getAttribute('aria-expanded')).toBe('true')
  expect(document.body.querySelector<HTMLElement>('.tr-plan-notes')?.style.left).toBe('250px')
  expect(document.body.querySelector('.tr-plan-notes')?.textContent).toBe('Поиск ограничен временемПешком: средняя скорость и расстояние')
  expect(document.body.querySelectorAll<HTMLElement>('.tr-note')[1].title).toBe('Время пешком оценено по средней скорости и расстоянию по прямой')
  await act(async () => document.body.querySelector('.tr-plan-notes')!.dispatchEvent(new Event('scroll', { bubbles: true })))
  expect(document.body.querySelector('.tr-plan-notes')).not.toBeNull()

  await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
  expect(document.body.querySelector('.tr-plan-notes')).toBeNull()
  expect(document.activeElement).toBe(chip)

  await act(async () => chip.click())
  await act(async () => document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true })))
  expect(document.body.querySelector('.tr-plan-notes')).toBeNull()
  panelRect.mockReturnValue({ left: 760, right: 1000, top: 0, bottom: 768, width: 240, height: 768 } as DOMRect)
  await act(async () => chip.click())
  expect(document.body.querySelector<HTMLElement>('.tr-plan-notes')?.style.left).toBe('510px')
  await act(async () => root.unmount())
})

// @vitest-environment jsdom
import { useState } from 'react'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { kernelDisplay, kernelScenario } from '../src/data/kernel-display'
import { fixture } from '../src/data/fixture-transport'
import { displayAddress } from '../src/derive'
import { setLang } from '../src/i18n/i18n'
import { Inspector } from '../src/inspector/Inspector'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { SidePanel } from '../src/shell/SidePanel'

let root: Root | null = null
let host: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

it('opens an imported order in the right panel before any plan exists', () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  Element.prototype.scrollIntoView = vi.fn()
  setLang('ru')
  const day = fixture('kernel.plan')
  day.plan = null
  const scenario = kernelScenario(day)
  const order = scenario.orders.find((item) => item.id === 'SOS-1407')!
  expect(kernelDisplay(day, null)).toBeNull()

  function Harness() {
    const [selected, setSelected] = useState<string | null>(null)
    const [cancelled, setCancelled] = useState(false)
    const shownScenario = cancelled ? {
      ...scenario,
      orders: scenario.orders.map((item) => item.id === order.id ? { ...item, attributes: { ...item.attributes, cancelled_at: '11:10' } } : item),
    } : scenario
    const editor = {
      workspace: 'planning',
      dayId: day.day.id,
      view: { workspaceScenario: shownScenario, workspacePlan: null },
      plan: null,
      selection: { orders: selected ? [selected] : [], engineers: [] },
      selectOrder: setSelected,
      selectEngineer: () => undefined,
      map: { focusOrder: () => undefined },
      panels: { right: { open: true, size: 360 }, resize: () => undefined, reset: () => undefined },
    } as unknown as EditorContextValue
    return <EditorContext.Provider value={editor}>
      <button type="button" onClick={() => setSelected(order.id)}>Выбрать заявку</button>
      <button type="button" onClick={() => setCancelled(true)}>Отменить заявку</button>
      <SidePanel side="right"><Inspector /></SidePanel>
    </EditorContext.Provider>
  }

  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<Harness />))

  expect(host.querySelector('.sh-side-right')).not.toBeNull()
  expect(host.textContent).toContain('Выберите заявку или инженера')
  act(() => host!.querySelector('button')!.click())

  const panel = host.querySelector('[aria-label="Заявка SOS-1407"]')!
  expect(panel.textContent).toContain(displayAddress(order.address))
  expect(panel.textContent).toContain(order.window_start)
  expect(panel.textContent).toContain(order.window_end)
  expect(panel.textContent).toContain(order.work_type)
  expect(panel.textContent).toContain('авария')
  expect(panel.textContent).toContain('Навык')
  expect(panel.textContent).toContain('Ожидает назначения')
  expect(panel.textContent).not.toContain('визит')
  act(() => host!.querySelectorAll('button')[1].click())
  expect(panel.textContent).toContain('Отменена в 11:10')
  expect(panel.textContent).not.toContain('Ожидает назначения')
})

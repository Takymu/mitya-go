// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'

import { FlowAlluvial } from '../src/analysis/compare/FlowAlluvial'
import { OrderTrace } from '../src/analysis/compare/OrderTrace'
import type { FlowModel, OrderMove } from '../src/analysis/compare/flow'
import { setLang } from '../src/i18n/i18n'
import type { Engineer } from '../src/types'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const engineers = [{ id: 'E1', name: 'Engineer One' }, { id: 'E2', name: 'Engineer Two' }] as Engineer[]
const model = { rows: ['E1', 'E2'], sourceCount: { E1: 2 }, targetCount: { E1: 1, E2: 1 }, bands: [] } as unknown as FlowModel
const order: OrderMove = {
  id: 'O1', externalId: '', address: 'First Street 12', district: '', window: '10:00-12:00', work: '',
  emergency: true, before: null, after: null, from: 'E1', to: 'E2', changed: true, shifted: false,
}
let root: Root | null = null
let host: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  setLang('ru')
})

describe.each(['ru', 'en'] as const)('comparison button names in %s', (lang) => {
  it('uses all visible label text including flow counts and order details as the accessible name', () => {
    setLang(lang)
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    act(() => root!.render(<>
      <FlowAlluvial model={model} engineers={engineers} pair={{ from: null, to: null }} focusOrder={null} beforeLabel="Before" afterLabel="After" onPair={() => undefined} />
      <OrderTrace orders={[order]} engineers={engineers} focusOrder={null} onPick={() => undefined} />
    </>))

    const labels = [...host.querySelectorAll<HTMLButtonElement>('.cf-label')]
    expect(labels).toHaveLength(4)
    for (const button of labels) {
      expect(button.getAttribute('aria-label')).toBeNull()
      expect(button.getAttribute('aria-labelledby')).toBeNull()
      expect(button.title).toContain(button.querySelector('.cf-label-name')!.textContent)
      const expectedCount = button.dataset.side === 'source' && button.dataset.engineer === 'E1' ? '2' : button.dataset.side === 'source' ? '0' : '1'
      expect(button.querySelector('.cf-label-n')!.textContent).toBe(expectedCount)
    }
    const card = host.querySelector<HTMLButtonElement>('.cf-order')!
    expect(card.getAttribute('aria-label')).toBeNull()
    expect(card.getAttribute('aria-labelledby')).toBeNull()
    for (const text of [order.id, order.address, order.window, ...engineers.map((engineer) => engineer.name)]) {
      expect(card.textContent).toContain(text)
    }
    expect(card.querySelector('.urgent')!.textContent).toBeTruthy()
  })
})

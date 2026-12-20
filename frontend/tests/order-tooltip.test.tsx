// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it } from 'vitest'

import { OrderHoverHint } from '../src/components/MapView'
import type { OrderCardVisit } from '../src/components/OrderCard'
import { setLang } from '../src/i18n/i18n'
import type { Order } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

let root: Root | null = null
let host: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

it('keeps a long order ID, customer window and engineer start on separate lines', () => {
  act(() => setLang('ru'))
  const order = { id: 'vostok-20260928-307815558-long-order-id', window_start: '10:00', window_end: '12:00' } as Order
  const visit = { engineer: { name: 'Инженер 04' }, stop: { start: '11:25' } } as OrderCardVisit
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<OrderHoverHint order={order} visit={visit} />))
  expect([...host.querySelector('.order-tip')!.children].map((element) => element.textContent)).toEqual([
    order.id, 'окно 10:00-12:00', 'Инженер 04, 11:25',
  ])
  const css = readFileSync(resolve(process.cwd(), 'src/components/MapView.css'), 'utf8')
  expect(css).toMatch(/\.map-shell \.leaflet-tooltip\.order-tooltip\s*\{[^}]*width: max-content;[^}]*max-width: var\(--map-order-tooltip-max\)/)
  expect(css).toContain('overflow-wrap: anywhere')
  act(() => root!.render(<OrderHoverHint order={order} visit={null} />))
  expect(host.querySelector('.tip-warn')?.textContent).toBe('не размещена')
})

// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { OrderTags } from '../src/inspector/OrderTags'
import { tagIndex, type DayTag } from '../src/lists/tags-filter'
import { NO_DAY_TAGS } from '../src/lists/use-day-tags'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import type { Order } from '../src/types'

const order = { id: 'V-001', skill: 'emergency', priority: 'urgent' } as Order
const groups: DayTag[] = [
  { tag: 'Контроль', targets: [{ target_kind: 'order', target_id: order.id }] },
  { tag: 'Перезвонить', targets: [] },
]

afterEach(() => {
  document.body.replaceChildren()
})

it('keeps emergency and dispatcher tags together with add and remove controls', async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  const add = vi.fn().mockResolvedValue(true)
  const remove = vi.fn().mockResolvedValue(true)
  const tags = { ...NO_DAY_TAGS, enabled: true, groups, index: tagIndex(groups), add, remove }
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)

  await act(async () => {
    root.render(<EditorContext.Provider value={{ tags } as EditorContextValue}><OrderTags order={order} /></EditorContext.Provider>)
  })

  const row = host.querySelector('.job-tags')!
  expect(row.querySelector('.tag.emergency')?.textContent).toBe('авария')
  expect(row.querySelector('.tag-chip.removable')?.textContent).toContain('Контроль')
  expect(row.querySelector('.tag-editor-form')).toBeNull()

  await act(async () => {
    row.querySelector<HTMLButtonElement>('.tag-editor-open')!.click()
  })
  expect(row.querySelector('.tag-editor-form')).not.toBeNull()
  await act(async () => {
    [...row.querySelectorAll<HTMLButtonElement>('.tag-editor-suggestions button')].find((button) => button.textContent === 'Перезвонить')!.click()
    row.querySelector<HTMLButtonElement>('.tag-chip.removable')!.click()
  })
  expect(add).toHaveBeenCalledWith('order', order.id, 'Перезвонить')
  expect(remove).toHaveBeenCalledWith('order', order.id, 'Контроль')

  await act(async () => {
    row.querySelector<HTMLInputElement>('input')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  })
  expect(row.querySelector('.tag-editor-form')).toBeNull()
  expect(document.activeElement).toBe(row.querySelector('.tag-editor-open'))

  await act(async () => root.unmount())
})

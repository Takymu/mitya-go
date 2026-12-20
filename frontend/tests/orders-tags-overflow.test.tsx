// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { CompactTagChips, TagChips } from '../src/lists/TagChips'
import type { TagChip } from '../src/lists/tags-filter'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const tags: TagChip[] = ['Подключение', 'Локальные работы', 'Центральный район', 'Проверить оборудование'].map((label) => ({ token: label, group: 'own', label }))

it('keeps order tags compact and reveals every label on hover and keyboard focus', () => {
  const selected = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)

  try {
    act(() => root.render(<div onClick={selected}><CompactTagChips tags={tags} /></div>))
    const button = host.querySelector<HTMLButtonElement>('.ls-tag-summary')!
    expect([...button.querySelectorAll('.tag-chip')].map((chip) => chip.textContent)).toEqual(['Подключение', '+3'])
    expect(button.getAttribute('aria-label')).toBeNull()
    expect(document.querySelector('[role="tooltip"]')).toBeNull()

    act(() => button.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
    expect(document.querySelector('[role="tooltip"]')?.textContent).toBe(tags.map((tag) => tag.label).join(''))
    expect(button.getAttribute('aria-describedby')).toBe(document.querySelector('[role="tooltip"]')?.id)
    expect(host.querySelector('[role="tooltip"]')).toBeNull()
    const tooltip = document.querySelector<HTMLElement>('[role="tooltip"]')!
    act(() => button.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: tooltip })))
    expect(document.querySelector('[role="tooltip"]')).toBe(tooltip)
    act(() => tooltip.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: document.body })))
    expect(document.querySelector('[role="tooltip"]')).toBeNull()

    act(() => button.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
    act(() => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(document.querySelector('[role="tooltip"]')).toBeNull()

    act(() => button.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
    act(() => button.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: document.body })))
    expect(document.querySelector('[role="tooltip"]')).toBeNull()

    act(() => button.focus())
    expect(document.querySelector('[role="tooltip"]')).not.toBeNull()
    expect(document.getElementById(button.getAttribute('aria-describedby')!)?.textContent).toContain('Проверить оборудование')
    act(() => button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(document.querySelector('[role="tooltip"]')).toBeNull()
    expect(document.activeElement).toBe(button)
    act(() => button.click())
    expect(document.querySelector('[role="tooltip"]')).not.toBeNull()
    expect(selected).not.toHaveBeenCalled()
    act(() => button.blur())
    expect(document.querySelector('[role="tooltip"]')).toBeNull()

    act(() => root.render(<CompactTagChips tags={tags.slice(0, 1)} />))
    expect(host.querySelector('.ls-tag-count')).toBeNull()
    act(() => root.render(<CompactTagChips tags={[]} />))
    expect(host.textContent).toBe('')

    const remove = vi.fn()
    act(() => root.render(<TagChips tags={tags} onRemove={remove} />))
    expect(host.querySelectorAll('.tag-chip')).toHaveLength(4)
    act(() => host.querySelector<HTMLButtonElement>('button')!.click())
    expect(remove).toHaveBeenCalledWith(tags[0])
  } finally {
    act(() => root.unmount())
    host.remove()
  }
})

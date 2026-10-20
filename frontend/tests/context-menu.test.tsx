// @vitest-environment jsdom
import { act, StrictMode, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ContextMenu } from '../src/shell/ContextMenu'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement | null = null
let trigger: HTMLButtonElement | null = null
let outside: HTMLButtonElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  trigger?.remove()
  outside?.remove()
  vi.restoreAllMocks()
})

function renderMenu(x = 20, y = 40) {
  const onClose = vi.fn()
  const onDisabled = vi.fn()
  host = document.createElement('div')
  trigger = document.createElement('button')
  outside = document.createElement('button')
  document.body.append(trigger, host, outside)
  trigger.focus()
  root = createRoot(host)

  function Harness() {
    const [open, setOpen] = useState(true)
    return open ? (
      <ContextMenu label="Действия" x={x} y={y} returnFocus={trigger!} onClose={() => {
        onClose()
        setOpen(false)
      }}>
        <button type="button" role="menuitem" disabled>Недоступно</button>
        <button type="button" role="menuitem">Открыть</button>
        <button type="button" role="menuitem" aria-disabled="true" onClick={onDisabled}>Архивировать</button>
        <button type="button" role="menuitem">Переименовать</button>
        <button type="button" role="menuitem">Удалить</button>
      </ContextMenu>
    ) : null
  }

  act(() => root!.render(<StrictMode><Harness /></StrictMode>))
  const menu = document.querySelector<HTMLElement>('[role="menu"]')!
  const items = [...menu.querySelectorAll<HTMLButtonElement>('button')]
  return { menu, items, onClose, onDisabled }
}

function press(key: string, shiftKey = false) {
  const event = new KeyboardEvent('keydown', { key, shiftKey, bubbles: true, cancelable: true })
  act(() => document.activeElement!.dispatchEvent(event))
  return event
}

describe('ContextMenu', () => {
  it('portals to the body, focuses the first enabled action and navigates without disabled items', () => {
    const { menu, items } = renderMenu()
    expect(menu.parentElement).toBe(document.body)
    expect(menu.getAttribute('aria-label')).toBe('Действия')
    expect(document.activeElement).toBe(items[1])
    press('ArrowDown')
    expect(document.activeElement).toBe(items[3])
    press('ArrowDown')
    expect(document.activeElement).toBe(items[4])
    press('ArrowDown')
    expect(document.activeElement).toBe(items[1])
    press('ArrowUp')
    expect(document.activeElement).toBe(items[4])
    press('Home')
    expect(document.activeElement).toBe(items[1])
    press('End')
    expect(document.activeElement).toBe(items[4])
    press('п')
    expect(document.activeElement).toBe(items[3])
  })

  it('closes on Escape and returns focus once', () => {
    const { onClose } = renderMenu()
    expect(press('Escape').defaultPrevented).toBe(true)
    expect(document.querySelector('[role="menu"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it.each([false, true])('dismisses on Tab with shift=%s and leaves native traversal enabled', (shiftKey) => {
    const { onClose } = renderMenu()
    expect(press('Tab', shiftKey).defaultPrevented).toBe(false)
    expect(document.querySelector('[role="menu"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('clamps its measured dimensions to the viewport and repositions on resize', () => {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ width: 180, height: 120 } as DOMRect)
    vi.spyOn(window, 'innerWidth', 'get').mockReturnValue(800)
    vi.spyOn(window, 'innerHeight', 'get').mockReturnValue(600)
    const { menu } = renderMenu(790, 590)
    expect(menu.style.left).toBe('620px')
    expect(menu.style.top).toBe('480px')
    vi.spyOn(window, 'innerWidth', 'get').mockReturnValue(400)
    act(() => window.dispatchEvent(new Event('resize')))
    expect(menu.style.left).toBe('220px')
  })

  it('clamps negative coordinates to the viewport origin', () => {
    const { menu } = renderMenu(-20, -40)
    expect(menu.style.left).toBe('0px')
    expect(menu.style.top).toBe('0px')
  })

  it('dismisses on an outside pointer and preserves focus moved outside', () => {
    const { onClose } = renderMenu()
    act(() => outside!.dispatchEvent(new Event('pointerdown', { bubbles: true })))
    expect(document.querySelector('[role="menu"]')).toBeNull()
    expect(onClose).toHaveBeenCalledTimes(1)
    act(() => outside!.focus())
    expect(document.activeElement).toBe(outside)
  })

  it('dismisses when focus moves outside without stealing it', () => {
    const { onClose } = renderMenu()
    act(() => outside!.focus())
    expect(document.querySelector('[role="menu"]')).toBeNull()
    expect(document.activeElement).toBe(outside)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('ignores disabled actions and closes after an enabled action', () => {
    const { items, onClose, onDisabled } = renderMenu()
    act(() => items[2].click())
    expect(onDisabled).not.toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
    act(() => items[1].click())
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(document.activeElement).toBe(trigger)
  })
})

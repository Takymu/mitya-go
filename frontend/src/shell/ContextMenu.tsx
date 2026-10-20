import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import './context-menu.css'

interface ContextMenuProps {
  label: string
  x: number
  y: number
  returnFocus: HTMLElement
  onClose: () => void
  children: ReactNode
}

export function ContextMenu({ label, x, y, returnFocus, onClose, children }: ContextMenuProps) {
  const menu = useRef<HTMLDivElement>(null)
  const closing = useRef(false)
  const [position, setPosition] = useState({ x, y })
  const close = useCallback(() => {
    if (!closing.current) {
      closing.current = true
      if (menu.current?.contains(document.activeElement)) {
        returnFocus.focus()
      }
      onClose()
    }
  }, [onClose, returnFocus])

  useLayoutEffect(() => {
    const place = () => {
      const bounds = menu.current!.getBoundingClientRect()
      setPosition({
        x: Math.max(0, Math.min(x, window.innerWidth - bounds.width)),
        y: Math.max(0, Math.min(y, window.innerHeight - bounds.height)),
      })
    }
    place()
    window.addEventListener('resize', place)
    return () => window.removeEventListener('resize', place)
  }, [x, y, children])

  useLayoutEffect(() => {
    const element = menu.current!
    for (const item of element.querySelectorAll<HTMLElement>('[role="menuitem"]')) {
      item.tabIndex = -1
    }
    ;(menuItems(element)[0] ?? element).focus()
  }, [returnFocus])

  useEffect(() => {
    const dismissOutside = (event: Event) => {
      if (event.target instanceof Node && !menu.current?.contains(event.target)) {
        close()
      }
    }
    document.addEventListener('pointerdown', dismissOutside, true)
    document.addEventListener('focusin', dismissOutside)
    return () => {
      document.removeEventListener('pointerdown', dismissOutside, true)
      document.removeEventListener('focusin', dismissOutside)
    }
  }, [close])

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Escape' || event.key === 'Tab') {
      if (event.key === 'Escape') {
        event.preventDefault()
      }
      event.stopPropagation()
      close()
      returnFocus.focus()
      return
    }

    const items = menuItems(menu.current!)
    if (items.length === 0) {
      return
    }
    const index = items.indexOf(document.activeElement as HTMLElement)
    let target: HTMLElement | undefined
    if (event.key === 'ArrowDown') {
      target = items[(index + 1) % items.length]
    } else if (event.key === 'ArrowUp') {
      target = items[(index < 0 ? items.length : index + items.length - 1) % items.length]
    } else if (event.key === 'Home') {
      target = items[0]
    } else if (event.key === 'End') {
      target = items[items.length - 1]
    } else if (event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.metaKey && !event.altKey) {
      const ordered = [...items.slice(index + 1), ...items.slice(0, index + 1)]
      target = ordered.find((item) => (item.getAttribute('aria-label') ?? item.textContent ?? '').trim().toLocaleLowerCase().startsWith(event.key.toLocaleLowerCase()))
    }
    if (target) {
      event.preventDefault()
      event.stopPropagation()
      target.focus()
    }
  }

  return createPortal(
    <div
      ref={menu}
      className="sh-context-menu"
      role="menu"
      aria-label={label}
      tabIndex={-1}
      style={{ left: position.x, top: position.y }}
      onKeyDown={onKeyDown}
      onClickCapture={(event) => {
        const item = (event.target as Element).closest('[role="menuitem"]')
        if (item?.matches(':disabled, [aria-disabled="true"]')) {
          event.preventDefault()
          event.stopPropagation()
        }
      }}
      onClick={(event) => {
        const item = (event.target as Element).closest<HTMLElement>('[role="menuitem"]')
        if (item && menuItems(menu.current!).includes(item)) {
          close()
        }
      }}
    >
      {children}
    </div>,
    document.body,
  )
}

function menuItems(menu: HTMLElement): HTMLElement[] {
  return [...menu.querySelectorAll<HTMLElement>('[role="menuitem"]')].filter((item) => (
    !item.matches(':disabled, [aria-disabled="true"]')
    && !item.closest('[hidden], [inert]')
    && item.closest('[role="menu"]') === menu
  ))
}

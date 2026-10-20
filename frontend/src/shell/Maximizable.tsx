import { useEffect, useRef, useState, type ReactNode } from 'react'

import { cx } from '../classes'
import { useT } from '../i18n/I18nProvider'

interface MaximizableProps {
  className?: string
  hidden?: boolean
  children: ReactNode
}

export function Maximizable({ className, hidden = false, children }: MaximizableProps) {
  const t = useT()
  const box = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const [maximized, setMaximized] = useState(false)

  useEffect(() => {
    if (hidden) {
      setMaximized(false)
    }
  }, [hidden])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.code === 'Escape' && maximized) {
        setMaximized(false)
        return
      }
      if (event.code !== 'Space' || !event.ctrlKey || !isPointed(box.current, maximized)) {
        return
      }
      event.preventDefault()
      setMaximized((value) => !value)
    }

    window.addEventListener('keydown', onKey)
    window.addEventListener('pointermove', notePointer, true)
    window.addEventListener('focusin', noteFocus, true)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('pointermove', notePointer, true)
      window.removeEventListener('focusin', noteFocus, true)
    }
  }, [maximized])

  useEffect(() => {
    const view = box.current
    if (!maximized || view === null) {
      return
    }
    const own = button.current
    const outside = outsideOf(view)
    outside.forEach((element) => {
      element.inert = true
    })
    own?.focus()
    return () => {
      outside.forEach((element) => {
        element.inert = false
      })
      own?.focus()
    }
  }, [maximized])

  const label = t(maximized ? 'ui.shell.view.restore' : 'ui.shell.view.maximize')
  return (
    <div ref={box} className={cx('sh-view', className, maximized && 'is-max')} hidden={hidden}>
      <button ref={button} type="button" className="sh-view-max" aria-label={label} title={`${label} (Ctrl+Space)`} aria-pressed={maximized} onClick={() => setMaximized(!maximized)}>
        {maximized ? <RestoreGlyph /> : <MaximizeGlyph />}
      </button>
      {children}
    </div>
  )
}

let pointerIsLatest = true

function notePointer() {
  pointerIsLatest = true
}

function noteFocus() {
  pointerIsLatest = false
}

function isPointed(element: HTMLDivElement | null, maximized: boolean): boolean {
  if (element === null || element.hidden) {
    return false
  }
  if (maximized) {
    return true
  }

  const hovered = document.querySelector('.sh-view:not([hidden]):hover')
  const focused = document.activeElement?.closest('.sh-view') ?? null
  const target = pointerIsLatest ? hovered ?? focused : focused ?? hovered
  return target === element
}

function outsideOf(view: HTMLElement): HTMLElement[] {
  const outside: HTMLElement[] = []
  for (let node = view; node.parentElement !== null && !node.classList.contains('sh-root'); node = node.parentElement) {
    for (const sibling of node.parentElement.children) {
      if (sibling !== node && sibling instanceof HTMLElement && !sibling.inert) {
        outside.push(sibling)
      }
    }
  }

  return outside
}

function MaximizeGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function RestoreGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M6 2.5V6H2.5M13.5 6H10V2.5M10 13.5V10h3.5M2.5 10H6v3.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

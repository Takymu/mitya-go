import { useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'

import { cx } from '../classes'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { PANEL_LIMITS } from '../shell/usePanelLayout'

const KEY_STEP = 16
const MAP_MIN = 0

export function availableHeight(center: HTMLElement): number {
  const parts = center.querySelectorAll<HTMLElement>(':scope > .sh-view, :scope > .ls-panel')
  const shared = [...parts].reduce((sum, part) => sum + part.offsetHeight, 0)
  return Math.max(PANEL_LIMITS.bottom.min, Math.min(PANEL_LIMITS.bottom.max, shared - MAP_MIN))
}

export function ListsResize() {
  const { panels, workspace } = useEditor()
  const t = useT()
  const handle = useRef<HTMLDivElement>(null)
  const [dragging, setDragging] = useState(false)
  const [limit, setLimit] = useState(PANEL_LIMITS.bottom.max)
  const height = Math.min(panels.bottom.size, limit)
  const label = t('ui.shell.dock.resize')
  const resize = (next: number) => panels.resize('bottom', Math.min(next, limit))

  useLayoutEffect(() => {
    const center = handle.current?.parentElement
    if (!center) {
      return
    }
    const measure = () => setLimit(availableHeight(center))
    const observer = new ResizeObserver(measure)
    observer.observe(center)
    center.querySelectorAll(':scope > .sh-view, :scope > .ls-panel').forEach((part) => observer.observe(part))
    return () => observer.disconnect()
  }, [workspace])

  const start = (event: PointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const target = event.currentTarget
    const startY = event.clientY
    target.setPointerCapture(event.pointerId)
    setDragging(true)
    const move = (e: globalThis.PointerEvent) => resize(height - (e.clientY - startY))
    const stop = () => {
      setDragging(false)
      target.removeEventListener('pointermove', move)
      target.removeEventListener('pointerup', stop)
      target.removeEventListener('pointercancel', stop)
    }
    target.addEventListener('pointermove', move)
    target.addEventListener('pointerup', stop)
    target.addEventListener('pointercancel', stop)
  }

  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'ArrowUp') {
      resize(height + KEY_STEP)
    } else if (event.key === 'ArrowDown') {
      resize(height - KEY_STEP)
    } else if (event.key === 'Home') {
      panels.reset('bottom')
    } else if (event.key === 'End') {
      resize(limit)
    } else {
      return
    }
    event.preventDefault()
  }

  return (
    <div
      ref={handle}
      className={cx('sh-lists-resize', dragging && 'dragging')}
      role="separator"
      aria-orientation="horizontal"
      aria-label={label}
      aria-valuemin={PANEL_LIMITS.bottom.min}
      aria-valuemax={limit}
      aria-valuenow={height}
      tabIndex={0}
      title={label}
      onPointerDown={start}
      onDoubleClick={() => panels.reset('bottom')}
      onKeyDown={onKey}
    >
      <span />
    </div>
  )
}

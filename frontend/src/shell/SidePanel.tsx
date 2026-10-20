import { useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'

import { cx } from '../classes'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from './editor-context'
import { PANEL_LIMITS, type Side } from './usePanelLayout'

const KEY_STEP = 16

export function SidePanel({ side, hidden = false, children }: { side: Side; hidden?: boolean; children: ReactNode }) {
  const { panels } = useEditor()
  const t = useT()
  const [dragging, setDragging] = useState(false)
  const { open, size: width } = panels[side]
  const direction = side === 'left' ? 1 : -1
  if (!open) {
    return null
  }

  const start = (event: PointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    const handle = event.currentTarget
    const startX = event.clientX
    handle.setPointerCapture(event.pointerId)
    setDragging(true)
    const move = (e: globalThis.PointerEvent) => panels.resize(side, width + (e.clientX - startX) * direction)
    const stop = () => {
      setDragging(false)
      handle.removeEventListener('pointermove', move)
      handle.removeEventListener('pointerup', stop)
      handle.removeEventListener('pointercancel', stop)
    }
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', stop)
    handle.addEventListener('pointercancel', stop)
  }

  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'ArrowLeft') {
      panels.resize(side, width - KEY_STEP * direction)
    } else if (event.key === 'ArrowRight') {
      panels.resize(side, width + KEY_STEP * direction)
    } else if (event.key === 'Home') {
      panels.reset(side)
    } else {
      return
    }
    event.preventDefault()
  }

  const label = t(`ui.shell.panel.${side}.width`)
  return (
    <aside className={cx('sh-side', `sh-side-${side}`)} style={{ width }} hidden={hidden}>
      <div className="sh-side-body">{children}</div>
      <div
        className={cx('sh-resize', dragging && 'dragging')}
        role="separator"
        aria-orientation="vertical"
        aria-label={label}
        aria-valuemin={PANEL_LIMITS[side].min}
        aria-valuemax={PANEL_LIMITS[side].max}
        aria-valuenow={width}
        tabIndex={0}
        title={label}
        onPointerDown={start}
        onDoubleClick={() => panels.reset(side)}
        onKeyDown={onKey}
      />
    </aside>
  )
}

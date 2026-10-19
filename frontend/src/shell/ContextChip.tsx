import { useEffect, useRef, useState } from 'react'

import { formatDate } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { ProjectSwitcher } from '../tree/ProjectSwitcher'
import { useEditor } from './editor-context'

export function ContextChip() {
  const { days, dayId } = useEditor()
  const t = useT()
  const [open, setOpen] = useState(false)
  const box = useDismiss(open, () => setOpen(false))
  const day = days.find((item) => item.id === dayId)

  return (
    <div className="sh-chip-box" ref={box}>
      <button
        type="button"
        className="sh-chip"
        aria-haspopup="menu"
        aria-expanded={open}
        title={t('ui.shell.context.switch')}
        disabled={days.length === 0}
        onClick={() => setOpen(!open)}
      >
        <span className="sh-chip-area">{day?.name ?? dayId}</span>
        {day && <span className="sh-chip-date">{dayLabel(day.date)}</span>}
        <ChevronGlyph />
      </button>
      {open && (
        <div className="sh-pop sh-chip-pop">
          <ProjectSwitcher onClose={() => setOpen(false)} />
        </div>
      )}
    </div>
  )
}

export function useDismiss(open: boolean, close: () => void) {
  const box = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) {
      return
    }
    const outside = (event: MouseEvent) => {
      if (!box.current?.contains(event.target as Node)) {
        close()
      }
    }
    const escape = (event: KeyboardEvent) => {
      if (event.code === 'Escape') {
        close()
      }
    }

    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open, close])

  return box
}

function dayLabel(date: string): string {
  if (Number.isNaN(Date.parse(date))) {
    return date
  }

  return formatDate(date)
}

function ChevronGlyph() {
  return (
    <svg className="glyph sh-chevron" viewBox="0 0 16 16" aria-hidden>
      <path d="M4.5 6.5L8 10l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

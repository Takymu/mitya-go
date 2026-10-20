import { useEffect, useRef } from 'react'
import { ChevronDown } from 'lucide-react'

import { formatDate } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { DayContextMenu } from '../tree/DayContextMenu'
import { useContextTarget } from '../tree/useContextTarget'
import { useProjects } from '../tree/useProjects'
import { useDayPlanning } from '../tree/useDayPlanning'
import { useEditor } from './editor-context'

export function ContextChip() {
  const { days, dayId } = useEditor()
  const t = useT()
  const { projects } = useProjects()
  const context = useContextTarget()
  const project = projects.find((item) => item.id === dayId)
  const planning = useDayPlanning(project)
  const day = days.find((item) => item.id === dayId)

  return (
    <div className="sh-chip-box">
      <button
        type="button"
        className="sh-chip"
        aria-haspopup="menu"
        aria-expanded={context.target !== null}
        title={t('ui.tree.day.actions')}
        disabled={project === undefined}
        onClick={context.onClick}
        onContextMenu={context.onContextMenu}
        onKeyDown={context.onKeyDown}
      >
        <span className="sh-chip-area">{day?.name ?? dayId}</span>
        {day && <span className="sh-chip-date">{dayLabel(day.date)}</span>}
        <ChevronDown className="glyph sh-chevron" strokeWidth="var(--line-2)" aria-hidden />
      </button>
      {project && context.target && <DayContextMenu project={project} {...context.target} onClose={context.close} onCreate={planning.create} onSettings={planning.configure} />}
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


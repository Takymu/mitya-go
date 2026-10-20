import { useEffect, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react'

import { cx } from '../classes'
import { useDayExpansion } from './expansion'
import { folderOf, reorderProject, updateFolders, useFolders } from './folders'
import type { TreeProject } from './project-tree'

interface DayItemProps {
  project: TreeProject
  projects: TreeProject[]
  current: boolean
  disabled: boolean
  title: string
  date: string | null
  onOpen: () => void
  onContextMenu?: (event: MouseEvent<HTMLDivElement>) => void
  onKeyDown?: (event: KeyboardEvent<HTMLDivElement>) => void
  actions?: ReactNode
  children: ReactNode
}

const DAY_DRAG_TYPE = 'application/x-planner-day'
let dragging: string | null = null

export function DayItem({ project, projects, current, disabled, title, date, onOpen, onContextMenu, onKeyDown, actions, children }: DayItemProps) {
  const [open, toggle] = useDayExpansion(project.id)
  const [target, setTarget] = useState(false)
  const folders = useFolders()
  const expanded = current && open
  const dropSource = () => projects.find((day) => day.id === dragging && day.id !== project.id && day.zone === project.zone && folderOf(folders, day) === folderOf(folders, project))

  useEffect(() => {
    if (!target) {
      return
    }
    const clear = () => setTarget(false)
    window.addEventListener('dragend', clear)
    return () => window.removeEventListener('dragend', clear)
  }, [target])

  return (
    <li className={cx('tr-project', current && 'is-current', target && 'is-drop-target')}>
      <div
        className="tr-row"
        draggable={!disabled}
        onContextMenu={onContextMenu}
        onKeyDown={onKeyDown}
        onDragStart={(event) => {
          dragging = project.id
          event.dataTransfer.setData(DAY_DRAG_TYPE, project.id)
          event.dataTransfer.effectAllowed = 'move'
        }}
        onDragEnd={() => { dragging = null; setTarget(false) }}
        onDragOver={(event) => {
          if (disabled || dropSource() === undefined || !event.dataTransfer.types.includes(DAY_DRAG_TYPE)) {
            setTarget(false)
            return
          }
          event.preventDefault()
          event.dataTransfer.dropEffect = 'move'
          setTarget(true)
        }}
        onDragLeave={() => setTarget(false)}
        onDrop={(event) => {
          setTarget(false)
          const source = dropSource()
          if (disabled || source === undefined || event.dataTransfer.getData(DAY_DRAG_TYPE) !== source.id) {
            return
          }
          event.preventDefault()
          updateFolders((state) => reorderProject(state, source, project, projects))
          dragging = null
        }}
      >
        <button
          type="button"
          className="tr-day-toggle"
          aria-label={title}
          aria-expanded={expanded}
          disabled={disabled}
          onClick={() => current ? toggle() : onOpen()}
        >
          <svg className={cx('tr-chevron', expanded && 'open')} viewBox="0 0 16 16" aria-hidden>
            <path d="m6 4 4 4-4 4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
        <button type="button" className="tr-project-open" aria-current={current ? 'true' : undefined} disabled={disabled} title={project.title} onClick={onOpen}>
          <svg className="glyph tr-day-folder" viewBox="0 0 16 16" aria-hidden data-state={expanded ? 'open' : 'closed'}>
            {expanded
              ? <path d="M2 6V3.5h4l1.5 1.5H14v2M2 6.5h12.5l-2 6h-11z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
              : <path d="M1.5 4h4l1.5 1.5h7v7H1.5z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />}
          </svg>
          <span className="tr-text">{title}</span>
          {date && <span className="tr-date">{date}</span>}
        </button>
        {actions}
      </div>
      {expanded && children}
    </li>
  )
}

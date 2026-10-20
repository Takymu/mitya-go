import { useEffect, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react'
import { ChevronRight, Folder, FolderOpen } from 'lucide-react'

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
  headerAction?: ReactNode
  pending?: ReactNode
  reveal?: boolean
  children: ReactNode
}

const DAY_DRAG_TYPE = 'application/x-planner-day'
let dragging: string | null = null

export function DayItem({ project, projects, current, disabled, title, date, onOpen, onContextMenu, onKeyDown, actions, headerAction, pending, reveal = false, children }: DayItemProps) {
  const [open, toggle] = useDayExpansion(project.id)
  const [target, setTarget] = useState(false)
  const folders = useFolders()
  const expanded = reveal || (current && open)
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
          <ChevronRight className={cx('tr-chevron', expanded && 'open')} strokeWidth="var(--line-2)" aria-hidden />
        </button>
        <button type="button" className="tr-project-open" aria-current={current ? 'true' : undefined} disabled={disabled} title={project.title} onClick={onOpen}>
          {expanded
            ? <FolderOpen className="glyph tr-day-folder" strokeWidth="var(--line-2)" aria-hidden data-state="open" />
            : <Folder className="glyph tr-day-folder" strokeWidth="var(--line-2)" aria-hidden data-state="closed" />}
          <span className="tr-text">{title}</span>
          {date && <span className="tr-date">{date}</span>}
        </button>
        {headerAction}
        {actions}
      </div>
      {pending}
      {expanded && children}
    </li>
  )
}

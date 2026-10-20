import { type KeyboardEvent, type MouseEvent, type ReactNode } from 'react'
import { Folder, FolderOpen } from 'lucide-react'

import { cx } from '../classes'
import { useDayExpansion } from './expansion'
import type { TreeProject } from './project-tree'

interface DayItemProps {
  project: TreeProject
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

export function DayItem({ project, current, disabled, title, date, onOpen, onContextMenu, onKeyDown, actions, headerAction, pending, reveal = false, children }: DayItemProps) {
  const [open, toggle] = useDayExpansion(project.id)
  const expanded = reveal || (current && open)

  return (
    <li className={cx('tr-project', current && 'is-current')}>
      <div
        className="tr-row"
        onContextMenu={onContextMenu}
        onKeyDown={onKeyDown}
      >
        <button
          type="button"
          className="tr-project-open"
          aria-expanded={expanded}
          aria-current={current ? 'true' : undefined}
          disabled={disabled}
          title={project.title}
          onClick={() => current ? toggle() : onOpen()}
        >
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

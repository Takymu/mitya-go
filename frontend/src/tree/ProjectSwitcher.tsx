import { useEffect, useRef, type KeyboardEvent } from 'react'

import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { moveFocus, shortDate } from './ProjectTree'
import { useProjects } from './useProjects'
import './tree.css'

export function ProjectSwitcher({ onClose }: { onClose: () => void }) {
  const { dayId, setDay, busy, dialogs } = useEditor()
  const { recent } = useProjects()
  const t = useT()
  const menu = useRef<HTMLUListElement>(null)

  useEffect(() => {
    menu.current?.querySelector<HTMLElement>('[aria-checked="true"], button:not(:disabled)')?.focus()
  }, [])

  const onKey = (event: KeyboardEvent<HTMLUListElement>) => {
    if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && moveFocus(event.currentTarget, 'button', event.key === 'ArrowDown' ? 1 : -1)) {
      event.preventDefault()
    }
  }

  const pick = (id: string) => {
    onClose()
    if (id !== dayId) {
      setDay(id)
    }
  }

  return (
    <ul ref={menu} className="tr-switch" role="menu" onKeyDown={onKey}>
      {recent.map((project) => (
        <li key={project.id} role="none">
          <button type="button" role="menuitemradio" aria-checked={project.id === dayId} disabled={busy && project.id !== dayId} onClick={() => pick(project.id)}>
            <span className="tr-text">{project.title}</span>
            <span className="tr-date">{shortDate(project.date)}</span>
          </button>
        </li>
      ))}
      <li role="separator" />
      <li role="none">
        <button
          type="button"
          role="menuitem"
          onClick={() => {
            onClose()
            dialogs.openDialog('projects')
          }}
        >
          <span className="tr-text">{t('ui.tree.switcher.all')}</span>
          <kbd>Ctrl+O</kbd>
        </button>
      </li>
    </ul>
  )
}

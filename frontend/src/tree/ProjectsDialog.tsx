import { useEffect, useRef, useState, type KeyboardEvent } from 'react'

import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { folderOf, foldersFor, useFolders } from './folders'
import { folderName, moveFocus, projectLabel, shortDate } from './ProjectTree'
import type { TreeProject } from './project-tree'
import { useProjects } from './useProjects'
import { useTreeCommands } from './useTreeCommands'
import './tree.css'

export function ProjectsDialog() {
  const { dialogs } = useEditor()
  useTreeCommands()
  if (dialogs.open?.name !== 'projects') {
    return null
  }

  return <ProjectsWindow />
}

function ProjectsWindow() {
  const { dayId, setDay, busy, dialogs } = useEditor()
  const t = useT()
  const { projects } = useProjects()
  const folderState = useFolders()
  const box = useRef<HTMLDialogElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [query, setQuery] = useState('')
  const found = projects.filter((project) => matches(project, query))
  const folders = foldersFor(folderState, projects)
  const listed = folders.flatMap((folder) => found.filter((project) => folderOf(folderState, project) === folder.id))

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    if (box.current && !box.current.open) {
      box.current.showModal()
    }
    return () => opener?.focus()
  }, [])

  const pick = (id: string) => {
    dialogs.close()
    if (id !== dayId) {
      setDay(id)
    }
  }

  const onSearchKey = (event: KeyboardEvent<HTMLInputElement>) => {
    const first = listed[0]
    if (event.key === 'Enter' && first !== undefined && !(busy && first.id !== dayId)) {
      event.preventDefault()
      pick(first.id)
    }
    if (event.key === 'ArrowDown' && list.current && moveFocus(list.current, 'button', 1)) {
      event.preventDefault()
    }
  }

  const onListKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') {
      return
    }
    event.preventDefault()
    if (!moveFocus(event.currentTarget, 'button', event.key === 'ArrowDown' ? 1 : -1) && event.key === 'ArrowUp') {
      search.current?.focus()
    }
  }

  return (
    <dialog ref={box} className="tr-dialog" aria-labelledby="tr-dialog-title" onClose={dialogs.close} onClick={(event) => event.target === box.current && dialogs.close()}>
      <div className="tr-dialog-body">
        <h2 id="tr-dialog-title">{t('ui.tree.dialog.title')}</h2>
        <input
          ref={search}
          type="text"
          className="tr-search"
          aria-label={t('ui.tree.dialog.search')}
          placeholder={t('ui.tree.dialog.search')}
          value={query}
          autoFocus
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={onSearchKey}
        />
        <div ref={list} className="tr-dialog-list" onKeyDown={onListKey}>
          {found.length === 0 && <p className="tr-empty">{t('ui.tree.dialog.empty')}</p>}
          {folders.map((folder) => {
            const members = found.filter((project) => folderOf(folderState, project) === folder.id)
            if (members.length === 0) {
              return null
            }
            const name = folderName(folder, t('ui.tree.folder.no-zone'))
            return (
              <section key={folder.id} className="tr-dialog-folder">
                <h3>{name}</h3>
                <ul>
                  {members.map((project) => {
                    const label = projectLabel(project, name)
                    return (
                      <li key={project.id}>
                        <button type="button" aria-current={project.id === dayId ? 'true' : undefined} disabled={busy && project.id !== dayId} onClick={() => pick(project.id)}>
                          <span className="tr-text">{label.title}</span>
                          {label.date && <span className="tr-date">{label.date}</span>}
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </section>
            )
          })}
        </div>
      </div>
    </dialog>
  )
}

function matches(project: TreeProject, query: string): boolean {
  const needle = query.trim().toLocaleLowerCase()
  if (needle === '') {
    return true
  }
  const haystack = [project.title, project.date, shortDate(project.date), project.zoneTitle ?? ''].join(' ').toLocaleLowerCase()

  return haystack.includes(needle)
}

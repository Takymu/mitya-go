import { useT } from '../i18n/I18nProvider'
import { ContextMenu } from '../shell/ContextMenu'
import { useEditor } from '../shell/editor-context'
import { folderOf, foldersFor, isZoneFolder, moveProject, orderedProjects, reorderProject, updateFolders, useFolders } from './folders'
import type { TreeProject } from './project-tree'
import { useProjects } from './useProjects'

interface DayContextMenuProps {
  project: TreeProject
  x: number
  y: number
  returnFocus: HTMLElement
  onClose: () => void
  onCreate: () => void
  onSettings: () => void
}

export function DayContextMenu({ project, onCreate, onSettings, ...target }: DayContextMenuProps) {
  const t = useT()
  const { setDay, busy } = useEditor()
  const { projects } = useProjects()
  const state = useFolders()
  const here = folderOf(state, project)
  const siblings = projects.filter((item) => folderOf(state, item) === here)
  const ordered = orderedProjects(state, siblings)
  const position = ordered.findIndex((item) => item.id === project.id)
  const previous = ordered[position - 1]
  const next = ordered[position + 1]
  const destinations = foldersFor(state, projects).filter((folder) => folder.id !== here && (folder.zone === project.zone || (!isZoneFolder(folder.id) && !Object.values(state.placement).includes(folder.id))))

  return (
    <ContextMenu label={project.title} {...target}>
      <button type="button" role="menuitem" disabled={busy} onClick={() => setDay(project.id)}>{t('ui.tree.project.open')}</button>
      <button type="button" role="menuitem" disabled={busy} onClick={onCreate}>{t('ui.tree.plan.create')}</button>
      <button type="button" role="menuitem" disabled={busy} onClick={onSettings}>{t('ui.tree.plan.create-settings')}</button>
      <button type="button" role="menuitem" disabled={busy || !previous} onClick={() => updateFolders((current) => reorderProject(current, project, previous, siblings))}>{t('ui.tree.project.move-up')}</button>
      <button type="button" role="menuitem" disabled={busy || !next} onClick={() => updateFolders((current) => reorderProject(current, project, next, siblings))}>{t('ui.tree.project.move-down')}</button>
      {destinations.map((folder) => <button key={folder.id} type="button" role="menuitem" disabled={busy} onClick={() => updateFolders((current) => moveProject(current, project, folder.id))}>{t('ui.tree.project.move-to', { name: folder.name ?? t('ui.tree.folder.no-zone') })}</button>)}
    </ContextMenu>
  )
}

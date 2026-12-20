import { useT } from '../i18n/I18nProvider'
import { ContextMenu } from '../shell/ContextMenu'
import { useEditor } from '../shell/editor-context'
import { folderOf, foldersFor, isZoneFolder, moveProject, updateFolders, useFolders } from './folders'
import type { DayField } from './DayMetaDialog'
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
  onEdit: (field: DayField) => void
}

export function DayContextMenu({ project, onCreate, onSettings, onEdit, ...target }: DayContextMenuProps) {
  const t = useT()
  const { dayId, setDay, busy } = useEditor()
  const { projects } = useProjects()
  const state = useFolders()
  const here = folderOf(state, project)
  const destinations = foldersFor(state, projects).filter((folder) => folder.id !== here && (folder.zone === project.zone || (!isZoneFolder(folder.id) && !Object.values(state.placement).includes(folder.id))))

  return (
    <ContextMenu label={project.title} {...target}>
      {project.id !== dayId && <button type="button" role="menuitem" disabled={busy} onClick={() => setDay(project.id)}>{t('ui.tree.project.open')}</button>}
      <button type="button" role="menuitem" disabled={busy} onClick={onCreate}>{t('ui.tree.plan.create')}</button>
      <button type="button" role="menuitem" disabled={busy} onClick={onSettings}>{t('ui.tree.plan.create-settings')}</button>
      <button type="button" role="menuitem" onClick={() => onEdit('name')}>{t('ui.tree.project.rename')}</button>
      <button type="button" role="menuitem" onClick={() => onEdit('date')}>{t('ui.tree.project.change-date')}</button>
      <button type="button" role="menuitem" disabled={busy} onClick={() => onEdit('crew')}>{t('ui.tree.project.crew')}</button>
      {destinations.map((folder) => <button key={folder.id} type="button" role="menuitem" disabled={busy} onClick={() => updateFolders((current) => moveProject(current, project, folder.id))}>{t('ui.tree.project.move-to', { name: folder.name ?? t('ui.tree.folder.no-zone') })}</button>)}
    </ContextMenu>
  )
}

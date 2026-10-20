import { useCommand } from '../commands/registry'
import { useT } from '../i18n/I18nProvider'
import { selectedPlanPresets } from '../settings/plan-presets'
import { useEditor } from '../shell/editor-context'
import { createFolder, folderPreset, newFolderId, updateFolders } from './folders'
import { useCurrentFolderId, useRememberRecent } from './useProjects'

export function usePlanDay(): () => void {
  const { actions, params } = useEditor()
  const t = useT()
  const folderId = useCurrentFolderId()

  return () => void actions.planDay(selectedPlanPresets(t, folderPreset(folderId), params))
}

export function useTreeCommands(): void {
  const { busy, days, dayId, dialogs, panels, review } = useEditor()
  const t = useT()
  const planDay = usePlanDay()
  useRememberRecent(dayId)

  useCommand({ id: 'tree.plan', title: t('ui.tree.command.plan'), enabled: !busy && days.length > 0, run: planDay })
  useCommand({ id: 'tree.plan-settings', title: t('ui.tree.command.settings'), enabled: !busy, run: () => dialogs.openDialog('plan-settings') })
  useCommand({
    id: 'tree.folder.new',
    title: t('ui.tree.command.folder'),
    run: () => {
      updateFolders((state) => createFolder(state, t('ui.tree.folder.new-name'), newFolderId()))
      if (!panels.left.open) {
        panels.toggle('left')
      }
    },
  })
  useCommand({ id: 'tree.open', title: t('ui.tree.command.open'), hotkey: 'Ctrl+KeyO', enabled: review === null, run: () => dialogs.openDialog('projects') })
}

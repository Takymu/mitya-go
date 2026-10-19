import { useEditor } from '../shell/editor-context'

export function PlanSettingsDialog() {
  const { dialogs } = useEditor()
  if (dialogs.open?.name !== 'plan-settings') {
    return null
  }

  return null
}

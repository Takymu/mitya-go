import { useEditor } from '../shell/editor-context'

export function SettingsDialog() {
  const { dialogs } = useEditor()
  if (dialogs.open?.name !== 'settings') {
    return null
  }

  return null
}

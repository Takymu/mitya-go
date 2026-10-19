import { useEditor } from '../shell/editor-context'

export function CommandPalette() {
  const { dialogs } = useEditor()
  if (dialogs.open?.name !== 'palette') {
    return null
  }

  return null
}

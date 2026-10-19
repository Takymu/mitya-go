import { useEditor } from '../shell/editor-context'

export function ProjectsDialog() {
  const { dialogs } = useEditor()
  if (dialogs.open?.name !== 'projects') {
    return null
  }

  return null
}

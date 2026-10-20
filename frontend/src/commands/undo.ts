import { useT } from '../i18n/I18nProvider'
import type { DayTags } from '../lists/use-day-tags'
import { useCommand } from './registry'

interface UndoCommandInput {
  tags: DayTags
  routeUndo: () => Promise<void>
  routeEnabled: boolean
  busy: boolean
}

export function useUndoCommand({ tags, routeUndo, routeEnabled, busy }: UndoCommandInput): void {
  const t = useT()
  const kernel = tags.enabled

  useCommand({
    id: 'plan.undo',
    title: t('ui.file.undo'),
    hotkey: 'Ctrl+KeyZ',
    enabled: !busy && !tags.pending && (kernel || routeEnabled),
    run: () => {
      if (kernel) {
        void tags.undo()
        return
      }
      void routeUndo()
    },
  })
}

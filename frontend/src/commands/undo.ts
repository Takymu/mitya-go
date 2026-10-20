import { useT } from '../i18n/I18nProvider'
import type { DayTags } from '../lists/use-day-tags'
import { useCommand } from './registry'

interface UndoCommandInput {
  tags: DayTags
  routeUndo: () => Promise<void>
  routeEnabled: boolean
  busy: boolean
  review?: boolean
  kernelOwned?: boolean
  kernelReady?: boolean
  kernelAvailable?: boolean
  kernelUndo?: () => Promise<unknown>
  kernelRedoAvailable?: boolean
  kernelRedo?: () => Promise<unknown>
}

export function useUndoCommand({
  tags,
  routeUndo,
  routeEnabled,
  busy,
  review = false,
  kernelOwned = tags.enabled,
  kernelReady = tags.enabled,
  kernelAvailable = tags.lastEditSeq !== null,
  kernelUndo = tags.undo,
  kernelRedoAvailable = false,
  kernelRedo,
}: UndoCommandInput): void {
  const t = useT()
  const enabled = review
    ? false
    : kernelOwned
      ? kernelReady && kernelAvailable && !busy && !tags.pending
      : routeEnabled && !busy

  useCommand({
    id: 'plan.redo',
    title: t('ui.file.redo'),
    enabled: !review && kernelOwned && kernelReady && kernelRedoAvailable && !busy && !tags.pending && kernelRedo !== undefined,
    run: () => { void kernelRedo?.() },
  })

  useCommand({
    id: 'plan.undo',
    title: t('ui.file.undo'),
    hotkey: 'Ctrl+KeyZ',
    enabled,
    run: () => {
      if (kernelOwned) {
        if (kernelReady) {
          void kernelUndo()
        }
        return
      }
      void routeUndo()
    },
  })
}

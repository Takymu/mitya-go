import { importFile, KernelError, operation as readOperation } from '../kernel/client'
import { tr } from '../i18n/i18n'
import type { Committed, Message, Operation } from '../kernel/types'

const POLL_MS = 500

export type ImportResult = { kind: 'done'; dayId: string } | { kind: 'refused'; reason: Message } | { kind: 'cancelled' }

export async function importKernelFile(
  file: File,
  signal: AbortSignal,
  onStarted: (id: string) => void,
  onProgress: (progress: number | null) => void,
): Promise<ImportResult> {
  const key = file.name.toLowerCase().endsWith('.json') ? 'data-beeline.scenario-json' : 'data-beeline.beeline-csv'
  let current: Operation
  try {
    current = await importFile(key, file, signal)
  } catch (error) {
    if (error instanceof KernelError && error.reasons[0]?.key === 'kernel.upload.name') {
      return { kind: 'refused', reason: error.reasons[0] }
    }
    throw error
  }
  onStarted(current.id)
  while (current.state === 'running' && !signal.aborted) {
    onProgress(current.progress)
    await new Promise<void>((resolve) => window.setTimeout(resolve, POLL_MS))
    if (!signal.aborted) {
      current = await readOperation(current.id)
    }
  }
  if (signal.aborted || current.state === 'cancelled') {
    return { kind: 'cancelled' }
  }
  if (current.state === 'failed' && current.message?.key.startsWith('data-beeline.import.')) {
    return { kind: 'refused', reason: current.message }
  }
  if (current.state !== 'done') {
    throw new Error(current.message ? tr(current.message) : tr('ui.file.upload.kernel-error'))
  }
  const committed = JSON.parse(current.result ?? 'null') as Committed | null
  if (!committed?.day_id) {
    throw new Error(tr('ui.file.upload.kernel-error'))
  }
  return { kind: 'done', dayId: committed.day_id }
}

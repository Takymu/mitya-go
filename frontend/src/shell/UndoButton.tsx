import { useCommandList } from '../commands/registry'
import { usePlanView } from '../data/hooks'
import { useEdit } from '../data/useEdit'
import { currentLang } from '../i18n/i18n'
import { useT } from '../i18n/I18nProvider'
import { useUrlState } from '../state/useUrlState'

const TIME = /T(\d{2}):(\d{2})/

export function UndoButton({ onUndo }: { onUndo: () => void }) {
  const t = useT()
  const [{ plan }] = useUrlState()
  const view = usePlanView(plan)
  const entry = view.state === 'ready' ? view.data?.undo ?? null : null
  const enabled = useCommandList().find((command) => command.id === 'plan.undo')?.enabled === true
  const label = entry === null ? t('ui.file.undo-last') : entry.action === 'manual-edit.move' ? t('ui.shell.undo.move') : t(entry.action)
  const title = entry === null ? t('ui.shell.undo.shortcut', { action: label }) : t('ui.shell.undo.hint', { action: label, time: editTime(entry.at) })
  return (
    <button type="button" role="menuitem" tabIndex={-1} className="fm-undo" title={title} disabled={!enabled} onClick={onUndo}>
      <span className="fm-name">{label}</span>
      <kbd>Ctrl+Z</kbd>
    </button>
  )
}

export function UndoFeedback() {
  const t = useT()
  const edit = useEdit()
  const reason = edit.reasons[0] ?? null
  return reason !== null && edit.state !== 'sending' ? <span className="fm-error" role="status">{t(reason)}</span> : null
}

export function editTime(at: string): string {
  const match = TIME.exec(at)
  if (match === null) {
    return at
  }

  return new Intl.DateTimeFormat(currentLang(), { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }).format(
    new Date(Date.UTC(2000, 0, 1, Number(match[1]), Number(match[2]))),
  )
}

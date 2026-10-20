import { runCommand, useCommandList } from '../commands/registry'
import { usePlanView } from '../data/hooks'
import { useEdit } from '../data/useEdit'
import { currentLang } from '../i18n/i18n'
import { useT } from '../i18n/I18nProvider'
import { useUrlState } from '../state/useUrlState'

const TIME = /T(\d{2}):(\d{2})/

export function UndoButton() {
  const t = useT()
  const [{ plan }] = useUrlState()
  const view = usePlanView(plan)
  const edit = useEdit()
  const entry = view.state === 'ready' ? view.data?.undo ?? null : null
  const enabled = useCommandList().find((command) => command.id === 'plan.undo')?.enabled === true
  const label = entry === null ? t('ui.shell.undo.move') : t(entry.action)
  const title = entry === null ? t('ui.shell.undo.shortcut', { action: label }) : t('ui.shell.undo.hint', { action: label, time: editTime(entry.at) })
  const reason = edit.reasons[0] ?? null
  const undo = () => {
    runCommand('plan.undo')
  }

  return (
    <span className="sh-undo">
      <button type="button" className="sh-undo-button" aria-label={label} title={title} disabled={!enabled} onClick={undo}>
        <UndoGlyph />
        <span>{label}</span>
      </button>
      {reason !== null && edit.state !== 'sending' && (
        <span className="sh-undo-reason" role="status">
          {t(reason)}
        </span>
      )}
    </span>
  )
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

function UndoGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M6 4.5L2.5 8 6 11.5M2.8 8h6.4a3.6 3.6 0 0 1 0 7.2H8" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

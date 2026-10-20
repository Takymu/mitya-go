import { useT } from '../i18n/I18nProvider'
import { hhmm } from '../time'
import './SwitchConfirm.css'

interface SwitchConfirmProps {
  clock: number
  onConfirm: () => void
  onCancel: () => void
}

export function SwitchConfirm({ clock, onConfirm, onCancel }: SwitchConfirmProps) {
  const t = useT()

  return (
    <div className="switch-confirm" role="alertdialog" aria-label={t('ui.day.switch.label')}>
      <span>
        <b>{t('ui.day.switch.restart')}</b> {t('ui.day.switch.paused', { time: hhmm(Math.floor(clock)) })}
      </span>
      <button type="button" className="primary small" onClick={onConfirm}>
        {t('ui.day.switch.confirm')}
      </button>
      <button type="button" className="ghost small" onClick={onCancel}>
        {t('ui.common.cancel')}
      </button>
    </div>
  )
}

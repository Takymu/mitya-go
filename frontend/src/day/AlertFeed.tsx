import { cx } from '../classes'
import { useT } from '../i18n/I18nProvider'
import type { AlertSection, AlertTarget, DayAlert } from './alerts'

interface AlertFeedProps {
  sections: AlertSection[]
  onPick: (target: AlertTarget) => void
}

export function AlertFeed({ sections, onPick }: AlertFeedProps) {
  const t = useT()

  return (
    <div className="dy-feed">
      {sections.map((section) => (
        <section key={section.group} className={`dy-group dy-${section.group}`} aria-label={t(`ui.day.group.${section.group}`)}>
          <h3 className="dy-group-title">{t(`ui.day.group.${section.group}`)}</h3>
          <ol className="dy-alerts">
            {section.alerts.map((alert) => (
              <li key={alert.id}>
                <AlertRow alert={alert} onPick={onPick} />
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  )
}

function AlertRow({ alert, onPick }: { alert: DayAlert; onPick: (target: AlertTarget) => void }) {
  const { target } = alert
  const body = (
    <>
      {alert.time && <span className="dy-alert-time">{alert.time}</span>}
      <span className="dy-alert-main">
        <span className="dy-alert-title">
          {alert.title}
          {alert.busy && <span className="spinner" aria-hidden />}
        </span>
        <span className="dy-alert-text">{alert.text}</span>
      </span>
    </>
  )

  if (!target) {
    return (
      <div className={cx('dy-alert', alert.tone, alert.time && 'timed')} tabIndex={-1}>
        {body}
      </div>
    )
  }
  return (
    <button type="button" className={cx('dy-alert', alert.tone, alert.time && 'timed')} onClick={() => onPick(target)}>
      {body}
    </button>
  )
}

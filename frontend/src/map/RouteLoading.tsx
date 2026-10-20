import { useRef } from 'react'
import { useT } from '../i18n/I18nProvider'

export function RouteLoading({ completed, total }: { completed: number; total: number }) {
  const t = useT()
  const measurement = useRef({ started: Date.now(), initial: completed, completed, total })
  if (completed < measurement.current.completed || total !== measurement.current.total) {
    measurement.current = { started: Date.now(), initial: completed, completed, total }
  }
  measurement.current.completed = completed
  if (!total || completed >= total) {
    return null
  }
  const loaded = completed - measurement.current.initial
  const elapsed = Date.now() - measurement.current.started
  const seconds = loaded > 0 && elapsed > 0 ? Math.max(1, Math.ceil(elapsed / 1000 * (total - completed) / loaded)) : null
  const label = seconds === null
    ? t('ui.map.routes.loading', { completed, total })
    : t('ui.map.routes.loadingEstimate', { completed, total, seconds })
  return (
    <div className="mp-route-loading" role="status">
      <span>{label}</span>
      <progress aria-label={label} max={total} value={completed} />
    </div>
  )
}

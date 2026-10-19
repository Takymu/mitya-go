import { formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { useEditor } from '../shell/editor-context'
import type { Metrics } from '../types'
import './analysis.css'

type Level = 'calm' | 'decision' | 'problem'

export function StatusTray() {
  const { plan, scenario, review, setWorkspace } = useEditor()
  const t = useT()
  if (!plan) {
    return null
  }

  const before = plan.metrics
  const after = review?.record.after.metrics ?? null
  const level = trayLevel(before, after !== null)
  const fleet = scenario?.engineers.length ?? before.engineers_total
  const orders = (metrics: Metrics) => t('ui.shell.status.assigned', { assigned: metrics.assigned, total: metrics.orders_total })
  const engineers = (metrics: Metrics) => t('ui.shell.status.assigned', { assigned: metrics.engineers_used, total: fleet })
  const km = (metrics: Metrics) => formatKm(metrics.distance_total_km, 0)
  const title = [t('ui.shell.tray.open'), before.late_risk > 0 && t('ui.shell.tray.late', { count: before.late_risk })].filter(Boolean).join(' · ')
  return (
    <button type="button" className="an-tray" title={title} onClick={() => setWorkspace('analysis')}>
      {level !== 'calm' && <i className={`an-tray-dot ${level}`} role="img" aria-label={t(`ui.shell.tray.${level}`)} />}
      <span>{t('ui.shell.tray.orders', { value: change(t, orders, before, after) })}</span>
      <span>{t('ui.shell.tray.engineers', { value: change(t, engineers, before, after) })}</span>
      <span>{change(t, km, before, after)}</span>
    </button>
  )
}

function change(t: Translator, format: (metrics: Metrics) => string, before: Metrics, after: Metrics | null): string {
  if (after === null) {
    return format(before)
  }

  return t('ui.shell.tray.change', { before: format(before), after: format(after) })
}

function trayLevel(metrics: Metrics, decision: boolean): Level {
  if (metrics.urgent_assigned < metrics.urgent_total) {
    return 'problem'
  }
  if (decision) {
    return 'decision'
  }

  return 'calm'
}

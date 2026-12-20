import { formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { trayLevel, unservedEmergencies } from './tray'
import './analysis.css'

const TIP_ID = 'an-tray-tip'

export function StatusTray() {
  const { plan, scenario, sim, workspace, setWorkspace } = useEditor()
  const t = useT()
  if (!plan || workspace === 'analysis') {
    return null
  }
  const metrics = plan.metrics
  const level = trayLevel(metrics, sim.events)
  const unserved = unservedEmergencies(metrics, sim.events)
  const fleet = scenario?.engineers.length ?? metrics.engineers_total
  const km = formatKm(metrics.distance_total_km, 0)
  const rescheduled = metrics.rescheduled ?? 0
  const lateRisk = metrics.late_risk ?? 0

  const details = [
    t('ui.analysis.tray.urgent.full', { assigned: metrics.urgent_assigned, total: metrics.urgent_total }),
    t('ui.analysis.tray.orders.full', { assigned: metrics.assigned, total: metrics.orders_total }),
    t('ui.analysis.tray.engineers.full', { used: metrics.engineers_used, total: fleet }),
    t('ui.analysis.tray.km.full', { km }),
  ]
  if (unserved > 0) {
    details.push(t('ui.analysis.tray.unserved', { count: unserved }))
  }
  if (rescheduled > 0) {
    details.push(t('ui.analysis.tray.rescheduled', { count: rescheduled }))
  }
  if (lateRisk > 0) {
    details.push(t('ui.analysis.tray.late', { count: lateRisk }))
  }

  return (
    <div className="an-tray-box">
      <button type="button" className="an-tray" aria-describedby={TIP_ID} onClick={() => setWorkspace('analysis')}>
        {level !== 'calm' && <i className={`an-tray-dot ${level}`} aria-hidden />}
        <span>{t('ui.analysis.tray.emergencies', { assigned: metrics.urgent_assigned, total: metrics.urgent_total })}</span>
        <span>{t('ui.analysis.tray.orders', { assigned: metrics.assigned, total: metrics.orders_total })}</span>
        <span>{t('ui.analysis.tray.engineers', { used: metrics.engineers_used, total: fleet })}</span>
        <span>{km}</span>
      </button>
      <span id={TIP_ID} role="tooltip" className="an-tray-tip">
        {details.join(' · ')}. {t('ui.analysis.tray.open')}
      </span>
    </div>
  )
}

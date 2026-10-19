import { PlanControl } from '../components/PlanControl'
import { formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import type { Metrics } from '../types'
import './tree.css'

interface PlanRowItem {
  id: string
  title: string
  metrics: Metrics
}

export function LeftPanel() {
  const { days, dayId, params, setParams, plan, busy, simTouched, actions } = useEditor()

  return (
    <div className="tr-left">
      <PlanControl
        brief={days.find((day) => day.id === dayId)}
        params={params}
        onParams={setParams}
        plan={plan}
        busy={busy}
        onPlan={() => void actions.planDay()}
        onContinue={plan && simTouched ? () => void actions.continueDay() : undefined}
      />
      <PlanRows />
    </div>
  )
}

function PlanRows() {
  const { variants, mine, plan, actions, setHoverPlan, sim } = useEditor()
  const t = useT()
  const rows: PlanRowItem[] = variants.map((variant) => ({ id: variant.plan_id, title: variant.title, metrics: variant.metrics }))
  if (mine && !rows.some((row) => row.id === mine.planId)) {
    rows.push({ id: mine.planId, title: mine.title ?? t('ui.shell.tree.mine'), metrics: mine.metrics })
  }

  return (
    <ul className="tr-plans" aria-label={t('ui.shell.tree.plans')}>
      {rows.map((row) => (
        <li key={row.id}>
          <button
            type="button"
            aria-pressed={row.id === plan?.id}
            disabled={sim.playing}
            onClick={() => actions.selectForExecution(row.id)}
            onMouseEnter={() => setHoverPlan(row.id === plan?.id ? null : row.id)}
            onMouseLeave={() => setHoverPlan(null)}
            onFocus={() => setHoverPlan(row.id === plan?.id ? null : row.id)}
            onBlur={() => setHoverPlan(null)}
          >
            <span className="tr-plan-title">{row.title}</span>
            <span className="tr-plan-figures">
              {t('ui.shell.status.assigned', { assigned: row.metrics.assigned, total: row.metrics.orders_total })} · {formatKm(row.metrics.distance_total_km, 0)}
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}

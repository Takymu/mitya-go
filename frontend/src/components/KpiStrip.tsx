import { cx } from '../classes'
import { compareWithBaseline, type KpiView } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { formatNumber } from '../i18n/format'
import { emergenciesInNorm, emergencyRatio, signedNumber, type Ratio } from '../kpi'
import { percent } from '../labels'
import type { Metrics } from '../types'
import './KpiStrip.css'

let settledWithEmergencies = false

interface KpiStripProps {
  view: KpiView
  empty?: boolean
  live: boolean
  before: Metrics | null
  baseline: Metrics | null
}

interface DeltaProps {
  value: number
  digits?: number
  lowerIsBetter?: boolean
  unit?: string
}

function Delta({ value, digits = 0, lowerIsBetter = false, unit = '' }: DeltaProps) {
  const rounded = Number(value.toFixed(digits))
  const good = lowerIsBetter ? rounded < 0 : rounded > 0
  return (
    <span className={cx('delta-chip', rounded !== 0 && (good ? 'good' : 'bad'))}>
      {signedNumber(rounded, digits)}
      {unit && ` ${unit}`}
    </span>
  )
}

interface BaselineLineProps {
  current?: number
  baseline: number | null
  higherIsBetter: boolean
  digits?: number
  unit?: string
  unknown?: boolean
  canPraise?: boolean
  canBlame?: boolean
}

function BaselineLine({ current = 0, baseline, higherIsBetter, digits = 0, unit = '', unknown = false, canPraise = true, canBlame = true }: BaselineLineProps) {
  const t = useT()
  if (baseline === null) {
    return <div className="kpi-base">{NO_BASE}</div>
  }
  const value = `${formatNumber(baseline, digits)}${unit && ` ${unit}`}`
  if (unknown) {
    return <div className="kpi-base">{t('ui.kpi.base', { value })}</div>
  }

  const { delta, better } = compareWithBaseline(current, baseline, higherIsBetter)
  const cls = cx(canPraise && better === true && 'good-text', canBlame && better === false && 'bad-text') || undefined
  return (
    <div className="kpi-base">
      <span className={cls}>{t('ui.kpi.base.delta', { value, delta: signedNumber(delta, digits) })}</span>
    </div>
  )
}

const NO_BASE = ' '

interface KmBarProps {
  km: number
  baseline: number | null
  canBlame: boolean
}

function KmBar({ km: value, baseline, canBlame }: KmBarProps) {
  const over = canBlame && baseline !== null && value > baseline
  return (
    <div className={cx('thin-bar', over && 'bad')} aria-hidden>
      <i style={{ width: `${baseline ? Math.min(percent(value, baseline), 100) : 0}%` }} />
    </div>
  )
}

interface EmergencyCardProps {
  response: KpiView['response']
  before: Ratio | null
  baseline: Ratio | null
}

function EmergencyCard({ response, before, baseline }: EmergencyCardProps) {
  const t = useT()
  const unknown = t('ui.kpi.unknown')
  const inNorm = response && emergencyRatio(response.measured, response.over)
  const short = inNorm !== null && inNorm.part < inNorm.whole
  return (
    <div className="kpi kpi-emergencies">
      <div className="kpi-line">
        <b className={cx('kpi-value', short && 'warn-text')}>{inNorm ? inNorm.part : unknown}</b>
        <span className="kpi-unit">{inNorm ? t('ui.kpi.emergencies.of', { total: inNorm.whole }) : t('ui.kpi.emergencies')}</span>
        {inNorm && before && <Delta value={inNorm.part - before.part} />}
      </div>
      <div className={cx('thin-bar', short && 'warn')} aria-hidden>
        <i style={{ width: `${inNorm ? percent(inNorm.part, inNorm.whole) : 0}%` }} />
      </div>
      <div className="kpi-legend">
        <span>{t('ui.kpi.emergencies.response', { median: response?.median ?? unknown, max: response?.max ?? unknown })}</span>
      </div>
      <BaselineLine current={inNorm?.part} baseline={baseline?.part ?? null} higherIsBetter unknown={!inNorm} />
    </div>
  )
}

export function KpiStrip({ view, empty = false, live, before, baseline }: KpiStripProps) {
  const t = useT()
  const v = view
  const deltas = before && !empty
  const base = (value: (m: Metrics) => number) => (baseline ? value(baseline) : null)
  const kmCanPraise = baseline !== null && v.assigned >= baseline.assigned
  const kmCanBlame = baseline !== null && v.assigned <= baseline.assigned
  const unknown = t('ui.kpi.unknown')
  if (!live) {
    settledWithEmergencies = v.response !== null
  }
  const withEmergencies = settledWithEmergencies

  return (
    <section className={cx('kpis', live && 'live', empty && 'empty', withEmergencies && 'with-emergencies')} aria-label={t('ui.kpi.strip')} aria-live={live ? 'polite' : undefined}>
      {withEmergencies && (
        <EmergencyCard
          response={empty ? null : v.response}
          before={deltas ? emergenciesInNorm(before) : null}
          baseline={baseline && emergenciesInNorm(baseline)}
        />
      )}

      <div className="kpi">
        <div className="kpi-line">
          <b className="kpi-value">{empty ? unknown : v.assigned}</b>
          <span className="kpi-unit">{v.total ? t('ui.kpi.orders.of', { total: v.total }) : t('ui.kpi.orders')}</span>
          {deltas && <Delta value={v.assigned - before.assigned} />}
        </div>
        <div className="tier-bar" aria-hidden>
          {v.tiers.map((tier) => (
            <span key={tier.tier} className={`tier-seg t${tier.tier}`} style={{ flexGrow: tier.total }}>
              <i style={{ width: `${percent(tier.assigned, tier.total)}%` }} />
            </span>
          ))}
        </div>
        <div className="kpi-legend">
          {v.tiers.map((tier) => (
            <span key={tier.tier} className={!empty && tier.assigned < tier.total ? 'short' : ''}>
              <i className={`tier-dot t${tier.tier}`} />
              {t('ui.kpi.tier', { tier: tier.tier })} {empty ? unknown : tier.assigned}/{tier.total}
            </span>
          ))}
          {v.rescheduled > 0 && <span className="warn-text">{t('ui.kpi.rescheduled', { count: v.rescheduled })}</span>}
        </div>
        <BaselineLine current={v.assigned} baseline={base((m) => m.assigned)} higherIsBetter unknown={empty} />
      </div>

      <div className="kpi">
        <div className="kpi-line">
          <b className="kpi-value">{empty ? unknown : v.engineersUsed}</b>
          <span className="kpi-unit">{v.engineersTotal ? t('ui.kpi.engineers.of', { total: v.engineersTotal }) : t('ui.kpi.engineers')}</span>
          {deltas && <Delta value={v.engineersUsed - before.engineers_used} lowerIsBetter />}
        </div>
        <div className="thin-bar">
          <i style={{ width: `${percent(v.engineersUsed, v.engineersTotal)}%` }} />
        </div>
        <BaselineLine current={v.engineersUsed} baseline={base((m) => m.engineers_used)} higherIsBetter={false} unknown={empty} />
      </div>

      <div className="kpi">
        <div className="kpi-line">
          <b className="kpi-value">{empty ? unknown : formatNumber(v.km, 0)}</b>
          <span className="kpi-unit">{t('ui.kpi.km')}</span>
          {deltas && <Delta value={v.km - before.distance_total_km} digits={1} lowerIsBetter unit={t('ui.kpi.km')} />}
        </div>
        <KmBar km={v.km} baseline={base((m) => m.distance_total_km)} canBlame={kmCanBlame} />
        <div className="kpi-legend">
          <span>{t('ui.kpi.km.per-order', { km: empty ? unknown : formatNumber(v.assigned ? v.km / v.assigned : 0, 1) })}</span>
        </div>
        <BaselineLine current={v.km} baseline={base((m) => m.distance_total_km)} higherIsBetter={false} digits={1} unit={t('ui.kpi.km')} unknown={empty} canPraise={kmCanPraise} canBlame={kmCanBlame} />
      </div>
    </section>
  )
}

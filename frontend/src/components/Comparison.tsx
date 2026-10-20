import { cx } from '../classes'
import { assignedOrderIds, compareWithBaseline, engineerComparison, tierCoverage } from '../derive'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { formatNumber, formatPercent } from '../i18n/format'
import {
  difference,
  emergenciesInNorm,
  engineerPool,
  idleVisits,
  loadRange,
  ordersPerEngineer,
  signedNumber,
  startedWithMargin,
  travelShare,
  type Ratio,
} from '../kpi'
import type { ControlReference, Matched, Metrics, Plan, Scenario } from '../types'
import { EngineerName } from './common'
import './Comparison.css'

interface Row {
  title: string
  ours: string
  base: string
  delta: string
  better: boolean | null
  hint?: string
  sub?: boolean
}

const betterThan = (current: number, base: number, higherIsBetter: boolean) => compareWithBaseline(current, base, higherIsBetter).better

function numberRow(title: string, ours: number, base: number, digits: number, higherIsBetter: boolean | null): Row {
  const shown = (value: number) => Number(value.toFixed(digits))
  return {
    title,
    ours: formatNumber(ours, digits),
    base: formatNumber(base, digits),
    delta: signedNumber(shown(ours) - shown(base), digits),
    better: higherIsBetter === null ? null : betterThan(shown(ours), shown(base), higherIsBetter),
  }
}

interface Shown {
  value: (value: number) => string
  digits: number
  percent?: boolean
}

const PER_ENGINEER: Shown = { value: (value) => formatNumber(value, 1), digits: 1 }
const MINUTES: Shown = { value: (value) => formatNumber(value), digits: 0 }
const SHARE: Shown = { value: (value) => formatPercent(value), digits: 0, percent: true }
const NO_DELTA = { delta: '', better: null }

function optionalRow(title: string, ours: number | null, base: number | null, shown: Shown, higherIsBetter: boolean, t: Translator): Row {
  return {
    title,
    ours: ours === null ? t('ui.kpi.none') : shown.value(ours),
    base: base === null ? t('ui.kpi.none') : shown.value(base),
    ...(ours !== null && base !== null ? difference(ours, base, shown.digits, higherIsBetter, shown.percent) : NO_DELTA),
  }
}

function ratioRow(title: string, ours: Ratio | null, base: Ratio | null, t: Translator): Row {
  const text = (value: Ratio | null) => (value ? t('ui.kpi.ratio', { ...value }) : t('ui.kpi.none'))
  return {
    title,
    ours: text(ours),
    base: text(base),
    ...(ours && base ? difference(ours.part / ours.whole, base.part / base.whole, 0, true, true) : NO_DELTA),
  }
}

function coverageRows(m: Metrics, b: Metrics, optimized: Plan, baseline: Plan, scenario: Scenario, t: Translator): Row[] {
  const tiersOurs = tierCoverage(scenario, assignedOrderIds(optimized))
  const tiersBase = tierCoverage(scenario, assignedOrderIds(baseline))
  const assigned = (x: Metrics) => t('ui.kpi.cmp.assigned.value', { assigned: x.assigned, total: x.orders_total, share: x.orders_total ? formatPercent(x.assigned / x.orders_total) : t('ui.kpi.none') })

  const rows: Row[] = [{ ...numberRow(t('ui.kpi.cmp.assigned'), m.assigned, b.assigned, 0, true), ours: assigned(m), base: assigned(b) }]
  for (const tier of tiersOurs) {
    const baseAssigned = tiersBase.find((other) => other.tier === tier.tier)?.assigned ?? 0
    rows.push({
      ...numberRow(t('ui.kpi.cmp.tier', { tier: tier.tier }), tier.assigned, baseAssigned, 0, true),
      ours: `${tier.assigned}/${tier.total}`,
      base: `${baseAssigned}/${tier.total}`,
      sub: true,
    })
  }
  if (m.response_measured === 0 && b.response_measured === 0) {
    return rows
  }
  rows.push({ ...ratioRow(t('ui.kpi.cmp.emergencies'), emergenciesInNorm(m), emergenciesInNorm(b), t), sub: true })
  rows.push({ ...optionalRow(t('ui.kpi.cmp.response'), medianResponse(m), medianResponse(b), MINUTES, false, t), hint: m.response_measured > 0 ? t('ui.kpi.cmp.response.hint', { max: m.response_max_min }) : undefined, sub: true })

  return rows
}

const medianResponse = (x: Metrics) => (x.response_measured > 0 ? x.response_median_min : null)

function engineerText(x: Metrics, t: Translator): string {
  const pool = engineerPool(x)
  return pool ? t('ui.kpi.cmp.engineers.pool', { ...pool }) : t('ui.kpi.cmp.engineers.value', { used: x.engineers_used, total: x.engineers_total })
}

function costRows(m: Metrics, b: Metrics, t: Translator): Row[] {
  const fewer = m.assigned < b.assigned
  return [
    { ...numberRow(t('ui.kpi.cmp.engineers'), m.engineers_used, b.engineers_used, 0, false), ours: engineerText(m, t), base: engineerText(b, t) },
    { ...numberRow(t('ui.kpi.cmp.km'), m.distance_total_km, b.distance_total_km, 1, fewer ? null : false), hint: fewer ? t('ui.kpi.cmp.km.hint') : undefined },
    numberRow(t('ui.kpi.cmp.km-per-order'), m.distance_per_order_km, b.distance_per_order_km, 2, false),
  ]
}

function serviceRows(m: Metrics, b: Metrics, optimized: Plan, baseline: Plan, t: Translator): Row[] {
  const idleOurs = idleVisits(optimized)
  const idleBase = idleVisits(baseline)
  const loadText = (x: Metrics) => {
    const load = loadRange(x)
    return load ? t('ui.kpi.cmp.load.value', { least: formatPercent(load.least), mean: formatPercent(load.mean), most: formatPercent(load.most) }) : t('ui.kpi.none')
  }

  return [
    ratioRow(t('ui.kpi.cmp.margin'), startedWithMargin(m), startedWithMargin(b), t),
    optionalRow(t('ui.kpi.cmp.orders-per-engineer'), ordersPerEngineer(m), ordersPerEngineer(b), PER_ENGINEER, true, t),
    { title: t('ui.kpi.cmp.load'), ours: loadText(m), base: loadText(b), delta: '', better: null },
    optionalRow(t('ui.kpi.cmp.travel-share'), travelShare(m), travelShare(b), SHARE, false, t),
    numberRow(t('ui.kpi.cmp.idle'), idleOurs.count, idleBase.count, 0, false),
    { ...numberRow(t('ui.kpi.cmp.idle-longest'), idleOurs.longest, idleBase.longest, 0, false), sub: true },
    { ...numberRow(t('ui.kpi.cmp.idle-total'), idleOurs.total, idleBase.total, 0, false), sub: true },
  ]
}

function ratingRows(m: Metrics, b: Metrics, t: Translator): Row[] {
  const pair = (x: number | undefined, y: number | undefined) => `${x ?? 0} / ${y ?? 0}`
  return [
    numberRow(t('ui.kpi.cmp.rating'), m.rating_average_assigned ?? 0, b.rating_average_assigned ?? 0, 2, true),
    numberRow(t('ui.kpi.cmp.work'), m.work_min_total, b.work_min_total, 0, null),
    numberRow(t('ui.kpi.cmp.base-work'), m.base_work_min_total ?? m.work_min_total, b.base_work_min_total ?? b.work_min_total, 0, null),
    { title: t('ui.kpi.cmp.complexity'), ours: pair(m.complex_orders, m.simple_orders), base: pair(b.complex_orders, b.simple_orders), delta: '', better: null },
    { title: t('ui.kpi.cmp.rated'), ours: pair(m.rating_by_tier?.excellent, m.rating_by_tier?.good), base: pair(b.rating_by_tier?.excellent, b.rating_by_tier?.good), delta: '', better: null },
    numberRow(t('ui.kpi.cmp.unrated'), m.rating_unrated_assigned ?? 0, b.rating_unrated_assigned ?? 0, 0, null),
    numberRow(t('ui.kpi.cmp.reserve'), m.reserve_used ?? 0, b.reserve_used ?? 0, 0, null),
  ]
}

function comparisonRows(optimized: Plan, baseline: Plan, scenario: Scenario, t: Translator): Row[] {
  const m = optimized.metrics
  const b = baseline.metrics
  return [...coverageRows(m, b, optimized, baseline, scenario, t), ...costRows(m, b, t), ...serviceRows(m, b, optimized, baseline, t), ...ratingRows(m, b, t)]
}

function verdict(m: Metrics, b: Metrics, t: Translator): string {
  const jobs = m.assigned - b.assigned
  const dist = m.distance_total_km - b.distance_total_km

  let jobsText = t('ui.kpi.cmp.verdict.same')
  if (jobs > 0) {
    jobsText = t('ui.kpi.cmp.verdict.more', { count: jobs })
  } else if (jobs < 0) {
    jobsText = t('ui.kpi.cmp.verdict.fewer', { count: -jobs })
  }
  let kmText = t('ui.kpi.cmp.verdict.km-same')
  if (dist <= -0.05) {
    kmText = t('ui.kpi.cmp.verdict.km-less', { km: formatNumber(-dist, 1) })
  } else if (dist >= 0.05) {
    kmText = t('ui.kpi.cmp.verdict.km-more', { km: formatNumber(dist, 1) })
  }

  const key = jobs < 0 && dist <= -0.05 ? 'ui.kpi.cmp.verdict.shorter' : 'ui.kpi.cmp.verdict'
  return t(key, { jobs: jobsText, km: kmText })
}

interface ComparisonProps {
  matched: Matched
}

export function Comparison({ matched }: ComparisonProps) {
  const t = useT()
  const { optimized, baseline, control, scenario } = matched
  const m = optimized.metrics
  const b = baseline.metrics
  const perEngineer = engineerComparison(scenario, optimized, baseline)
  const maxKm = Math.max(
    1,
    ...perEngineer.flatMap((row) => [row.optimized?.km ?? 0, row.baseline?.km ?? 0]),
  )
  const km = t('ui.kpi.km')

  return (
    <div className="comparison">
      <div className="cmp-col">
        <div className="cmp-meta muted small">{t(`ui.kpi.cmp.pair.${optimized.origin ?? 'solver'}`)}</div>

        <p className="verdict-line">{verdict(m, b, t)}</p>

        <table className="table">
          <thead>
            <tr>
              <th>{t('ui.kpi.cmp.metric')}</th>
              <th className="num">{t('ui.kpi.cmp.ours')}</th>
              <th className="num">{t('ui.kpi.cmp.base')}</th>
              <th className="num">{t('ui.kpi.cmp.delta')}</th>
            </tr>
          </thead>
          <tbody>
            {comparisonRows(optimized, baseline, scenario, t).map((row) => (
              <tr key={row.title} className={row.sub ? 'sub' : ''}>
                <td>
                  {row.title}
                  {row.hint && <div className="small muted">{row.hint}</div>}
                </td>
                <td className="num mono strong">{row.ours}</td>
                <td className="num mono">{row.base}</td>
                <td className={cx('num mono delta', row.better === true && 'good', row.better === false && 'bad')}>
                  {row.delta}
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <ControlBlock control={control} m={m} />
      </div>
      <div className="cmp-col">
        <h4 className="section-title">{t('ui.kpi.cmp.by-engineer')}</h4>
        <div className="legend-inline small">
          <span>
            <i className="swatch ours" /> {t('ui.kpi.cmp.legend.ours')}
          </span>
          <span>
            <i className="swatch base" /> {t('ui.kpi.cmp.legend.base')}
          </span>
        </div>
        <table className="table engineer-km">
          <thead>
            <tr>
              <th>{t('ui.kpi.cmp.engineer')}</th>
              <th className="num">{t('ui.kpi.cmp.ours')}</th>
              <th className="num">{t('ui.kpi.cmp.base')}</th>
              <th className="bars-col" aria-hidden />
            </tr>
          </thead>
          <tbody>
            {perEngineer.map(({ engineer, optimized: o, baseline: base }) => (
              <tr key={engineer.id}>
                <td>
                  <EngineerName engineers={scenario.engineers} id={engineer.id} />
                </td>
                <td className="num mono">
                  {o ? (
                    <>
                      <b>{formatNumber(o.km, 1)}</b> {km} <span className="muted">· {t('ui.kpi.cmp.visits', { count: o.visits })}</span>
                    </>
                  ) : (
                    <span className="inactive">{t('ui.kpi.cmp.stays')}</span>
                  )}
                </td>
                <td className="num mono">
                  {base ? (
                    <>
                      {formatNumber(base.km, 1)} {km} <span className="muted">· {t('ui.kpi.cmp.visits', { count: base.visits })}</span>
                    </>
                  ) : (
                    <span className="inactive">{t('ui.kpi.cmp.stays')}</span>
                  )}
                </td>
                <td className="bars-col">
                  <div className="bar ours" style={{ width: `${((o?.km ?? 0) / maxKm) * 100}%` }} />
                  <div className="bar base" style={{ width: `${((base?.km ?? 0) / maxKm) * 100}%` }} />
                </td>
              </tr>
            ))}
            <tr className="total">
              <td>{t('ui.kpi.cmp.total')}</td>
              <td className="num mono">
                <b>{formatNumber(m.distance_total_km, 1)}</b> {km} · {t('ui.kpi.cmp.total.orders', { count: m.assigned })}
              </td>
              <td className="num mono">
                {formatNumber(b.distance_total_km, 1)} {km} · {t('ui.kpi.cmp.total.orders', { count: b.assigned })}
              </td>
              <td />
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  )
}

const controlNumber = (value: number) => formatNumber(value, Number.isInteger(value) ? 0 : 2)

function ControlBlock({ control, m }: { control: ControlReference; m: Metrics }) {
  const t = useT()
  if (!control.available) {
    return (
      <>
        <h4 className="section-title">{t('ui.kpi.cmp.control.title')}</h4>
        <p className="small muted">{t('ui.kpi.cmp.control.none')}</p>
      </>
    )
  }

  return (
    <>
      <h4 className="section-title">{t('ui.kpi.cmp.control.title')}</h4>
      <table className="table">
        <thead>
          <tr>
            <th>{t('ui.kpi.cmp.metric')}</th>
            <th className="num">{t('ui.kpi.cmp.ours')}</th>
            <th className="num">{t('ui.kpi.cmp.control.column')}</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>{t('ui.kpi.cmp.control.done')}</td>
            <td className="num mono">{t('ui.kpi.ratio', { part: m.assigned, whole: m.orders_total })}</td>
            <td className="num mono">{t('ui.kpi.ratio', { part: control.covered_orders, whole: m.orders_total })}</td>
          </tr>
          {control.rows.map((row) => (
            <tr key={row.title}>
              <td>{row.title}</td>
              <td className="num mono">{controlNumber(row.ours)}</td>
              <td className="num mono">{controlNumber(row.control)}</td>
            </tr>
          ))}
          <tr>
            <td>{t('ui.kpi.cmp.control.late')}</td>
            <td className="num mono">{m.rescheduled}</td>
            <td className={cx('num mono', control.late_starts > 0 && 'delta bad')}>{control.late_starts}</td>
          </tr>
        </tbody>
      </table>
      {control.summary && <p className="small">{control.summary}</p>}
      {control.covered_orders !== m.assigned && (
        <p className="small muted">{t('ui.kpi.cmp.control.covers', { covered: control.covered_orders, planned: m.assigned })}</p>
      )}
    </>
  )
}

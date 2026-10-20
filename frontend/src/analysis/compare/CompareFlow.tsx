import { useEffect, useMemo, useState } from 'react'

import { comparePair } from '../../derive'
import { formatKm, formatNumber } from '../../i18n/format'
import { useT } from '../../i18n/I18nProvider'
import type { Plan, Scenario } from '../../types'
import { changesBetween, planChanges } from '../../variant-diff'
import { EngineerPair } from './EngineerPair'
import { EngineerDiff } from './EngineerDiff'
import { UNPLACED, bandOfOrder, buildFlowModel, type EngineerSelection } from './flow'
import './compare.css'

interface CompareFlowProps {
  before: Plan
  after: Plan
  scenario: Scenario
  beforeLabel: string
  afterLabel: string
  selectedOrder: string | null
  onSelectOrder: (orderId: string | null) => void
  onSelectEngineers: (engineerIds: string[]) => void
}

export function CompareFlow({ before, after, scenario, beforeLabel, afterLabel, selectedOrder, onSelectOrder, onSelectEngineers }: CompareFlowProps) {
  const t = useT()
  const model = useMemo(() => buildFlowModel(before, after, scenario), [before, after, scenario])
  const [pair, setPair] = useState<EngineerSelection>({ from: null, to: null })
  const [focusOrder, setFocusOrder] = useState<string | null>(null)
  const [showAll, setShowAll] = useState(false)

  useEffect(() => {
    setPair({ from: null, to: null })
    setFocusOrder(null)
    setShowAll(false)
  }, [model])

  useEffect(() => {
    if (selectedOrder === null) {
      return
    }
    setFocusOrder(selectedOrder)
    const band = bandOfOrder(model, selectedOrder)
    if (band) {
      setPair({ from: band.from, to: band.to })
    }
  }, [selectedOrder, model])

  const pickOrder = (orderId: string) => {
    setFocusOrder(orderId)
    const band = bandOfOrder(model, orderId)
    if (band) {
      setPair({ from: band.from, to: band.to })
    }
    onSelectOrder(orderId)
  }

  const pickPair = (next: EngineerSelection) => {
    setFocusOrder(null)
    setPair(next)
    const ids = [next.from, next.to].filter((id): id is string => id !== null && id !== UNPLACED)
    onSelectEngineers([...new Set(ids)])
  }

  return (
    <section className="cf" aria-label={t('ui.compare.label')}>
      <header className="cf-head">
        <div className="cf-head-main">
          <Summary before={before} after={after} />
          <ChangeSummary before={before} after={after} />
        </div>
        <div className="cf-filters">
          <span>{t('ui.compare.flow.subtitle')}</span>
          <label className="cf-show-all">
            <input type="checkbox" checked={showAll} onChange={(event) => setShowAll(event.target.checked)} />
            {t('ui.compare.diff.showAll')}
          </label>
          {(pair.from !== null || pair.to !== null) && (
            <button type="button" onClick={() => pickPair({ from: null, to: null })}>{t('ui.compare.diff.clear')}</button>
          )}
        </div>
      </header>
      <EngineerDiff
        key={`${before.id}:${after.id}:${showAll}`}
        model={model}
        engineers={scenario.engineers}
        pair={pair}
        showAll={showAll}
        beforeLabel={beforeLabel}
        afterLabel={afterLabel}
        onPair={pickPair}
      />
      {pair.from !== null && pair.to !== null && (
        <section className="cf-pair-detail" aria-label={t('ui.compare.pair.panel')}>
          <EngineerPair
            model={model}
            engineers={scenario.engineers}
            from={pair.from}
            to={pair.to}
            focusOrder={focusOrder}
            beforeLabel={t('ui.compare.diff.before', { title: beforeLabel })}
            afterLabel={t('ui.compare.diff.after', { title: afterLabel })}
            onPickOrder={pickOrder}
          />
        </section>
      )}
    </section>
  )
}

function ChangeSummary({ before, after }: { before: Plan; after: Plan }) {
  const t = useT()
  const changes = planChanges(before, after)
  const affected = changesBetween(before, after).routes.length
  const totalOrders = before.metrics.orders_total
  const totalEngineers = before.metrics.engineers_total
  const parts = [
    changes.shifted.length > 0 ? t('ui.compare.changes.shifted', { count: changes.shifted.length }) : null,
    changes.removed.length > 0 ? t('ui.compare.changes.removed', { count: changes.removed.length }) : null,
    changes.added.length > 0 ? t('ui.compare.changes.added', { count: changes.added.length }) : null,
  ].filter((part): part is string => part !== null)

  return (
    <div className="cf-changes" aria-label={t('ui.compare.changes.title')}>
      <div className="cf-changes-head">
        <span>{t('ui.compare.changes.title')}</span>
        <b>{formatNumber(changes.count + changes.added.length)}</b>
      </div>
      <p>{t('ui.compare.changes.reassigned', { count: changes.transferred.length, total: totalOrders })}</p>
      <p>{t('ui.compare.changes.affected', { count: affected, total: totalEngineers })}</p>
      {parts.length > 0 && <p className="cf-changes-parts">{parts.join(' · ')}</p>}
    </div>
  )
}

function Summary({ before, after }: { before: Plan; after: Plan }) {
  const t = useT()
  const comparison = comparePair(before.metrics, after.metrics)
  const shown = (key: string, value: number) => (key === 'km' ? formatKm(value) : formatNumber(value))
  const delta = (a: number, b: number, key: string) => {
    const difference = Math.round((b - a) * 10) / 10
    if (difference === 0) {
      return t('ui.compare.metric.same')
    }
    const sign = difference > 0 ? '+' : '−'
    return sign + shown(key, Math.abs(difference))
  }

  return (
    <dl className="cf-summary" aria-label={t('ui.compare.summary')}>
      {comparison.rows.map((row) => (
        <div key={row.key} className={`cf-summary-row ${row.better === false ? 'better' : row.better === true ? 'worse' : 'even'}`}>
          <dt>{t(`ui.compare.metric.${row.key}`)}</dt>
          <dd>
            <b>{shown(row.key, row.a)}</b>
            <span className="cf-summary-sep">→</span>
            <span>{shown(row.key, row.b)}</span>
            <span className="cf-summary-delta">{delta(row.a, row.b, row.key)}</span>
          </dd>
        </div>
      ))}
    </dl>
  )
}

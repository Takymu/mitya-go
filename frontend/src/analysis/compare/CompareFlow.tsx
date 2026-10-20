import { useEffect, useMemo, useState } from 'react'

import { comparePair } from '../../derive'
import { formatKm, formatNumber } from '../../i18n/format'
import { useAnalysisT as useT } from '../i18n'
import type { Plan, Scenario } from '../../types'
import { changesBetween, planChanges } from '../../variant-diff'
import { EngineerPair } from './EngineerPair'
import { FlowAlluvial } from './FlowAlluvial'
import { UNPLACED, bandOfOrder, buildFlowModel, mostChanged, type EngineerSelection } from './flow'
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
  const detailPair = pair.from !== null && pair.to !== null ? pair : mostChanged(model) ?? pair

  useEffect(() => {
    setPair({ from: null, to: null })
    setFocusOrder(null)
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
      </header>
      <div className="cf-grid">
        <section className="cf-col cf-flow-col">
          <div className="cf-col-head">
            <h3>{t('ui.compare.flow.title')}</h3>
            <span className="cf-col-sub">{t('ui.compare.flow.subtitle')}</span>
            {(pair.from !== null || pair.to !== null) && (
              <span className="cf-filters" role="group" aria-label={t('ui.analysis.filter.label')}>
                <span>{t('ui.analysis.filter.label')}</span>
                <button className="cf-flow-reset" type="button" onClick={() => pickPair({ from: null, to: null })}>{t('ui.compare.diff.clear')}</button>
              </span>
            )}
          </div>
          <FlowAlluvial model={model} engineers={scenario.engineers} pair={pair} focusOrder={focusOrder} beforeLabel={beforeLabel} afterLabel={afterLabel} onPair={pickPair} />
        </section>
        <section className="cf-col cf-pair-col">
          <div className="cf-col-head"><h3>{t('ui.compare.pair.panel')}</h3></div>
          <div className="cf-pair-scroll">
            <EngineerPair
              model={model}
              engineers={scenario.engineers}
              from={detailPair.from}
              to={detailPair.to}
              focusOrder={focusOrder}
              beforeLabel={beforeLabel}
              afterLabel={afterLabel}
              onPickOrder={pickOrder}
            />
          </div>
        </section>
      </div>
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
      {comparison.rows.map((row) => {
        const higherIsBetter = row.key === 'emergencies' || row.key === 'orders'
        const better = row.a === row.b ? null : higherIsBetter ? row.b > row.a : row.b < row.a
        return <div key={row.key} className={`cf-summary-row ${better === true ? 'better' : better === false ? 'worse' : 'even'}`}>
          <dt>{t(`ui.compare.metric.${row.key}`)}</dt>
          <dd>
            <b>{shown(row.key, row.a)}</b>
            <span className="cf-summary-sep">→</span>
            <span>{shown(row.key, row.b)}</span>
            <span className="cf-summary-delta">{better !== null && <span className="cf-summary-direction">{t(better ? 'ui.analysis.metric.better' : 'ui.analysis.metric.worse')} </span>}{delta(row.a, row.b, row.key)}</span>
          </dd>
        </div>
      })}
    </dl>
  )
}

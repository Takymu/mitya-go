import { useEffect, useMemo, useState } from 'react'

import { comparePair } from '../../derive'
import { formatKm, formatNumber } from '../../i18n/format'
import { useT } from '../../i18n/I18nProvider'
import type { Plan, Scenario } from '../../types'
import { changesBetween, planChanges } from '../../variant-diff'
import { EngineerPair } from './EngineerPair'
import { FlowAlluvial, type FlowPair } from './FlowAlluvial'
import { UNPLACED, bandOfOrder, buildFlowModel, mostChanged, orderMatches, sortOrders } from './flow'
import { OrderTrace } from './OrderTrace'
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
  const [pair, setPair] = useState<FlowPair>(() => mostChanged(model) ?? { from: null, to: null })
  const [focusOrder, setFocusOrder] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const matches = useMemo(() => orderMatches(model, query), [model, query])
  const orders = useMemo(() => (query.trim() ? matches : sortOrders(model.orders)), [query, matches, model.orders])

  useEffect(() => {
    setPair(mostChanged(model) ?? { from: null, to: null })
    setFocusOrder(null)
    setQuery('')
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

  useEffect(() => {
    if (!query.trim()) {
      return
    }
    const only = matches.length === 1 ? matches[0].id : null
    setFocusOrder(only)
    if (only) {
      const band = bandOfOrder(model, only)
      if (band) {
        setPair({ from: band.from, to: band.to })
      }
    }
  }, [query, matches, model])

  const pickOrder = (orderId: string) => {
    setFocusOrder(orderId)
    const band = bandOfOrder(model, orderId)
    if (band) {
      setPair({ from: band.from, to: band.to })
    }
    onSelectOrder(orderId)
  }

  const pickPair = (next: FlowPair) => {
    setFocusOrder(null)
    setPair(next)
    const ids = [next.from, next.to].filter((id): id is string => id !== null && id !== UNPLACED)
    onSelectEngineers([...new Set(ids)])
  }

  const clearSearch = () => {
    setQuery('')
    setFocusOrder(null)
  }

  return (
    <section className="cf" aria-label={t('ui.compare.label')}>
      <header className="cf-head">
        <div className="cf-head-main">
          <Summary before={before} after={after} />
          <ChangeSummary before={before} after={after} />
        </div>
        <label className="cf-search">
          <span className="sr-only">{t('ui.compare.search.label')}</span>
          <input
            type="search"
            value={query}
            placeholder={t('ui.compare.search.placeholder')}
            aria-label={t('ui.compare.search.label')}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && matches.length > 0) {
                event.preventDefault()
                pickOrder(matches[0].id)
              }
              if (event.key === 'Escape') {
                clearSearch()
              }
            }}
          />
          {query && (
            <button type="button" className="cf-search-clear" aria-label={t('ui.compare.search.clear')} onClick={clearSearch}>
              ×
            </button>
          )}
        </label>
      </header>
      <div className="cf-grid">
        <section className="cf-col cf-flow-col">
          <div className="cf-col-head">
            <h3>{t('ui.compare.flow.title')}</h3>
            <span className="cf-col-sub">{t('ui.compare.flow.subtitle')}</span>
          </div>
          <FlowAlluvial
            model={model}
            engineers={scenario.engineers}
            pair={pair}
            focusOrder={focusOrder}
            beforeLabel={beforeLabel}
            afterLabel={afterLabel}
            onPair={pickPair}
          />
        </section>
        <section className="cf-col cf-orders-col">
          <div className="cf-col-head">
            <h3>{t('ui.compare.orders.title')}</h3>
            <span className="cf-n">{orders.length}</span>
          </div>
          <OrderTrace orders={orders} engineers={scenario.engineers} focusOrder={focusOrder} onPick={pickOrder} />
        </section>
        <section className="cf-col cf-pair-col">
          <div className="cf-col-head">
            <h3>{t('ui.compare.pair.panel')}</h3>
          </div>
          <div className="cf-pair-scroll">
            <EngineerPair
              model={model}
              engineers={scenario.engineers}
              from={pair.from}
              to={pair.to}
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
        <b>{formatNumber(changes.count)}</b>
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
    const difference = Math.round((a - b) * 10) / 10
    if (difference === 0) {
      return t('ui.compare.metric.same')
    }
    const sign = difference > 0 ? '+' : '−'
    return sign + shown(key, Math.abs(difference))
  }

  return (
    <dl className="cf-summary" aria-label={t('ui.compare.summary')}>
      {comparison.rows.map((row) => (
        <div key={row.key} className={`cf-summary-row ${row.better === true ? 'better' : row.better === false ? 'worse' : 'even'}`}>
          <dt>{t(`ui.compare.metric.${row.key}`)}</dt>
          <dd>
            <b>{shown(row.key, row.a)}</b>
            <span className="cf-summary-sep">/</span>
            <span>{shown(row.key, row.b)}</span>
            <span className="cf-summary-delta">{delta(row.a, row.b, row.key)}</span>
          </dd>
        </div>
      ))}
    </dl>
  )
}

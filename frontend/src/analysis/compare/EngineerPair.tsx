import { Fragment } from 'react'

import { useEngineerFocus } from '../../colors'
import { useT } from '../../i18n/I18nProvider'
import { formatKm, formatNumber } from '../../i18n/format'
import type { Engineer } from '../../types'
import { OrderItem } from './OrderTrace'
import { UNPLACED, pairView, sortOrders, type EngineerNode, type FlowModel, type OrderMove } from './flow'

interface EngineerPairProps {
  model: FlowModel
  engineers: Engineer[]
  from: string | null
  to: string | null
  focusOrder: string | null
  beforeLabel: string
  afterLabel: string
  onPickOrder: (orderId: string) => void
}

const nameOf = (engineers: Engineer[], id: string) => (id === UNPLACED ? '' : engineers.find((engineer) => engineer.id === id)?.name ?? id)

export function EngineerPair({ model, engineers, from, to, focusOrder, beforeLabel, afterLabel, onPickOrder }: EngineerPairProps) {
  const t = useT()
  const focus = useEngineerFocus()
  const colorOf = (id: string) => (id === UNPLACED ? 'var(--bad)' : focus.colorOf(id))
  if (from === null || to === null) {
    return <p className="cf-empty cf-pair-hint">{t('ui.compare.pair.pick')}</p>
  }
  const view = pairView(model, from, to)
  const same = from === to
  const sourceName = from === UNPLACED ? t('ui.compare.flow.unplaced') : nameOf(engineers, from)
  const targetName = to === UNPLACED ? t('ui.compare.flow.unplaced') : nameOf(engineers, to)
  const moved = view.sourceToTarget.length + (same ? 0 : view.targetToSource.length)
  const gained = view.sourceGained.length + (same ? 0 : view.targetGained.length)
  const lost = view.sourceLost.length + (same ? 0 : view.targetLost.length)
  const list = (title: string, kind: string, orders: OrderMove[]) =>
    orders.length > 0 ? (
      <PairList title={title} kind={kind} orders={orders} engineers={engineers} focusOrder={focusOrder} onPickOrder={onPickOrder} />
    ) : null

  return (
    <div className="cf-pair">
      <header className="cf-pair-head">
        <h3>
          <i className="cf-label-dot" style={{ background: colorOf(from) }} aria-hidden />
          {same ? t('ui.compare.pair.sameTitle', { name: sourceName }) : t('ui.compare.pair.title', { from: sourceName, to: targetName })}
          {!same && <i className="cf-label-dot" style={{ background: colorOf(to) }} aria-hidden />}
        </h3>
      </header>
      <dl className="cf-pair-stats">
        <div className="cf-pair-stat" data-kind={same ? 'kept' : 'moved'}>
          <dt>{same ? t('ui.compare.pair.stats.kept') : t('ui.compare.pair.stats.moved')}</dt>
          <dd>{same ? view.sourceKept.length : moved}</dd>
        </div>
        <div className="cf-pair-stat" data-kind="gained">
          <dt>{t('ui.compare.pair.stats.gained')}</dt>
          <dd>{gained}</dd>
        </div>
        <div className="cf-pair-stat" data-kind="lost">
          <dt>{t('ui.compare.pair.stats.lost')}</dt>
          <dd>{lost}</dd>
        </div>
      </dl>
      <div className="cf-pair-eng">
        <EngineerSide node={view.source} name={sourceName} color={colorOf(from)} dimmed={focus.dimmed(from)} beforeLabel={beforeLabel} afterLabel={afterLabel} />
        <EngineerSide node={view.target} name={targetName} color={colorOf(to)} dimmed={focus.dimmed(to)} beforeLabel={beforeLabel} afterLabel={afterLabel} />
      </div>
      {!same && (
        <>
          <PairList
            title={t('ui.compare.pair.list.moved', { from: sourceName, to: targetName })}
            kind="moved"
            orders={view.sourceToTarget}
            engineers={engineers}
            focusOrder={focusOrder}
            onPickOrder={onPickOrder}
          />
          <PairList
            title={t('ui.compare.pair.list.moved', { from: targetName, to: sourceName })}
            kind="received"
            orders={view.targetToSource}
            engineers={engineers}
            focusOrder={focusOrder}
            onPickOrder={onPickOrder}
          />
        </>
      )}
      {list(t('ui.compare.pair.list.keptBy', { name: sourceName }), 'kept', view.sourceKept)}
      {!same && list(t('ui.compare.pair.list.keptBy', { name: targetName }), 'kept', view.targetKept)}
      {list(t('ui.compare.pair.list.shifted', { name: sourceName }), 'shifted', view.sourceShifted)}
      {!same && list(t('ui.compare.pair.list.shifted', { name: targetName }), 'shifted', view.targetShifted)}
      {list(t('ui.compare.pair.list.gainedBy', { name: sourceName }), 'gained', view.sourceGained)}
      {!same && list(t('ui.compare.pair.list.gainedBy', { name: targetName }), 'gained', view.targetGained)}
      {list(t('ui.compare.pair.list.lostBy', { name: sourceName }), 'lost', view.sourceLost)}
      {!same && list(t('ui.compare.pair.list.lostBy', { name: targetName }), 'lost', view.targetLost)}
    </div>
  )
}

interface EngineerSideProps {
  node: EngineerNode | null
  name: string
  color: string
  dimmed: boolean
  beforeLabel: string
  afterLabel: string
}

function EngineerSide({ node, name, color, dimmed, beforeLabel, afterLabel }: EngineerSideProps) {
  const t = useT()
  const rows = [
    { key: 'emergencies', before: formatNumber(node?.beforeEmergencies ?? 0), after: formatNumber(node?.afterEmergencies ?? 0) },
    { key: 'orders', before: formatNumber(node?.before ?? 0), after: formatNumber(node?.after ?? 0) },
    { key: 'km', before: formatKm(node?.beforeKm ?? 0), after: formatKm(node?.afterKm ?? 0) },
    { key: 'end', before: node?.beforeEnd ?? t('ui.compare.pair.noRoute'), after: node?.afterEnd ?? t('ui.compare.pair.noRoute') },
    {
      key: 'travel',
      before: t('ui.compare.pair.minutes', { count: node?.beforeTravel ?? 0 }),
      after: t('ui.compare.pair.minutes', { count: node?.afterTravel ?? 0 }),
    },
  ]

  return (
    <section className="cf-pair-eng-side" aria-label={name} style={{ opacity: dimmed ? 0.5 : undefined }}>
      <div className="cf-pair-eng-head">
        <i className="cf-label-dot" style={{ background: color }} aria-hidden />
        <b>{name}</b>
      </div>
      <div className="cf-facts cf-facts-pair">
        <span />
        <span className="cf-facts-col">{beforeLabel}</span>
        <span className="cf-facts-col">{afterLabel}</span>
        {rows.map((row) => (
          <Fragment key={row.key}>
            <span className="cf-facts-name">{t(`ui.compare.pair.fact.${row.key}`)}</span>
            <span>{row.before}</span>
            <span>{row.after}</span>
          </Fragment>
        ))}
      </div>
    </section>
  )
}

interface PairListProps {
  title: string
  kind: string
  orders: OrderMove[]
  engineers: Engineer[]
  focusOrder: string | null
  onPickOrder: (orderId: string) => void
}

function PairList({ title, kind, orders, engineers, focusOrder, onPickOrder }: PairListProps) {
  const t = useT()
  return (
    <section className="cf-pair-list" data-kind={kind}>
      <h4>
        {title} <span className="cf-n">{orders.length}</span>
      </h4>
      {orders.length === 0 ? (
        <p className="cf-empty">{t('ui.compare.pair.list.empty')}</p>
      ) : (
        <ul>
          {sortOrders(orders).map((order) => (
            <li key={order.id}>
              <OrderItem order={order} engineers={engineers} selected={order.id === focusOrder} onPick={onPickOrder} />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

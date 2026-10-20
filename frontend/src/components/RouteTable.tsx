import { Fragment, useEffect, useRef, useState } from 'react'

import { cx } from '../classes'
import { useEngineerFocus } from '../colors'
import { displayAddress, ordersById } from '../derive'
import { formatDuration, formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { TRANSPORT_RU } from '../labels'
import { minutes } from '../time'
import type { Engineer, Order, Plan, Route, Scenario, Stop } from '../types'
import { AddressLink } from './common'
import './RouteTable.css'

export type SortKey = 'engineer' | 'order' | 'workType' | 'time'
export interface SortState {
  key: SortKey
  descending: boolean
}

interface RouteGroup {
  engineer: Engineer
  route: Route
}

interface IndexedStop {
  stop: Stop
  index: number
}

export interface FlatStop extends IndexedStop {
  engineer: Engineer
}

export function nextSort(current: SortState | null, key: SortKey): SortState | null {
  if (current?.key !== key) {
    return { key, descending: false }
  }
  return current.descending ? null : { key, descending: true }
}

function compareText(a: string, b: string): number {
  return a.localeCompare(b, 'ru')
}

function stopCompare(key: SortKey, orders: Record<string, Order>): (a: IndexedStop, b: IndexedStop) => number {
  if (key === 'workType') {
    return (a, b) => compareText(orders[a.stop.order_id]?.work_type ?? '', orders[b.stop.order_id]?.work_type ?? '')
  }
  if (key === 'time') {
    return (a, b) => minutes(a.stop.start) - minutes(b.stop.start)
  }
  return (a, b) => a.stop.order_id.localeCompare(b.stop.order_id, 'ru', { numeric: true })
}

export function isGrouped(sort: SortState | null): boolean {
  return sort === null || sort.key === 'engineer'
}

export function sortGroups(groups: RouteGroup[], sort: SortState | null) {
  const direction = sort?.descending ? -1 : 1
  const ordered = sort?.key === 'engineer' ? [...groups].sort((a, b) => direction * compareText(a.engineer.name, b.engineer.name)) : groups
  return ordered.map(({ engineer, route }) => ({ engineer, route, stops: route.stops.map((stop, index) => ({ stop, index })) }))
}

export function sortStops(groups: RouteGroup[], sort: SortState, orders: Record<string, Order>): FlatStop[] {
  const direction = sort.descending ? -1 : 1
  const compare = stopCompare(sort.key, orders)
  const all = groups.flatMap(({ engineer, route }) => route.stops.map((stop, index) => ({ engineer, stop, index })))
  return all.sort((a, b) => direction * compare(a, b))
}

interface RouteTableProps {
  scenario: Scenario
  plan: Plan
  selectedOrder: string | null
  selectedEngineer: string | null
  changed: Set<string>
  onSelectOrder: (id: string) => void
  onGoToOrder: (id: string) => void
  onSelectEngineer: (id: string | null) => void
  onHoverEngineer?: (id: string | null) => void
}

export function RouteTable({
  scenario,
  plan,
  selectedOrder,
  selectedEngineer,
  changed,
  onSelectOrder,
  onGoToOrder,
  onSelectEngineer,
  onHoverEngineer,
}: RouteTableProps) {
  const t = useT()
  const focus = useEngineerFocus()
  const table = useRef<HTMLTableElement>(null)
  const [sort, setSort] = useState<SortState | null>(null)
  useEffect(() => {
    if (!selectedOrder) {
      return
    }
    const row = table.current?.querySelector<HTMLElement>(`tr[data-order="${CSS.escape(selectedOrder)}"]`)
    row?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [selectedOrder, selectedEngineer])

  const orders = ordersById(scenario)
  const shown = focus.active ? focus.selected : selectedEngineer === null ? null : new Set([selectedEngineer])
  const routes = scenario.engineers
    .filter((engineer) => shown === null || shown.has(engineer.id))
    .flatMap((engineer) => {
      const route = plan.routes.find((r) => r.engineer_id === engineer.id)
      return route?.stops.length ? [{ engineer, route }] : []
    })

  const grouped = isGrouped(sort)

  if (!routes.length) {
    return (
      <div className="empty-note">
        {t(shown ? 'ui.planning.routes.emptyEngineer' : 'ui.planning.routes.empty')}
      </div>
    )
  }

  function sortHeader(key: SortKey, label: string, align: string) {
    const active = sort?.key === key
    const direction = active ? (sort.descending ? 'descending' : 'ascending') : 'none'
    return (
      <th className={align} aria-sort={direction}>
        <button type="button" className="sort-head" onClick={() => setSort(nextSort(sort, key))}>
          {label}
          {active && <span className="sort-arrow">{sort.descending ? '↓' : '↑'}</span>}
        </button>
      </th>
    )
  }

  const rowProps = { orders, selectedOrder, changed, onSelectOrder, onGoToOrder, onHoverEngineer }
  const columns = grouped ? 10 : 11

  return (
    <div className="table-scroll">
      <table ref={table} className="table route-table">
        <thead>
          <tr>
            {!grouped && sortHeader('engineer', t('ui.planning.routes.engineer'), '')}
            <th className="num">{t('ui.planning.routes.number')}</th>
            {sortHeader('order', t('ui.planning.routes.order'), '')}
            {sortHeader('workType', t('ui.planning.routes.workType'), '')}
            <th>{t('ui.planning.routes.address')}</th>
            <th className="num">{t('ui.planning.routes.window')}</th>
            <th className="num">{t('ui.planning.routes.arrival')}</th>
            {sortHeader('time', t('ui.planning.routes.start'), 'num')}
            <th className="num">{t('ui.planning.routes.finish')}</th>
            <th className="num">{t('ui.planning.routes.travel')}</th>
            <th>{t('ui.planning.routes.marks')}</th>
          </tr>
        </thead>
        <tbody>
          {grouped
            ? sortGroups(routes, sort).map(({ engineer, route, stops }) => (
                <Fragment key={engineer.id}>
                  <tr className="group-row">
                    <td colSpan={columns}>
                      <button
                        type="button"
                        className="group-head"
                        data-context-kind="engineer"
                        data-context-id={engineer.id}
                        onClick={() => onSelectEngineer(selectedEngineer === engineer.id ? null : engineer.id)}
                        onMouseEnter={() => onHoverEngineer?.(engineer.id)}
                        onMouseLeave={() => onHoverEngineer?.(null)}
                        onFocus={() => onHoverEngineer?.(engineer.id)}
                        onBlur={() => onHoverEngineer?.(null)}
                        style={{ borderLeftColor: focus.colorOf(engineer.id) }}
                      >
                        <b>{engineer.name}</b>
                        <span className="muted">{t('ui.planning.routes.engineerShift', { transport: TRANSPORT_RU[engineer.transport], start: engineer.shift_start, end: engineer.shift_end })}</span>
                        <span className="group-stats">
                          {t('ui.planning.routes.stats', { visits: route.stops.length, km: formatKm(route.distance_km), travel: formatDuration(route.travel_min), end: route.end_time })}
                        </span>
                      </button>
                    </td>
                  </tr>
                  {stops.map(({ stop, index }) => (
                    <StopRow key={stop.order_id} stop={stop} index={index} engineer={null} engineerId={engineer.id} {...rowProps} />
                  ))}
                </Fragment>
              ))
            : sortStops(routes, sort!, orders).map(({ engineer, stop, index }) => (
                <StopRow key={stop.order_id} stop={stop} index={index} engineer={engineer} engineerId={engineer.id} {...rowProps} />
              ))}
        </tbody>
      </table>
    </div>
  )
}

interface StopRowProps {
  stop: Stop
  index: number
  engineer: Engineer | null
  engineerId: string
  orders: Record<string, Order>
  selectedOrder: string | null
  changed: Set<string>
  onSelectOrder: (id: string) => void
  onGoToOrder: (id: string) => void
  onHoverEngineer?: (id: string | null) => void
}

function StopRow({ stop, index, engineer, engineerId, orders, selectedOrder, changed, onSelectOrder, onGoToOrder, onHoverEngineer }: StopRowProps) {
  const t = useT()
  const order = orders[stop.order_id]
  return (
    <tr
      data-order={stop.order_id}
      data-context-kind="order"
      data-context-id={stop.order_id}
      tabIndex={0}
      className={cx('clickable', selectedOrder === stop.order_id && 'selected', stop.locked && 'locked')}
      onClick={() => onSelectOrder(stop.order_id)}
      onMouseEnter={() => onHoverEngineer?.(engineerId)}
      onMouseLeave={() => onHoverEngineer?.(null)}
      onFocus={() => onHoverEngineer?.(engineerId)}
      onBlur={() => onHoverEngineer?.(null)}
    >
      {engineer && <td>{engineer.name}</td>}
      <td className="num mono">{index + 1}</td>
      <td className="mono strong">
        {stop.order_id}
        {order?.priority === 'urgent' && <span className="badge urgent">{t('ui.planning.order.urgent')}</span>}
      </td>
      <td>{order?.work_type}</td>
      <td className="addr">
        {order?.district && <span className="muted">{order.district}, </span>}
        {order && <AddressLink onGo={() => onGoToOrder(order.id)}>{displayAddress(order.address)}</AddressLink>}
      </td>
      <td className="num mono">{order ? t('ui.planning.range', { start: order.window_start, end: order.window_end }) : ''}</td>
      <td className="num mono">
        {stop.arrival}
        {stop.wait_min > 0 && <div className="small muted">{t('ui.planning.routes.wait', { minutes: stop.wait_min })}</div>}
      </td>
      <td className="num mono strong">{stop.start}</td>
      <td className="num mono">{stop.finish}</td>
      <td className="num mono muted">
        {formatKm(stop.travel_km)}
        <div className="small">{formatDuration(stop.travel_min)}</div>
      </td>
      <td className="marks">
        {stop.locked && <span className="badge frozen">{t('ui.planning.locked')}</span>}
        {changed.has(stop.order_id) && <span className="badge changed">{t('ui.planning.routes.changed')}</span>}
        {stop.late_min > 0 && (
          <span className="badge urgent" title={t('ui.planning.routes.lateTitle')}>
            {t('ui.planning.late', { minutes: stop.late_min })}
          </span>
        )}
      </td>
    </tr>
  )
}

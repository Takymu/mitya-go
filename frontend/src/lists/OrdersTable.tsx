import { useObjectContextMenu } from '../shell/useObjectContextMenu'
import { cx } from '../classes'
import { useEngineerColor } from '../colors'
import { addressWithoutCity, stopsByOrder } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { effectiveTier, engineerName, SKILL_RU } from '../labels'
import { minutes } from '../time'
import type { Engineer, Order, Plan, Scenario, Unassigned } from '../types'
import { AddressLink, LockIcon, RequiredToggle } from '../components/common'
import { CompactTagChips } from './TagChips'
import { EMPTY_TAG_INDEX, matchesTagFilter, orderRowTags, type TagChip, type TagIndex } from './tags-filter'
import './OrdersTable.css'

export type QueueFilter = 'all' | 'unplaced' | 'urgent' | 'required'

const QUEUE_FILTERS: QueueFilter[] = ['all', 'unplaced', 'urgent', 'required']

interface OrdersTableProps {
  scenario: Scenario
  plan: Plan | null
  filter: QueueFilter
  query: string
  selectedOrder: string | null
  onSelectOrder: (id: string) => void
  onGoToOrder: (id: string) => void
  changed: Set<string>
  required: Set<string>
  onToggleRequired: (orderId: string) => void
  selectedTags?: string[]
  tagIndex?: TagIndex
  draggingOrder?: string | null
  onDragOrder?: (orderId: string | null) => void
  onHoverEngineer?: (engineerId: string | null) => void
}

function cancelledAt(order: Order): string | undefined {
  return order.attributes?.cancelled_at as string | undefined
}

export function matchesQuery(order: Order, query: string): boolean {
  const text = query.trim().toLowerCase()
  if (text === '') {
    return true
  }

  return [order.id, order.external_id, order.address, order.work_type, SKILL_RU[order.skill], order.window_start, order.window_end, order.district]
    .join(' ')
    .toLowerCase()
    .includes(text)
}

export function visibleOrders(
  scenario: Scenario,
  plan: Plan | null,
  filter: QueueFilter,
  required: Set<string>,
  query: string,
  selectedTags: string[] = [],
  tagIndex: TagIndex = EMPTY_TAG_INDEX,
): Order[] {
  const refs = plan ? stopsByOrder(plan) : {}
  const isUrgent = (order: Order) => order.priority === 'urgent' || effectiveTier(order) === 1
  const isUnplaced = (order: Order) => Boolean(plan && !refs[order.id] && !cancelledAt(order))
  const matchesFilter = (order: Order) =>
    filter === 'unplaced' ? isUnplaced(order) : filter === 'urgent' ? isUrgent(order) : filter === 'required' ? required.has(order.id) : true
  const matchesEngineer = (order: Order) => {
    const ref = refs[order.id]
    return textOfQuery(query, ref === undefined ? '' : engineerName(scenario.engineers, ref.engineerId))
  }

  return scenario.orders
    .filter((order) => matchesFilter(order) && (matchesQuery(order, query) || matchesEngineer(order)) && matchesTagFilter(orderRowTags(order, plan, tagIndex), selectedTags))
    .sort((a, b) => {
      const ea = a.skill === 'emergency' ? 0 : 1
      const eb = b.skill === 'emergency' ? 0 : 1
      if (ea !== eb) {
        return ea - eb
      }
      const ua = isUnplaced(a) ? 0 : cancelledAt(a) ? 2 : 1
      const ub = isUnplaced(b) ? 0 : cancelledAt(b) ? 2 : 1
      if (ua !== ub) {
        return ua - ub
      }
      const ta = refs[a.id] ? minutes(refs[a.id].stop.start) : minutes(a.window_start)
      const tb = refs[b.id] ? minutes(refs[b.id].stop.start) : minutes(b.window_start)
      return ta - tb || a.id.localeCompare(b.id)
    })
}

function textOfQuery(query: string, value: string): boolean {
  const text = query.trim().toLowerCase()
  return text !== '' && value.toLowerCase().includes(text)
}

interface OrderQuickFiltersProps {
  scenario: Scenario
  plan: Plan | null
  filter: QueueFilter
  required: Set<string>
  query: string
  selectedTags: string[]
  tagIndex: TagIndex
  onFilter: (filter: QueueFilter) => void
}

export function OrderQuickFilters({ scenario, plan, filter, required, query, selectedTags, tagIndex, onFilter }: OrderQuickFiltersProps) {
  const t = useT()
  const refs = plan ? stopsByOrder(plan) : {}
  const isUrgent = (o: Order) => o.priority === 'urgent' || effectiveTier(o) === 1
  const isUnplaced = (o: Order) => Boolean(plan && !refs[o.id] && !cancelledAt(o))
  const candidates = visibleOrders(scenario, plan, 'all', required, query, selectedTags, tagIndex)
  const counts = {
    all: candidates.length,
    unplaced: candidates.filter(isUnplaced).length,
    urgent: candidates.filter(isUrgent).length,
    required: candidates.filter((o) => required.has(o.id)).length,
  }
  return (
    <div className="ls-filter" role="tablist" aria-label={t('ui.planning.queue.filter')}>
      {QUEUE_FILTERS.filter((key) => key !== 'required' || counts.required > 0 || filter === 'required').map((key) => (
        <button key={key} type="button" role="tab" aria-selected={filter === key} className={filter === key ? 'on' : ''} onClick={() => onFilter(key)}>
          {t(`ui.planning.queue.${key}`)} <span className="n">{counts[key]}</span>
        </button>
      ))}
    </div>
  )
}

export function OrdersTable({ scenario, plan, filter, query, selectedOrder, onSelectOrder, onGoToOrder, changed, required, onToggleRequired, selectedTags = [], tagIndex = EMPTY_TAG_INDEX, draggingOrder = null, onDragOrder, onHoverEngineer }: OrdersTableProps) {
  const t = useT()
  const refs = plan ? stopsByOrder(plan) : {}
  const unassigned = new Map((plan?.unassigned ?? []).map((u) => [u.order_id, u]))
  const context = useObjectContextMenu()
  const items = visibleOrders(scenario, plan, filter, required, query, selectedTags, tagIndex)

  return (
    <div className="panel ls-orders" {...context.handlers}>
      {context.menu}
      <div className="panel-scroll ls-scroll">
        <table className="ls-table">
          <thead>
            <tr>
              <th scope="col" className="ls-col-id">{t('ui.shell.lists.col.id')}</th>
              <th scope="col" className="ls-col-address">{t('ui.shell.lists.col.address')}</th>
              <th scope="col" className="ls-col-work">{t('ui.shell.lists.col.work')}</th>
              <th scope="col" className="ls-col-skill">{t('ui.shell.lists.col.skill')}</th>
              <th scope="col" className="ls-col-window">{t('ui.shell.lists.col.window')}</th>
              <th scope="col" className="ls-col-priority">{t('ui.shell.lists.col.priority')}</th>
              <th scope="col" className="ls-col-status">{t('ui.shell.lists.col.status')}</th>
              <th scope="col" className="ls-col-engineer">{t('ui.shell.lists.col.engineer')}</th>
              <th scope="col" className="ls-col-start">{t('ui.shell.lists.col.start')}</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 && (
              <tr>
                <td className="empty-note" colSpan={9}>
                  {t(`ui.planning.queue.empty.${filter}`)}
                </td>
              </tr>
            )}
            {items.map((order) => (
              <OrderRow
                key={order.id}
                order={order}
                ref_={refs[order.id]}
                unassigned={unassigned.get(order.id)}
                hasPlan={Boolean(plan)}
                engineers={scenario.engineers}
                selected={selectedOrder === order.id}
                changed={changed.has(order.id)}
                required={required.has(order.id)}
                tags={orderRowTags(order, plan, tagIndex)}
                onSelect={() => onSelectOrder(order.id)}
                onGo={() => onGoToOrder(order.id)}
                onToggleRequired={() => onToggleRequired(order.id)}
                dragging={draggingOrder === order.id}
                onDragOrder={onDragOrder}
                onHover={onHoverEngineer}
              />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

interface OrderRowProps {
  order: Order
  ref_: ReturnType<typeof stopsByOrder>[string] | undefined
  unassigned: Unassigned | undefined
  hasPlan: boolean
  engineers: Engineer[]
  selected: boolean
  changed: boolean
  required: boolean
  tags: TagChip[]
  onSelect: () => void
  onGo: () => void
  onToggleRequired: () => void
  dragging: boolean
  onDragOrder?: (orderId: string | null) => void
  onHover?: (engineerId: string | null) => void
}

function OrderRow(p: OrderRowProps) {
  const t = useT()
  const colorOf = useEngineerColor()
  const { order, ref_ } = p
  const tier = effectiveTier(order)
  const cancelled = cancelledAt(order)
  const status = cancelled ? 'cancelled' : !ref_ && p.hasPlan ? 'unplaced' : 'planned'
  const engineer = ref_ ? engineerName(p.engineers, ref_.engineerId) : null
  const reason = p.unassigned?.detail

  return (
    <tr
      data-context-kind="order"
      data-context-id={order.id}
      className={cx('ls-row', p.selected && 'selected', !ref_ && p.hasPlan && !cancelled && 'unplaced', cancelled && 'cancelled', p.dragging && 'dragging')}
      tabIndex={0}
      draggable={!cancelled}
      onDragStart={(event) => {
        event.dataTransfer.setData('text/plain', order.id)
        event.dataTransfer.effectAllowed = 'move'
        p.onDragOrder?.(order.id)
      }}
      onDragEnd={() => p.onDragOrder?.(null)}
      onMouseEnter={() => p.onHover?.(ref_?.engineerId ?? null)}
      onMouseLeave={() => p.onHover?.(null)}
      onFocus={() => p.onHover?.(ref_?.engineerId ?? null)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
          p.onHover?.(null)
        }
      }}
      aria-current={p.selected || undefined}
      aria-label={t('ui.shell.lists.selectOrder', { id: order.id })}
      onClick={p.onSelect}
      onKeyDown={(event) => {
        if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) {
          event.preventDefault()
          p.onSelect()
        }
      }}
    >
      <td className="ls-id">
        <span className="ls-id-inner">
          <i className={`tier-dot t${tier}`} title={t('ui.planning.queue.tier', { tier })} />
          <b title={order.id}>{order.id.length > 12 && order.external_id && order.id.endsWith(`-${order.external_id}`) ? `…${order.external_id}` : order.id}</b>
          {p.changed && <span className="tag changed">{t('ui.planning.queue.changed')}</span>}
          <RequiredToggle on={p.required} onToggle={p.onToggleRequired} compact />
        </span>
      </td>
      <td className="ls-address" title={order.address}>
        <AddressLink onGo={p.onGo}>{addressWithoutCity(order.address)}</AddressLink>
        <CompactTagChips tags={p.tags} />
      </td>
      <td>{order.work_type}</td>
      <td>{SKILL_RU[order.skill]}</td>
      <td className="ls-window">{t('ui.planning.range', { start: order.window_start, end: order.window_end })}</td>
      <td className="ls-priority-cell">
        <span className="ls-priority">
          <i className={`tier-dot t${tier}`} />
          <PriorityTag order={order} />
        </span>
      </td>
      <td>
        <span className={`ls-status ${status}`}>{t(`ui.shell.lists.status.${status}`)}</span>
        {status === 'unplaced' && reason && <span className="ls-reason" title={reason}>{reason}</span>}
      </td>
      <td className="ls-engineer">
        {engineer ? (
          <span className="ls-engineer-inner">
            <i className="dot" style={{ background: colorOf(ref_!.engineerId) }} aria-hidden="true" />
            <span className="ls-engineer-name" title={engineer}>{engineer}</span>
            {ref_!.stop.locked && <LockIcon title={t('ui.planning.locked')} />}
          </span>
        ) : (
          <span className="muted">{t('ui.shell.lists.unassigned')}</span>
        )}
      </td>
      <td className="ls-start">{ref_?.stop.start}</td>
    </tr>
  )
}

export function PriorityTag({ order }: { order: Order }) {
  const t = useT()
  if (order.skill === 'emergency') {
    return <span className="tag emergency">{t('ui.planning.order.emergency')}</span>
  }
  if (order.priority === 'urgent') {
    return <span className="tag urgent">{t('ui.planning.order.urgent')}</span>
  }
  return null
}

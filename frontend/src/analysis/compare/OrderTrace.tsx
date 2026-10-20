import { cx } from '../../classes'
import { useT } from '../../i18n/I18nProvider'
import { minutes } from '../../time'
import type { Engineer } from '../../types'
import { UNPLACED, type OrderMove } from './flow'

interface OrderTraceProps {
  orders: OrderMove[]
  engineers: Engineer[]
  focusOrder: string | null
  onPick: (orderId: string) => void
}

export function OrderTrace({ orders, engineers, focusOrder, onPick }: OrderTraceProps) {
  const t = useT()
  return (
    <div className="cf-orders-scroll">
      {orders.length === 0 ? (
        <p className="cf-empty">{t('ui.compare.orders.empty')}</p>
      ) : (
        <ul className="cf-orders" aria-label={t('ui.compare.orders.label')}>
          {orders.map((order) => (
            <li key={order.id}>
              <OrderItem order={order} engineers={engineers} selected={order.id === focusOrder} onPick={onPick} />
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

interface OrderItemProps {
  order: OrderMove
  engineers: Engineer[]
  selected: boolean
  onPick: (orderId: string) => void
}

const nameOf = (engineers: Engineer[], id: string) => (id === UNPLACED ? '' : engineers.find((engineer) => engineer.id === id)?.name ?? id)

export function OrderItem({ order, engineers, selected, onPick }: OrderItemProps) {
  const t = useT()
  const from = nameOf(engineers, order.from)
  const to = nameOf(engineers, order.to)
  const shift = order.before && order.after ? minutes(order.after.stop.start) - minutes(order.before.stop.start) : 0
  const route =
    order.from === UNPLACED && order.to === UNPLACED
      ? t('ui.compare.orders.unplacedBoth')
      : order.from === UNPLACED
        ? t('ui.compare.orders.placed', { to })
        : order.to === UNPLACED
          ? t('ui.compare.orders.dropped', { from })
          : order.from === order.to && order.before && order.after && order.shifted
            ? t('ui.compare.orders.shifted', {
                name: from,
                before: order.before.stop.start,
                after: order.after.stop.start,
                delta: (shift > 0 ? '+' : '−') + Math.abs(shift),
              })
            : order.from === order.to
              ? t('ui.compare.orders.same', { name: from })
              : t('ui.compare.orders.moved', { from, to })

  return (
    <button type="button" className={cx('cf-order', selected && 'on')} aria-pressed={selected} title={t('ui.compare.orders.open', { id: order.id })} onClick={() => onPick(order.id)}>
      <span className="cf-order-top">
        <span className="cf-order-id">{order.id}</span>
        {order.emergency && <span className="tag urgent">{t('ui.compare.orders.emergency')}</span>}
        {order.changed && <span className="cf-order-mark" aria-hidden />}
      </span>
      <span className="cf-order-route">{route}</span>
      <span className="cf-order-address">{order.address}</span>
      {order.window && <span className="cf-order-window">{order.window}</span>}
    </button>
  )
}

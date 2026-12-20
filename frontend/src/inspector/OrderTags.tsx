import { PriorityTag } from '../lists/OrdersTable'
import type { Order } from '../types'
import { TagEditor } from './TagEditor'
import './inspector.css'

export function OrderTags({ order, planLabel = null }: { order: Order; planLabel?: string | null }) {
  return (
    <div className="job-tags" tabIndex={0} data-context-kind="order" data-context-id={order.id}>
      <PriorityTag order={order} />
      <TagEditor key={order.id} kind="order" id={order.id} compact />
      {planLabel && <span className="tag">{planLabel}</span>}
    </div>
  )
}

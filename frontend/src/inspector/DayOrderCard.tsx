import { AddressLink } from '../components/common'
import { displayAddress } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { SKILL_RU } from '../labels'
import { useEditor } from '../shell/editor-context'
import { OrderTags } from './OrderTags'

export function DayOrderCard({ orderId }: { orderId: string }) {
  const { view, map } = useEditor()
  const t = useT()
  const order = view.workspaceScenario?.orders.find((item) => item.id === orderId)

  if (!order) {
    return null
  }
  const cancelledAt = typeof order.attributes.cancelled_at === 'string' ? order.attributes.cancelled_at : null

  return (
    <div className="panel" aria-label={t('ui.planning.order.title', { id: order.id })}>
      <div className="panel-scroll">
        <div className="job-facts">
          <OrderTags order={order} />
          <div className="fact" data-context-kind="address" data-context-id={order.id}><span className="muted">{t('ui.inspector.address')}</span><AddressLink onGo={() => map.focusOrder(order.id)}>{displayAddress(order.address)}</AddressLink></div>
          <div className="fact"><span className="muted">{t('ui.inspector.window')}</span><span>{t('ui.planning.range', { start: order.window_start, end: order.window_end })}</span></div>
          <div className="fact"><span className="muted">{t('ui.inspector.skill')}</span><span>{SKILL_RU[order.skill]}</span></div>
          <div className="fact"><span className="muted">{t('ui.inspector.workType')}</span><span>{order.work_type}</span></div>
        </div>
        <div className="status-block"><div className="status-main"><span className="muted">{t('ui.inspector.status')}</span><b>{cancelledAt ? t('ui.inspector.cancelledAt', { time: cancelledAt }) : t('ui.inspector.pending')}</b></div></div>
      </div>
    </div>
  )
}

import { useContext, useState } from 'react'

import { DataContext, usePluginQuery } from '../data/hooks'
import { useEdit } from '../data/useEdit'
import { useT } from '../i18n/I18nProvider'
import { formatTime } from '../i18n/format'
import type { Message } from '../kernel/types'
import type { Plan } from '../types'

interface NearestAnswer {
  available: boolean
  window?: [number, number]
  start?: number
  message?: Message
}

export function KernelRecovery({ plan, orderId, now, busy }: { plan: Plan; orderId: string; now: number | null; busy: boolean }) {
  const t = useT()
  const store = useContext(DataContext)
  const nearest = usePluginQuery<NearestAnswer>('recommendations.nearest', { day_id: plan.scenario_id, plan_id: plan.id, order_id: orderId, at: now })
  const edit = useEdit({ day_id: plan.scenario_id, plan_id: plan.id })
  const [agreed, setAgreed] = useState(false)
  const answer = nearest.state === 'ready' ? nearest.data : null
  const canRecover = answer !== null && answer.message?.key !== 'recommendations.not-displaced'
  const pending = busy || edit.state === 'sending'
  const window = answer?.available ? answer.window : undefined
  const todayLabel = window === undefined ? '' : t('ui.planning.recovery.today', { start: formatTime(window[0]), end: formatTime(window[1]) })
  const description = nearest.error ?? answer?.message
  const today = async () => {
    if (window === undefined || answer?.start === undefined) {
      return
    }
    const committed = await edit.run({ name: 'recommendations.today', args: { order_id: orderId, window, agreed: true }, at: now })
    if (committed !== null) {
      await edit.run({ name: 'customer-confirmation.confirm', args: { order_id: orderId, at_min: answer.start }, at: now })
    }
  }

  return (
    <details open>
      <summary>{t('ui.planning.recovery.title')}</summary>
      <p role={nearest.state === 'error' ? 'alert' : 'status'}>{description ? t(description) : answer === null ? t('ui.planning.recovery.searching') : todayLabel || t('ui.recovery.today.none')}</p>
      {nearest.state === 'error' && <button type="button" onClick={() => store.invalidate()}>{t('ui.recovery.reload')}</button>}
      {canRecover && <>
        <label className="check">
          <input type="checkbox" checked={agreed} onChange={(event) => setAgreed(event.target.checked)} />
          {t('ui.planning.recovery.agreed')}
        </label>
        {window !== undefined && <button type="button" disabled={!agreed || pending || answer?.start === undefined} onClick={() => void today()}>
          {todayLabel}
        </button>}
        <button type="button" disabled={!agreed || pending} onClick={() => void edit.run({ name: 'recommendations.tomorrow', args: { order_id: orderId, agreed: true }, at: now })}>
          {t('ui.planning.recovery.tomorrow')}
        </button>
      </>}
      {edit.reasons.length > 0 && <div role="alert">
        {edit.reasons.map((reason, index) => <p key={index}>{t(reason)}</p>)}
        <button type="button" disabled={pending} onClick={edit.reload}>{t('ui.recovery.reload')}</button>
      </div>}
    </details>
  )
}

import { useId, useState } from 'react'

import { usePluginQuery } from '../data/hooks'
import { useEdit } from '../data/useEdit'
import { useT } from '../i18n/I18nProvider'
import type { CardView } from '../kernel/types'
import { hhmm, minutes } from '../time'
import './customer-confirmation.css'

export function CustomerConfirmation({ dayId, planId, orderId, busy, at }: { dayId: string; planId: string; orderId: string; busy: boolean; at: number | null }) {
  const t = useT()
  const inputId = useId()
  const errorId = useId()
  const card = usePluginQuery<CardView>('kernel.card', { day_id: dayId, plan_id: planId, order_id: orderId })
  const edit = useEdit({ day_id: dayId, plan_id: planId })
  const [draft, setDraft] = useState<string | null>(null)
  const confirmed = card.data?.explanations.find((item) => item.message.key === 'customer-confirmation.confirmed')
  const confirmedAt = confirmed?.message.params.at
  const time = draft ?? (typeof confirmedAt === 'number' ? hhmm(confirmedAt) : '')
  const disabled = busy || edit.state === 'sending' || card.state !== 'ready'
  const errors = card.state === 'error' && card.error ? [card.error] : edit.reasons

  return (
    <div className="customer-confirmation">
      {confirmed && <p className="customer-confirmation-window" role="status">{t(confirmed.message)}</p>}
      {card.data?.explanations.filter((item) => item.message.key === 'customer-confirmation.violated').map((item, index) => (
        <p className="customer-confirmation-error" key={index}>{t(item.message)}</p>
      ))}
      <form onSubmit={(event) => {
        event.preventDefault()
        void edit.run({ name: 'customer-confirmation.confirm', args: { order_id: orderId, at_min: minutes(time) }, at })
      }}>
        <label htmlFor={inputId}>{t('ui.planning.confirmation.label')}</label>
        <div className="customer-confirmation-controls">
          <input id={inputId} name="confirmed_time" type="time" autoComplete="off" required value={time} disabled={disabled} aria-describedby={errors.length > 0 ? errorId : undefined} onChange={(event) => setDraft(event.target.value)} />
          <button type="submit" className="small" disabled={disabled || time === ''}>{t('ui.planning.confirmation.confirm')}</button>
          {confirmed && <button type="button" className="small" disabled={disabled} onClick={() => void edit.run({ name: 'customer-confirmation.cancel', args: { order_id: orderId }, at })}>{t('ui.planning.confirmation.cancel')}</button>}
        </div>
      </form>
      {edit.state === 'sending' && <p role="status">{t('ui.planning.confirmation.saving')}</p>}
      {errors.length > 0 && <div id={errorId} className="customer-confirmation-error" role="alert">{errors.map((reason, index) => <p key={index}>{t(reason)}</p>)}</div>}
    </div>
  )
}

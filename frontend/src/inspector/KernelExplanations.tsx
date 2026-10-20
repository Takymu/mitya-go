import { useContext } from 'react'

import { DataContext, usePluginQuery } from '../data/hooks'
import { useT } from '../i18n/I18nProvider'
import type { CardArgs, CardView } from '../kernel/types'
import './kernel-explanations.css'

export function KernelExplanations({ dayId, planId, orderId, engineerId }: { dayId: string; planId: string } & ({ orderId: string; engineerId?: never } | { engineerId: string; orderId?: never })) {
  const t = useT()
  const store = useContext(DataContext)
  const args = { day_id: dayId, plan_id: planId, order_id: orderId ?? null, engineer_id: engineerId ?? null } satisfies CardArgs
  const card = usePluginQuery<CardView>('kernel.card', args)

  if (card.state === 'off' || (card.state === 'ready' && !card.data?.explanations.length)) {
    return null
  }

  return (
    <details className="kernel-explanations" key={`${dayId}:${planId}:${orderId ?? engineerId}`}>
      <summary>{t('ui.inspector.explanations.title')}</summary>
      {card.state === 'loading' && <p role="status">{t('ui.inspector.explanations.loading')}</p>}
      {card.state === 'error' && (
        <div>
          <p role="alert">{t(card.error ?? 'ui.data.failed')}</p>
          <button type="button" className="ghost small" onClick={() => store.refresh('kernel.card', args)}>{t('ui.inspector.explanations.retry')}</button>
        </div>
      )}
      {card.state === 'ready' && <ul>{card.data?.explanations.map((item, index) => <li key={index}>{t(item.message)}</li>)}</ul>}
    </details>
  )
}

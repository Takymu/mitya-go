import { useCallback, useContext } from 'react'

import type { AssignResult } from '../components/useJobCandidates'
import { tr } from '../i18n/i18n'
import { useUrlState } from '../state/useUrlState'
import { DataContext } from './hooks'
import { messageOf } from './store'

type Assign = (orderId: string, engineerId: string | null, position: number | 'best') => Promise<AssignResult>

export function useKernelAssign(fallback: Assign): Assign {
  const store = useContext(DataContext)
  const [{ day, plan }] = useUrlState()

  return useCallback(
    async (orderId, engineerId, position) => {
      if (day !== null && plan !== null) {
        const view = await store.load('kernel.plan', { day_id: day, plan_id: plan })
        const current = view.state === 'ready' ? view.data?.plan : null
        if (current && current.id === plan) {
          try {
            const call = engineerId === null
              ? { name: 'manual-edit.unassign', args: { order_id: orderId } }
              : { name: 'manual-edit.move', args: { order_id: orderId, engineer_id: engineerId, position } }
            await store.transport.command({ ...call, day_id: day, plan_id: plan, expected_version: current.version })
            store.invalidate()
            return { ok: true, text: tr('ui.planning.drag.assigned') }
          } catch (error) {
            return { ok: false, text: tr(messageOf(error)) }
          }
        }
      }
      return fallback(orderId, engineerId, position)
    },
    [store, day, plan, fallback],
  )
}

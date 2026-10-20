import { useCallback, useContext, useRef } from 'react'

import { DataContext } from '../data/hooks'
import type { Transport } from '../data/store'
import type { Committed, PlanRef } from '../kernel/types'
import type { Kernel } from '../kernel/useKernel'

export function selectDriftPlan(transport: Transport, dayId: string, plan: PlanRef): Promise<Committed> {
  return transport.command({ name: 'kernel.select', day_id: dayId, plan_id: plan.id, expected_version: plan.version })
}

export function restartDay(transport: Transport, dayId: string): Promise<Committed> {
  return transport.command({ name: 'kernel.restart', day_id: dayId })
}

export function setDayClock(transport: Transport, dayId: string, atSecond: number): Promise<Committed> {
  return transport.command({ name: 'kernel.clock', day_id: dayId, args: { at_s: atSecond } })
}

export function useKernelClock(dayId: string | null, kernel: Kernel): (minute: number) => void {
  const store = useContext(DataContext)
  const last = useRef(-1)
  const day = useRef(dayId)
  if (day.current !== dayId) {
    day.current = dayId
    last.current = -1
  }

  return useCallback(
    (minute: number) => {
      if (dayId === null || kernel.state !== 'on') {
        return
      }
      const atSecond = Math.min(Math.floor(minute * 60), 86_399)
      if (atSecond < last.current) {
        return
      }
      last.current = atSecond
      void setDayClock(store.transport, dayId, atSecond).catch(() => undefined)
    },
    [dayId, kernel.state, store],
  )
}

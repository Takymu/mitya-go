// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { fixtureTransport } from '../src/data/fixture-transport'
import { createDataStore } from '../src/data/store'
import { OrderHoverHint } from '../src/components/MapView'
import type { CustomerReview } from '../src/components/OrderFeedback'
import { SlotContextProvider } from '../src/slots/Slot'
import type { Order } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('refreshes the saved customer rating and comment in the order tooltip and hides a withdrawal', async () => {
  let feedback: CustomerReview | null = null
  const requests: unknown[] = []
  const store = createDataStore(fixtureTransport({
    query: async <T,>(name: string, args: Record<string, unknown>) => {
      requests.push([name, args])
      return { feedback } as T
    },
  }))
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<DataContext.Provider value={store}>
      <SlotContextProvider kernel={{ state: 'on', plugins: [], enabled: (id) => id === 'execution-facts' }} value={{ dayId: 'day', planId: null, planVersion: null, selection: { orders: [], engineers: [] }, at: null, workspace: 'day' }}>
        <OrderHoverHint order={{ id: '42', window_start: '10:00', window_end: '12:00' } as Order} visit={null} />
      </SlotContextProvider>
    </DataContext.Provider>))
    expect(host.querySelector('.order-feedback')).toBeNull()
    feedback = { stars: 5, comment: 'Всё сделано вовремя' }
    await act(async () => store.invalidate())
    expect(host.querySelector('.order-feedback')?.textContent).toContain('Оценка клиента: 5 из 5')
    expect(host.querySelector('.order-feedback p')?.textContent).toBe('Всё сделано вовремя')
    expect(requests[0]).toEqual(['execution-facts.completion', { day_id: 'day', order_id: '42' }])
    feedback = null
    await act(async () => store.invalidate())
    expect(host.querySelector('.order-feedback')).toBeNull()
  } finally {
    act(() => root.unmount())
    host.remove()
  }
})
